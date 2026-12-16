"""Final-answer delivery in the Backend SSE streaming generator.

Regression (FLOW20_CHAT_RELITMUS_LCA T3): the model's FINAL explanation
was present in the ``llm_response`` trace payload, but the user received
a ~67k-char tool-evidence dump instead. The terminal selection in
``_stream_agent_generator_inner`` had exactly ONE source — an
``AgentFinish`` captured on ``on_chain_end`` with a narrow shape
(dict output + ``agent_outcome`` key + ``isinstance(AgentFinish)`` +
``return_values["output"]`` only) — and every later chain_end
overwrote it (last-write-wins). A shape/key/class miss emptied it,
and an upstream extractive-fallback finish ("Based on tool results:"
+ every observation) overwrote the good FINAL unchecked.

Precedence under test (task contract):
  1. agent_complete / AgentFinish final_answer (when it is not a
     tool-evidence dump),
  2. last assistant LLM text (FINAL:-marked, marker stripped; plain
     non-action text as-is),
  3. last tool output (fallback only — never over an existing FINAL).

Fakes mirror test_streaming_llm_response_payload.py: a fake LangGraph
event source + dummy recorder, no provider, no DB.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.agents import AgentFinish
from langchain_core.messages import AIMessage

from app.modules.agents.runtime.core import streaming as streaming_mod

_DUMP = "EVIDENCE-DUMP " + ("x" * 5000)
_GOOD_FINAL = "The LCA totals 42 kg CO2e because transport dominates."
_EXTRACTIVE = (
    "Based on tool results:\n"
    + "\n".join(
        f"- {_DUMP}",
    )
    * 1
)


class _DummyRecorder:
    def __getattr__(self, _name):
        return lambda *a, **kw: None


def _fake_agent(events):
    async def _gen():
        for ev in events:
            yield ev

    class _Graph:
        def get_state(self, _cfg):
            raise RuntimeError("no checkpointer in test")

        def update_state(self, *_a, **_kw):
            raise RuntimeError("no checkpointer in test")

        def astream_events(self, *_a, **_kw):
            return _gen()

    return SimpleNamespace(graph=_Graph())


@pytest.fixture()
def _runtime(monkeypatch):
    import app.modules.agents.runtime.core.agent_loader as loader

    monkeypatch.setattr(
        loader,
        "get_active_session",
        lambda: {"provider": "nvidia_nim", "model": "m", "agent_id": "a1"},
    )
    monkeypatch.setattr(loader, "get_master_agent", lambda: _fake_agent([]))
    import common_lib.modules.orchestration.agents.agent.tracing as tracing_pkg

    monkeypatch.setattr(tracing_pkg, "TraceRecorder", lambda _mem: _DummyRecorder())
    import common_lib.modules.integration.ports.observability.tracing_port as tport

    monkeypatch.setattr(tport, "get_current_correlation_id", lambda: None)
    import common_lib.modules.observability.constants as consts

    # Final selection must NOT depend on full-payload recording.
    monkeypatch.setattr(consts, "TRACE_FULL_PAYLOADS", False)
    import app.core.common_lib_integration as cli_mod

    monkeypatch.setattr(cli_mod, "common_memory", object(), raising=False)
    return loader


def _collect(agent, monkeypatch, loader) -> list[dict]:
    monkeypatch.setattr(loader, "get_master_agent", lambda: agent)

    async def _run():
        out = []
        async for chunk in streaming_mod.stream_agent_generator(
            message="hi", session_id="s1"
        ):
            for line in chunk.splitlines():
                if line.startswith("data: "):
                    out.append(json.loads(line[6:]))
        return out

    return asyncio.run(_run())


def _tool_events(output: str) -> list[dict]:
    return [
        {
            "event": "on_tool_start",
            "name": "lca.calc",
            "data": {"input": json.dumps({"i": 1})},
        },
        {"event": "on_tool_end", "name": "lca.calc", "data": {"output": output}},
    ]


def _llm_final_events(text: str) -> list[dict]:
    return [
        {"event": "on_llm_start", "name": "agent_thinking", "data": {"input": {}}},
        {
            "event": "on_chat_model_end",
            "name": "agent_thinking",
            "data": {"output": AIMessage(content=text)},
        },
    ]


def _chain_end(name: str, output) -> dict:
    return {"event": "on_chain_end", "name": name, "data": {"output": output}}


def _agent_complete_content(payloads: list[dict]) -> str:
    completes = [p for p in payloads if p.get("event_type") == "agent_complete"]
    assert completes, (
        f"expected agent_complete SSE, got: {[p.get('event_type') for p in payloads]}"
    )
    return str(completes[-1].get("content", ""))


def test_tool_dump_then_final_llm_beats_extractive_agent_finish(_runtime, monkeypatch):
    """T3 shape: large tool evidence, good FINAL llm text, then an
    extractive-fallback AgentFinish carrying the evidence dump.
    User-visible agent_complete must be the FINAL, never the dump."""
    loader = _runtime
    events = (
        _tool_events(_DUMP)
        + _llm_final_events(f"FINAL: {_GOOD_FINAL}")
        + [
            _chain_end(
                "agent_thinking",
                {
                    "agent_outcome": AgentFinish(
                        return_values={"output": _EXTRACTIVE}, log=_EXTRACTIVE
                    )
                },
            )
        ]
    )
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == _GOOD_FINAL


def test_final_llm_text_delivered_when_no_chain_end_finish(_runtime, monkeypatch):
    """Shape-miss shape: tool dump + FINAL llm response, but no
    AgentFinish chain_end reaches streaming. The FINAL must still be
    delivered (assistant-text tier), not an empty complete."""
    loader = _runtime
    events = _tool_events(_DUMP) + _llm_final_events(f"FINAL: {_GOOD_FINAL}")
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == _GOOD_FINAL


def test_plain_assistant_final_text_delivered(_runtime, monkeypatch):
    """Plain-text finish (no FINAL: marker, no AgentFinish capture):
    non-action assistant text is delivered verbatim."""
    loader = _runtime
    events = _tool_events(_DUMP) + _llm_final_events(_GOOD_FINAL)
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == _GOOD_FINAL


def test_agent_finish_final_answer_key_variant_is_captured(_runtime, monkeypatch):
    """Key-mismatch shape: return_values carries ``final_answer``
    instead of ``output``. Capture must not silently empty."""
    loader = _runtime
    events = [
        _chain_end(
            "agent_thinking",
            {
                "agent_outcome": AgentFinish(
                    return_values={"final_answer": "keyed answer"},
                    log="FINAL: keyed answer",
                )
            },
        )
    ]
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == "keyed answer"


def test_agent_finish_as_direct_chain_output_is_captured(_runtime, monkeypatch):
    """Direct-shape: the chain output IS the AgentFinish (not a dict
    wrapping it under agent_outcome)."""
    loader = _runtime
    events = [
        _chain_end(
            "agent_thinking",
            AgentFinish(
                return_values={"output": "direct answer"}, log="FINAL: direct answer"
            ),
        )
    ]
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == "direct answer"


def test_later_dump_finish_never_overwrites_good_final(_runtime, monkeypatch):
    """Last-write-wins guard: a good AgentFinish captured first must
    survive a later chain_end carrying the extractive dump."""
    loader = _runtime
    events = (
        _tool_events(_DUMP)
        + _llm_final_events(f"FINAL: {_GOOD_FINAL}")
        + [
            _chain_end(
                "agent_thinking",
                {
                    "agent_outcome": AgentFinish(
                        return_values={"output": _GOOD_FINAL},
                        log=f"FINAL: {_GOOD_FINAL}",
                    )
                },
            ),
            _chain_end(
                "finalize_turn",
                {
                    "agent_outcome": AgentFinish(
                        return_values={"output": _EXTRACTIVE}, log=_EXTRACTIVE
                    )
                },
            ),
        ]
    )
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == _GOOD_FINAL


def test_normal_agent_finish_output_preserved(_runtime, monkeypatch):
    """Regression guard (pre-existing behaviour): plain
    return_values["output"] AgentFinish is delivered verbatim."""
    loader = _runtime
    events = [
        _chain_end(
            "agent_thinking",
            {
                "agent_outcome": AgentFinish(
                    return_values={"output": "42"}, log="FINAL: 42"
                )
            },
        )
    ]
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == "42"


def test_tool_output_is_only_a_fallback(_runtime, monkeypatch):
    """No AgentFinish and no assistant final text (last LLM turn was a
    tool Action): the last tool output is the documented fallback."""
    loader = _runtime
    events = _tool_events("tool-only result") + _llm_final_events(
        'Action: lca.calc {"i": 2}'
    )
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    assert _agent_complete_content(payloads) == "tool-only result"


def test_select_final_answer_precedence_unit():
    sel = streaming_mod._select_final_answer
    # Tier 1: genuine AgentFinish output wins over assistant text.
    assert sel("finish text", "FINAL: assistant text", [_DUMP]) == "finish text"
    # Dump-shaped finish loses to an existing FINAL.
    assert sel(_EXTRACTIVE, f"FINAL: {_GOOD_FINAL}", [_DUMP]) == _GOOD_FINAL
    # Missing finish falls to plain (non-action) assistant text.
    assert sel("", _GOOD_FINAL, [_DUMP]) == _GOOD_FINAL
    # Action-like assistant text is not a final: tool fallback.
    assert sel("", 'Action: t {"i": 1}', ["tool result"]) == "tool result"
    assert sel(None, None, []) == ""


def test_agent_finish_output_duck_typing_unit():
    extract = streaming_mod._agent_finish_output
    assert extract(AgentFinish(return_values={"output": "o"}, log="")) == "o"
    assert extract(AgentFinish(return_values={"answer": "a"}, log="")) == "a"
    assert (
        extract({"agent_outcome": AgentFinish(return_values={"output": "w"}, log="")})
        == "w"
    )
    assert extract("plain string") == ""
    assert extract(None) == ""


# ── Recursion-limit termination (usecase 014 shared-infra fit) ───────
# 014 T1: every tool step executed and a guard-verified FINAL was
# drafted (llm_12/llm_13 trace payloads), but the graph died advancing
# past aggregate_results (hardcoded recursion_limit=25 supersteps) and
# the stream-error handler discarded the captured final. The budget is
# now derived from the shared LoopBreakerConfig ceiling, and a
# recursion-limit death after completed steps delivers the drafted
# final through the same selection precedence instead of a stream error.


def _fake_agent_raising(events, exc, captured=None):
    async def _gen():
        for ev in events:
            yield ev
        if exc is not None:
            raise exc

    class _Graph:
        def get_state(self, _cfg):
            raise RuntimeError("no checkpointer in test")

        def update_state(self, *_a, **_kw):
            raise RuntimeError("no checkpointer in test")

        def astream_events(self, *_a, **_kw):
            if captured is not None:
                captured["config"] = _kw.get("config")
            return _gen()

    return SimpleNamespace(graph=_Graph())


def _recursion_error():
    from langgraph.errors import GraphRecursionError

    return GraphRecursionError(
        "Recursion limit of 25 reached without hitting a stop condition."
    )


def _stream_error_contents(payloads) -> list[str]:
    return [
        str(p.get("content", ""))
        for p in payloads
        if p.get("event_type") == "error"
        and "Stream error" in str(p.get("content", ""))
    ]


def test_recursion_limit_after_tools_delivers_drafted_final(_runtime, monkeypatch):
    """Completed tools + drafted FINAL, then recursion death: the
    grounded final is delivered (agent_complete), never a stream error."""
    loader = _runtime
    events = (
        _tool_events(_DUMP)
        + _llm_final_events(f"FINAL: {_GOOD_FINAL}")
        + [
            _chain_end(
                "agent_thinking",
                {
                    "agent_outcome": AgentFinish(
                        return_values={"output": _GOOD_FINAL},
                        log=f"FINAL: {_GOOD_FINAL}",
                    )
                },
            )
        ]
    )
    payloads = _collect(
        _fake_agent_raising(events, _recursion_error()), monkeypatch, loader
    )
    assert _agent_complete_content(payloads) == _GOOD_FINAL
    assert _stream_error_contents(payloads) == []


def test_recursion_limit_after_tools_without_finish_delivers_tool_fallback(
    _runtime, monkeypatch
):
    """Recursion death with tools completed but no drafted FINAL:
    the last tool output (selection tier 3) is delivered, not dropped."""
    loader = _runtime
    events = _tool_events("tool-only result") + _llm_final_events(
        'Action: lca.calc {"i": 2}'
    )
    payloads = _collect(
        _fake_agent_raising(events, _recursion_error()), monkeypatch, loader
    )
    assert _agent_complete_content(payloads) == "tool-only result"
    assert _stream_error_contents(payloads) == []


def test_recursion_limit_with_nothing_drafted_keeps_stream_error(_runtime, monkeypatch):
    """No tools, no assistant text, no finish: nothing to deliver, so
    the legacy stream-error shape is preserved exactly."""
    loader = _runtime
    payloads = _collect(
        _fake_agent_raising([], _recursion_error()), monkeypatch, loader
    )
    assert _stream_error_contents(payloads)
    assert not [
        p
        for p in payloads
        if p.get("event_type") == "agent_complete" and str(p.get("content", "")).strip()
    ]


def test_non_recursion_error_keeps_stream_error_even_with_final(_runtime, monkeypatch):
    """Scope pin: a non-recursion failure mid-stream still surfaces as
    a stream error; drafted-final delivery is recursion-only."""
    loader = _runtime
    events = _tool_events(_DUMP) + _llm_final_events(f"FINAL: {_GOOD_FINAL}")
    payloads = _collect(
        _fake_agent_raising(events, RuntimeError("provider exploded")),
        monkeypatch,
        loader,
    )
    assert _stream_error_contents(payloads)
    assert not [
        p
        for p in payloads
        if p.get("event_type") == "agent_complete"
        and _GOOD_FINAL in str(p.get("content", ""))
    ]


def test_graph_recursion_limit_derived_from_breaker_ceiling(monkeypatch):
    monkeypatch.delenv("NEXUS_FF_LOOP_BREAKER", raising=False)
    monkeypatch.delenv("NEXUS_FF_LOOP_BREAKER_MAX_STEPS", raising=False)
    limit = streaming_mod._graph_recursion_limit
    # Default breaker ceiling (25 LLM turns) -> 2 initial ticks +
    # 2 ticks/turn + 4 finish ticks + 1 saga tick = 57 supersteps.
    assert limit(25) == 57
    assert limit(25) > 25  # strictly above the breaker ceiling
    assert limit(10) == 27
    assert limit(30) > limit(25)  # single-sourced: tracks the ceiling
    assert streaming_mod._is_recursion_limit_error(_recursion_error())
    assert streaming_mod._is_recursion_limit_error(
        RuntimeError("Recursion limit of 57 reached without hitting a stop condition")
    )
    assert not streaming_mod._is_recursion_limit_error(
        RuntimeError("provider exploded")
    )


def test_stream_passes_derived_recursion_limit_to_graph(_runtime, monkeypatch):
    """The astream_events config carries the derived budget (57 at the
    default ceiling), not the former hardcoded 25."""
    monkeypatch.delenv("NEXUS_FF_LOOP_BREAKER", raising=False)
    monkeypatch.delenv("NEXUS_FF_LOOP_BREAKER_MAX_STEPS", raising=False)
    loader = _runtime
    captured: dict = {}
    events = [
        _chain_end(
            "agent_thinking",
            {
                "agent_outcome": AgentFinish(
                    return_values={"output": _GOOD_FINAL},
                    log=f"FINAL: {_GOOD_FINAL}",
                )
            },
        )
    ]
    payloads = _collect(
        _fake_agent_raising(events, None, captured=captured), monkeypatch, loader
    )
    assert _agent_complete_content(payloads) == _GOOD_FINAL
    assert captured["config"]["recursion_limit"] == 57
    assert captured["config"][
        "recursion_limit"
    ] == streaming_mod._graph_recursion_limit(25)
