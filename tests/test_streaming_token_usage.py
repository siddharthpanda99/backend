"""Token-usage extraction in the Backend SSE streaming generator.

LangGraph ``on_chat_model_end`` output is an AIMessage object, not a
dict — the emitter previously only read the dict ``messages`` shape,
so real provider usage always surfaced as zeros. These tests drive
the real generator with a fake LangGraph event source: counted usage
must emit real numbers; absent usage must omit token/cost fields.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage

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


def _llm_events(output):
    return [
        {"event": "on_llm_start", "name": "agent_thinking", "data": {"input": {}}},
        {
            "event": "on_chat_model_end",
            "name": "agent_thinking",
            "data": {"output": output},
        },
    ]


def test_token_usage_carries_real_counts_from_ai_message(_patched_runtime, monkeypatch):
    loader = _patched_runtime
    output = AIMessage(
        content="pong",
        usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
    )
    payloads = _collect(_fake_agent(_llm_events(output)), monkeypatch, loader)
    usage_events = [p for p in payloads if p.get("event_type") == "token_usage"]
    assert usage_events, [p.get("event_type") for p in payloads]
    event = usage_events[0]
    assert event["input_tokens"] == 11
    assert event["output_tokens"] == 7
    assert "cost_usd" in event


def test_token_usage_carries_counts_from_response_metadata(
    _patched_runtime, monkeypatch
):
    loader = _patched_runtime
    output = AIMessage(
        content="pong",
        response_metadata={
            "token_usage": {
                "prompt_tokens": 13,
                "completion_tokens": 4,
                "total_tokens": 17,
            }
        },
    )
    payloads = _collect(_fake_agent(_llm_events(output)), monkeypatch, loader)
    usage_events = [p for p in payloads if p.get("event_type") == "token_usage"]
    assert usage_events, [p.get("event_type") for p in payloads]
    assert usage_events[0]["input_tokens"] == 13
    assert usage_events[0]["output_tokens"] == 4


def test_token_usage_omits_fields_when_provider_reports_none(
    _patched_runtime, monkeypatch
):
    loader = _patched_runtime
    output = AIMessage(content="pong")
    payloads = _collect(_fake_agent(_llm_events(output)), monkeypatch, loader)
    usage_events = [p for p in payloads if p.get("event_type") == "token_usage"]
    assert usage_events, [p.get("event_type") for p in payloads]
    event = usage_events[0]
    assert "input_tokens" not in event
    assert "output_tokens" not in event
    assert "cost_usd" not in event
    assert event["provider"] == "nvidia_nim"
