"""Cross-turn tool-result hydration + chat compaction binding.

Blockers (FLOW20_CHAT_BELLS_ETRM):
- B4: ``compact_session`` failed x7 with "session_id not found in
  context." — builtin tools close over the load-time ``RuntimeContext``
  and the streaming dispatcher never bound the per-turn chat
  ``session_id`` into it.
- B2/B4cont/B6: prior turns' TOOL RESULTS (e.g. valuation MTM
  3960000) never hydrated into later prompts — only ``remember_info``
  facts and user/final pairs did. ``tool_end`` events carry the outputs;
  hydration now rebuilds compact scalar facts from them.

Contract under test (no live LLM, tmp trace DB, fake graph):
- Turn 1 emits tool_start/tool_end pairs; a fresh turn-2 call with the
  same session hydrates ``prior_tool_facts`` in structured_state and a
  ``tool-evidence:`` block in conversation_history.
- Caller-supplied history/state still wins verbatim (no injection).
- ``_bind_tool_session_context`` binds the chat session into the live
  builtin ctxs; the real ``compact_session`` tool then succeeds on sync
  AND async invoke, persists a ``compaction_summary`` payload, and the
  next turn's hydrated history leads with the summary, drops older
  turns, and keeps recent turns verbatim.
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
    """TraceRecorder store over a file SQLite DB."""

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
    def __init__(self, events_factory):
        self._events_factory = events_factory
        self.captured_inputs: list[dict] = []

    def get_state(self, _config):
        raise ValueError("no checkpointer")  # production shape today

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


def _tool_events(tool_name: str, tool_input, tool_output: str, final_text: str):
    return [
        {
            "event": "on_tool_start",
            "name": tool_name,
            "data": {"input": tool_input},
        },
        {
            "event": "on_tool_end",
            "name": tool_name,
            "data": {"output": tool_output},
        },
        *_finish_events(final_text),
    ]


class _Holder:
    def __init__(self):
        self.graph = None
        self.store = None


@pytest.fixture()
def _patched(monkeypatch, tmp_path):
    import app.core.common_lib_integration as integration_mod
    import app.modules.agents.runtime.core.agent_loader as loader
    import common_lib.modules.agents.chat_settings.service as chat_settings_mod
    import common_lib.modules.observability.constants as observability_constants

    holder = _Holder()
    holder.store = FileStoreAdapter(tmp_path / "traces.db")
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
    monkeypatch.setattr(integration_mod, "common_memory", holder.store)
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


MTM_OUTPUT = json.dumps(
    {
        "mtm": "3960000.00",
        "trade_id": "trd_power_swap_001",
        "currency": "USD",
        "quantity": "72000",
        "quantity_source": "persisted_trade",
        "status": "completed",
    }
)
TRADE_OUTPUT = json.dumps(
    {
        "trade_id": "trd_power_swap_001",
        "counterparty_id": "ent_counterparty",
        "quantity": "72000",
        "price": "50.00",
        "currency": "USD",
    }
)


def test_turn2_hydrates_prior_tool_facts_and_evidence(_patched):
    holder = _patched
    session_id = f"toolfacts-{uuid.uuid4().hex[:8]}"

    holder.graph = _FakeGraph(
        lambda: _tool_events(
            "etrm__valuation__calculate_mtm",
            {"payload": {"trade_id": "trd_power_swap_001", "price": "55.00"}},
            MTM_OUTPUT,
            "MTM computed.",
        )
    )
    asyncio.run(_run_turn(holder, "Run MTM for the power swap.", session_id))

    holder.graph = _FakeGraph(
        lambda: _tool_events(
            "etrm__trade__get",
            {"payload": {"trade_id": "trd_power_swap_001"}},
            TRADE_OUTPUT,
            "Trade fetched.",
        )
    )
    asyncio.run(_run_turn(holder, "Fetch the trade.", session_id))

    # Turn 3: fresh call — both prior tool results must be hydrated.
    holder.graph = _FakeGraph(lambda: _finish_events("Recalled."))
    asyncio.run(_run_turn(holder, "What was the MTM and counterparty?", session_id))
    initial = _last_initial(holder)

    facts = initial["structured_state"].get("prior_tool_facts") or []
    joined_facts = "\n".join(facts)
    assert "mtm=3960000.00" in joined_facts
    assert "counterparty_id=ent_counterparty" in joined_facts
    assert "quantity_source=persisted_trade" in joined_facts

    history = initial["conversation_history"]
    assert "tool-evidence:" in history
    assert "3960000" in history
    assert "ent_counterparty" in history


def test_caller_state_wins_no_tool_fact_injection(_patched):
    holder = _patched
    session_id = f"toolfacts-{uuid.uuid4().hex[:8]}"

    holder.graph = _FakeGraph(
        lambda: _tool_events(
            "etrm__valuation__calculate_mtm",
            {"payload": {"trade_id": "trd_power_swap_001"}},
            MTM_OUTPUT,
            "MTM computed.",
        )
    )
    asyncio.run(_run_turn(holder, "Run MTM.", session_id))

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


def test_compact_session_bound_ctx_sync_async_and_shrinks(_patched):
    holder = _patched
    session_id = f"compact-{uuid.uuid4().hex[:8]}"

    # Turn 1 (pre-compaction content that must be replaced by the summary).
    holder.graph = _FakeGraph(
        lambda: _tool_events(
            "etrm__valuation__calculate_mtm",
            {"payload": {"trade_id": "trd_power_swap_001", "price": "55.00"}},
            MTM_OUTPUT,
            "OLDMARKER answer with the long valuation detail.",
        )
    )
    asyncio.run(_run_turn(holder, "OLDMARKER question about the swap.", session_id))

    # Real builtin tools over the same store the streaming path uses.
    # build_builtin_tools is the production entry (load_agent) and is
    # what registers the ctx for per-turn session binding.
    from common_lib.modules.orchestration.agents.agent.execution.tools.builtins import (
        RuntimeContext,
        build_builtin_tools,
    )

    ctx = RuntimeContext(session_config={}, memory_store=holder.store)
    tool = next(
        t
        for t in build_builtin_tools(ctx)
        if getattr(t, "name", None) == "compact_session"
    )

    # Unbound: the B4 failure mode.
    unbound = tool.invoke({"summary": "should not persist"})
    assert "session_id not found in context" in unbound

    # Streaming-path binding, exactly as the dispatcher does per turn.
    streaming_mod._bind_tool_session_context(
        session_id, {"provider": "fake", "model": "fake-model"}
    )
    assert ctx.session_config["session_id"] == session_id

    summary_text = (
        "Power swap trd_power_swap_001 marked at 55.00; MTM was 3960000.00 USD."
    )
    sync_out = tool.invoke({"summary": summary_text})
    assert "persisted" in sync_out

    async_out = asyncio.run(tool.ainvoke({"summary": summary_text}))
    assert "persisted" in async_out

    # A recent (post-compaction) turn follows the summary verbatim.
    holder.graph = _FakeGraph(lambda: _finish_events("RECENTMARKER answer."))
    asyncio.run(_run_turn(holder, "RECENTMARKER follow-up.", session_id))

    holder.graph = _FakeGraph(lambda: _finish_events("Recalled."))
    asyncio.run(_run_turn(holder, "What was the MTM value we computed?", session_id))
    initial = _last_initial(holder)
    history = initial["conversation_history"]

    assert "[Session summary from compaction]" in history
    assert "3960000.00" in history  # carried by the summary
    assert "RECENTMARKER follow-up." in history  # recent verbatim
    assert "OLDMARKER question" not in history  # replaced by summary
    assert "OLDMARKER answer" not in history

    # Pre-compaction tool facts are replaced by the summary (cutoff).
    facts = initial["structured_state"].get("prior_tool_facts") or []
    assert not any("etrm__valuation__calculate_mtm" in line for line in facts)


def test_compact_session_empty_summary_derives_from_transcript(_patched):
    holder = _patched
    session_id = f"compact-{uuid.uuid4().hex[:8]}"

    holder.graph = _FakeGraph(lambda: _finish_events("Noted."))
    asyncio.run(_run_turn(holder, "Discuss the power swap exposure.", session_id))

    from common_lib.modules.orchestration.agents.agent.execution.tools.builtins import (
        RuntimeContext,
        _make_session_compactor_tool,
    )

    ctx = RuntimeContext(
        session_config={"session_id": session_id}, memory_store=holder.store
    )
    tool = _make_session_compactor_tool(ctx)  # session already in config
    out = tool.invoke({"summary": ""})
    assert "persisted" in out

    holder.graph = _FakeGraph(lambda: _finish_events("Done."))
    asyncio.run(_run_turn(holder, "Continue.", session_id))
    history = _last_initial(holder)["conversation_history"]
    assert "[Session summary from compaction]" in history
    assert "power swap exposure" in history


def test_extract_tool_result_facts_shapes():
    extract = streaming_mod._extract_tool_result_facts

    # Nested JSON: scalar leaves, bounded depth.
    nested = json.dumps(
        {"result": {"mtm": "3960000.00", "nested": {"status": "ok"}}, "count": 3}
    )
    pairs = dict(extract("etrm__valuation__run", nested))
    assert pairs["mtm"] == "3960000.00"
    assert pairs["status"] == "ok"
    assert pairs["count"] == "3"

    # Truncated JSON (record-time 1000-char cut): complete leading pairs.
    truncated = '{"mtm": "3960000.00", "trade_id": "trd_x", "blob": "' + "x" * 900
    pairs = dict(extract("some_tool", truncated))
    assert pairs.get("mtm") == "3960000.00"
    assert pairs.get("trade_id") == "trd_x"

    # Excluded meta tools and unparseable text yield nothing.
    assert extract("categorize_conversation_intent", nested) == []
    assert extract("compact_session", "Session state compacted.") == []
    assert extract("some_tool", "plain prose with no fields") == []
    assert extract("some_tool", None) == []
    assert extract("", "{}") == []

    # Timestamp-ish keys are skipped; long strings truncated.
    messy = json.dumps({"created_at": "2026-01-01T00:00:00", "note": "y" * 300})
    pairs = dict(extract("some_tool", messy))
    assert "created_at" not in pairs
    assert len(pairs["note"]) == streaming_mod._TOOL_FACT_VALUE_MAX_CHARS
