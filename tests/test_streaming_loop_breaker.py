"""Loop-breaker wiring in the Backend SSE streaming generator.

The generator's hard-kill-8 logic is replaced by the shared sensor:
``max_steps=8`` (LLM turns) + ``max_same_tool_total=8`` (config default).
These tests drive the real generator with a fake LangGraph event source
and assert the ``loop_detected`` SSE event + legacy termination shape.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from types import SimpleNamespace

import pytest

from common_lib.modules.integration.core.loop_breaker import (
    LoopBreaker,
    LoopBreakerConfig,
)
from app.modules.agents.runtime.core import streaming as streaming_mod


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
def _patched_runtime(monkeypatch):
    import app.modules.agents.runtime.core.agent_loader as loader

    monkeypatch.setattr(
        loader,
        "get_active_session",
        lambda: {"provider": "nvidia_nim", "model": "m", "agent_id": "a1"},
    )
    monkeypatch.setattr(loader, "get_master_agent", lambda: _fake_agent([]))
    # TraceRecorder + correlation are imported inside the generator.
    import common_lib.modules.orchestration.agents.agent.tracing as tracing_pkg

    monkeypatch.setattr(tracing_pkg, "TraceRecorder", lambda _mem: _DummyRecorder())
    import common_lib.modules.integration.ports.observability.tracing_port as tport

    monkeypatch.setattr(tport, "get_current_correlation_id", lambda: None)
    import common_lib.modules.observability.constants as consts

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


def test_llm_turn_budget_trips_loop_detected(_patched_runtime, monkeypatch):
    loader = _patched_runtime
    events = [
        {"event": "on_llm_start", "name": "agent_thinking", "data": {"input": {}}}
        for _ in range(12)
    ]
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    loop_events = [p for p in payloads if p.get("event_type") == "loop_detected"]
    assert loop_events, (
        f"expected loop_detected SSE, got: {[p.get('event_type') for p in payloads]}"
    )
    assert loop_events[0]["reason"] == "max_steps"
    # Legacy termination shape retained alongside the new event.
    assert any(
        p.get("event_type") == "agent_complete"
        and "exceeded maximum reasoning turns" in str(p.get("content", ""))
        for p in payloads
    )


def test_same_tool_total_trips_loop_detected(_patched_runtime, monkeypatch):
    loader = _patched_runtime
    events = []
    for i in range(10):
        events.append(
            {"event": "on_llm_start", "name": "agent_thinking", "data": {"input": {}}}
        )
        events.append(
            {
                "event": "on_tool_start",
                "name": "web.search",
                "data": {"input": json.dumps({"i": i})},
            }
        )
        events.append(
            {"event": "on_tool_end", "name": "web.search", "data": {"output": "ok"}}
        )
    payloads = _collect(_fake_agent(events), monkeypatch, loader)
    loop_events = [p for p in payloads if p.get("event_type") == "loop_detected"]
    assert loop_events, (
        f"expected loop_detected SSE, got: {[p.get('event_type') for p in payloads]}"
    )
    # Ladder warnings carry the tool; the terminal event may be max_steps.
    assert any(p.get("tool_name") == "web.search" for p in loop_events)


def test_hitl_choice_resolved_with_session_run_id(monkeypatch):
    import common_lib.modules.orchestration.agents.agent.execution.react_master_agent as rma

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(rma, "resolve_hitl_choice", lambda r, c: calls.append((r, c)))
    streaming_mod._resolve_hitl_choice_from_decision(
        {"choice_id": "choice-42", "tool": "web.search"}, "sess-1"
    )
    assert calls == [("sess-1", "choice-42")]


def test_hitl_choice_explicit_run_id_wins(monkeypatch):
    import common_lib.modules.orchestration.agents.agent.execution.react_master_agent as rma

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(rma, "resolve_hitl_choice", lambda r, c: calls.append((r, c)))
    streaming_mod._resolve_hitl_choice_from_decision(
        {"choice_id": "fresh", "run_id": "exec-9"}, "sess-1"
    )
    assert calls == [("exec-9", "fresh")]


def test_hitl_no_choice_id_resolver_untouched(monkeypatch):
    import common_lib.modules.orchestration.agents.agent.execution.react_master_agent as rma

    calls: list[tuple[str, str]] = []
    monkeypatch.setattr(rma, "resolve_hitl_choice", lambda r, c: calls.append((r, c)))
    streaming_mod._resolve_hitl_choice_from_decision({"tool": "web.search"}, "sess-1")
    assert calls == []


def test_hitl_resolver_failure_never_raises(monkeypatch):
    import common_lib.modules.orchestration.agents.agent.execution.react_master_agent as rma

    def _boom(_r, _c):
        raise RuntimeError("registry down")

    monkeypatch.setattr(rma, "resolve_hitl_choice", _boom)
    # Approve-as-before: the helper swallows and returns normally.
    streaming_mod._resolve_hitl_choice_from_decision(
        {"choice_id": "choice-1"}, "sess-1"
    )


def test_streaming_breaker_config_preserves_hard_kill_8():
    """Unit-pin the streaming config mapping (max_steps=8, same-tool=8)."""
    cfg = replace(LoopBreakerConfig.from_settings(None, env={}), max_steps=8)
    assert cfg.max_steps == 8
    assert cfg.max_same_tool_total == 8
    b = LoopBreaker(cfg, rules=[], incident_sink=lambda v: None)
    for _ in range(7):
        assert b.observe_step().action == "continue"
    assert b.observe_step().action == "abort"
