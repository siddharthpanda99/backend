"""Cross-turn session hydration for ``_stream_agent_generator_inner``.

Litmus failure (FLOW20_CHAT_LITMUS_LCA layer 4 / ETL §memory): every
``stream_agent_generator`` call started from a fresh initial state
(``conversation_history=""``, ``structured_state={}``), so a turn-1
``remember_info`` fact was invisible on turn 2 of the same session.

Contract under test (no live LLM, no provider, tmp trace DB):
- Turn 1 runs a fake graph that calls ``remember_info``; streaming
  records the trace rows itself (tool_call payload + events +
  conversation_history payload), exactly as production.
- Turn 2 is a fresh generator call with the same ``session_id`` and NO
  explicit history/state: the captured graph input must contain the
  turn-1 fact in ``structured_state`` and the turn-1 exchange in
  ``conversation_history`` — hydrated from the trace store (the
  production graph is compiled with ``checkpointer=None``, so the
  checkpoint source alone cannot carry this).
- An explicitly supplied caller history/state wins verbatim.
- Checkpoint values, when a checkpointer IS active, hydrate directly.
- An unknown session starts empty and never crashes the turn.
"""

from __future__ import annotations

import asyncio
import copy
import json
import uuid
from contextlib import contextmanager
from types import SimpleNamespace

import pytest
from langchain_core.agents import AgentFinish
from sqlmodel import Session, create_engine

from app.modules.agents.runtime.core import streaming as streaming_mod


class FileStoreAdapter:
    """TraceRecorder store over a file SQLite DB (the resumability pattern)."""

    def __init__(self, db_path):
        from common_lib.modules.orchestration.agents.agent.tracing.models import (
            AgentTraceEvent,
            AgentTracePayload,
        )

        self._engine = create_engine(f"sqlite:///{db_path}", echo=False)
        AgentTraceEvent.__table__.create(self._engine, checkfirst=True)
        AgentTracePayload.__table__.create(self._engine, checkfirst=True)

    @contextmanager
    def _db_session(self):
        session = Session(self._engine)
        try:
            yield session
            session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()


class _FakeGraph:
    """Captures the initial-state dict streaming passes to the graph."""

    def __init__(self, events_factory, checkpoint_values=None):
        self._events_factory = events_factory
        self._checkpoint_values = checkpoint_values
        self.captured_inputs: list[dict] = []

    def get_state(self, _config):
        if self._checkpoint_values is None:
            raise ValueError("no checkpointer")  # production shape today
        return SimpleNamespace(
            values=dict(self._checkpoint_values),
            config={"configurable": {}},
        )

    def update_state(self, *_a, **_kw):
        return None

    def astream_events(self, stream_input, config=None, version=None):
        self.captured_inputs.append(copy.deepcopy(stream_input))

        async def _gen():
            for event in self._events_factory():
                yield event

        return _gen()


def _finish_events(final_text: str):
    return [
        {
            "event": "on_chain_end",
            "name": "agent_thinking",
            "data": {
                "output": {
                    "agent_outcome": AgentFinish(
                        return_values={"output": final_text},
                        log=f"FINAL: {final_text}",
                    )
                }
            },
        }
    ]


def _remember_then_finish_events(key: str, value: str, final_text: str):
    return [
        {
            "event": "on_tool_start",
            "name": "remember_info",
            "data": {"input": {"key": key, "value": value}},
        },
        *_finish_events(final_text),
    ]


class _Holder:
    """Mutable holder so tests can swap the fake graph between turns."""

    def __init__(self):
        self.graph = None


@pytest.fixture()
def _patched(monkeypatch, tmp_path):
    import app.core.common_lib_integration as integration_mod
    import app.modules.agents.runtime.core.agent_loader as loader
    import common_lib.modules.agents.chat_settings.service as chat_settings_mod
    import common_lib.modules.observability.constants as observability_constants

    holder = _Holder()
    fake_agent = SimpleNamespace(graph=None)

    def _get_graph():
        fake_agent.graph = holder.graph
        return fake_agent

    monkeypatch.setattr(loader, "get_master_agent", _get_graph)
    monkeypatch.setattr(
        loader,
        "get_active_session",
        lambda: {
            "provider": "fake",
            "model": "fake-model",
            "agent_id": "tester",
            "agent": "Tester",
            "tools": [],
        },
    )
    # Real TraceRecorder over a tmp store (streaming constructs it from
    # common_memory). Turn-1 rows are written by streaming itself.
    monkeypatch.setattr(
        integration_mod, "common_memory", FileStoreAdapter(tmp_path / "traces.db")
    )
    # Hermetic chat-settings fallback: no persisted session state.
    monkeypatch.setattr(
        chat_settings_mod,
        "get_chat_settings_service",
        lambda: SimpleNamespace(
            get_session_state=lambda _sid: {
                "conversation_history": "",
                "structured_state": {},
            }
        ),
    )
    # tool_call / conversation_history payloads are the hydration source.
    monkeypatch.setattr(observability_constants, "TRACE_FULL_PAYLOADS", True)
    return holder


async def _run_turn(holder, message, session_id, **kwargs):
    chunks: list[str] = []
    async for chunk in streaming_mod._stream_agent_generator_inner(
        message, session_id, **kwargs
    ):
        chunks.append(chunk)
    return chunks


def _last_initial(holder) -> dict:
    assert holder.graph.captured_inputs, "graph never received an initial state"
    return holder.graph.captured_inputs[-1]


def test_turn2_hydrates_remember_info_and_history_from_trace_store(_patched):
    holder = _patched
    session_id = f"hydration-{uuid.uuid4().hex[:8]}"

    # Turn 1: remember_info-style structured write via the tool path.
    holder.graph = _FakeGraph(
        lambda: _remember_then_finish_events(
            "demo_system", "sys_demo with functional unit 10 MJ", "Stored."
        )
    )
    asyncio.run(_run_turn(holder, "Remember our demo system.", session_id))
    turn1_initial = _last_initial(holder)
    assert turn1_initial["structured_state"] == {}
    assert turn1_initial["conversation_history"] == ""

    # Turn 2: fresh generator call, same session, empty caller state.
    holder.graph = _FakeGraph(lambda: _finish_events("Recalled."))
    asyncio.run(_run_turn(holder, "What demo system did I mention?", session_id))
    turn2_initial = _last_initial(holder)

    assert turn2_initial["structured_state"].get("demo_system") == (
        "sys_demo with functional unit 10 MJ"
    )
    assert "Remember our demo system." in turn2_initial["conversation_history"]
    assert "Stored." in turn2_initial["conversation_history"]


def test_explicit_caller_state_wins_over_hydration(_patched):
    holder = _patched
    session_id = f"hydration-{uuid.uuid4().hex[:8]}"

    holder.graph = _FakeGraph(
        lambda: _remember_then_finish_events("k1", "v1", "Stored.")
    )
    asyncio.run(_run_turn(holder, "Remember k1=v1.", session_id))

    holder.graph = _FakeGraph(lambda: _finish_events("Done."))
    asyncio.run(
        _run_turn(
            holder,
            "Continue.",
            session_id,
            conversation_history="explicit transcript",
            structured_state={"caller": "wins"},
        )
    )
    initial = _last_initial(holder)
    assert initial["conversation_history"] == "explicit transcript"
    assert initial["structured_state"] == {"caller": "wins"}


def test_checkpoint_values_hydrate_without_trace_rows(_patched):
    holder = _patched
    session_id = f"hydration-{uuid.uuid4().hex[:8]}"
    holder.graph = _FakeGraph(
        lambda: _finish_events("Recalled."),
        checkpoint_values={
            "conversation_history": "user: earlier question\nassistant: earlier answer",
            "structured_state": {"checkpoint_fact": "from checkpoint"},
            "operational_metadata": {"agent_id": "tester"},
            "intermediate_steps": [],
            "agent_outcome": None,
        },
    )
    asyncio.run(_run_turn(holder, "What did I say earlier?", session_id))
    initial = _last_initial(holder)
    assert initial["structured_state"].get("checkpoint_fact") == "from checkpoint"
    assert "earlier question" in initial["conversation_history"]


def test_unknown_session_starts_empty(_patched):
    holder = _patched
    holder.graph = _FakeGraph(lambda: _finish_events("Hello."))
    asyncio.run(_run_turn(holder, "Hi.", f"never-seen-{uuid.uuid4().hex[:8]}"))
    initial = _last_initial(holder)
    assert initial["conversation_history"] == ""
    assert initial["structured_state"] == {}


class _StubTraceRecorder:
    """Minimal trace recorder for direct ``_hydrate_session_state`` calls.

    ``history_turns`` are ``(user_message, final_answer)`` pairs,
    oldest-first; payloads are served newest-first, as production.
    """

    def __init__(self, history_turns):
        self._rows = [
            {
                "payload_json": json.dumps(
                    {"user_message": user, "final_answer": final}
                ),
                "payload_name": "conversation_history_turn",
                "created_at": "2026-12-16T00:00:00Z",
            }
            for user, final in reversed(history_turns)
        ]

    def get_payloads_for_session(self, session_id, limit=200, payload_types=None):
        if payload_types == ["conversation_history"]:
            return list(self._rows)
        return []

    def get_session_trace(self, session_id, limit=200, event_types=None):
        return []


def test_stale_checkpoint_prefix_yields_to_fresher_trace_history():
    """Relitmus-4 secondary: the checkpointed history lags the durable
    trace by the just-finished turn (the graph never appends it). When
    the checkpoint is a strict prefix of the trace rebuild, the
    fresher/longer trace history must win."""
    recorder = _StubTraceRecorder(
        [
            ("Remember the fraud seed rule.", "Stored."),
            ("What did I say?", "Malformed banking rows."),
        ]
    )
    checkpoint = "user: Remember the fraud seed rule.\nassistant: Stored."
    history, _structured = streaming_mod._hydrate_session_state(
        "sess-stale",
        recorder,
        {"conversation_history": checkpoint, "structured_state": {}},
        None,
        None,
    )
    assert history.startswith(checkpoint)
    assert "Malformed banking rows." in history
    assert len(history) > len(checkpoint)


def test_equal_checkpoint_history_kept_verbatim():
    recorder = _StubTraceRecorder([("Remember the fraud seed rule.", "Stored.")])
    checkpoint = "user: Remember the fraud seed rule.\nassistant: Stored."
    history, _structured = streaming_mod._hydrate_session_state(
        "sess-equal",
        recorder,
        {"conversation_history": checkpoint, "structured_state": {}},
        None,
        None,
    )
    assert history == checkpoint


def test_nonprefix_checkpoint_history_kept_and_caller_wins():
    recorder = _StubTraceRecorder([("Remember the fraud seed rule.", "Stored.")])
    # Checkpoint-only content (not in the trace store) is not shadowed.
    history, _structured = streaming_mod._hydrate_session_state(
        "sess-nonprefix",
        recorder,
        {
            "conversation_history": "checkpoint-only turn",
            "structured_state": {},
        },
        None,
        None,
    )
    assert history == "checkpoint-only turn"
    # Caller-supplied history still wins verbatim over everything.
    history, _structured = streaming_mod._hydrate_session_state(
        "sess-caller",
        recorder,
        {
            "conversation_history": "user: Remember the fraud seed rule.\n"
            "assistant: Stored.",
            "structured_state": {},
        },
        "explicit caller transcript",
        None,
    )
    assert history == "explicit caller transcript"


def test_parse_remember_info_input_shapes():
    parse = streaming_mod._parse_remember_info_input
    assert parse({"key": "a", "value": 1}) == ("a", 1)
    assert parse('{"key": "a", "value": "v"}') == ("a", "v")
    # tool_call payload wrapper shape
    assert parse({"tool_name": "remember_info", "input": '{"key":"k","value":2}'}) == (
        "k",
        2,
    )
    assert parse({"tool_name": "remember_info", "input": {"key": "k", "value": 3}}) == (
        "k",
        3,
    )
    assert parse("not json") is None
    assert parse({"value": 1}) is None
    assert parse(None) is None
    assert parse("") is None


def test_chat_settings_get_session_state_read_path(tmp_path):
    """ChatSettingsService.get_session_state reads metadata (read-only)."""
    from sqlmodel import Session as SqlSession

    from common_lib.modules.agents.chat_settings.models import ChatSettingsRecord
    from common_lib.modules.agents.chat_settings.service import ChatSettingsService

    engine = create_engine(f"sqlite:///{tmp_path / 'chat.db'}", echo=False)
    ChatSettingsRecord.__table__.create(engine, checkfirst=True)
    session_id = f"cs-{uuid.uuid4().hex[:8]}"
    with SqlSession(engine) as db:
        db.add(
            ChatSettingsRecord(
                session_id=session_id,
                settings_json=json.dumps(
                    {
                        "metadata": {
                            "conversation_history": "user: persisted earlier",
                            "structured_state": {"fact": "persisted"},
                        }
                    }
                ),
            )
        )
        db.commit()
        service = ChatSettingsService(session=db)
        state = service.get_session_state(session_id)
        assert state["conversation_history"] == "user: persisted earlier"
        assert state["structured_state"] == {"fact": "persisted"}
        # Unknown session degrades to empty, never raises.
        assert service.get_session_state("no-such-session") == {
            "conversation_history": "",
            "structured_state": {},
        }
