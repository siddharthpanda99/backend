"""llm_response payload fidelity in the Backend SSE streaming generator.

Regression (PRIMETIME_LIVE_TURN): every ``llm_response`` payload was
recorded as ``""`` despite real output tokens, because the end-of-message
handler only read the legacy ``{"messages": [...]}`` dict shape while the
real LangGraph path yields an AIMessage/ChatResult object. These tests
drive the real generator with a fake LangGraph source and a capturing
recorder (TRACE_FULL_PAYLOADS on): the recorded payload_json must carry
the assistant text for object, content-block, reasoning and streamed
shapes.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from langchain_core.messages import AIMessage, AIMessageChunk, HumanMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from app.modules.agents.runtime.core import streaming as streaming_mod


class _CapturingRecorder:
    def __init__(self):
        self.payloads: list[dict] = []

    def record_payload(self, **kwargs):
        self.payloads.append(kwargs)
        return "pid"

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

    recorder = _CapturingRecorder()
    monkeypatch.setattr(
        loader,
        "get_active_session",
        lambda: {"provider": "openrouter", "model": "m", "agent_id": "a1"},
    )
    monkeypatch.setattr(loader, "get_master_agent", lambda: _fake_agent([]))
    import common_lib.modules.orchestration.agents.agent.tracing as tracing_pkg

    monkeypatch.setattr(tracing_pkg, "TraceRecorder", lambda _mem: recorder)
    import common_lib.modules.integration.ports.observability.tracing_port as tport

    monkeypatch.setattr(tport, "get_current_correlation_id", lambda: None)
    import common_lib.modules.observability.constants as consts

    monkeypatch.setattr(consts, "TRACE_FULL_PAYLOADS", True)
    import app.core.common_lib_integration as cli_mod

    monkeypatch.setattr(cli_mod, "common_memory", object(), raising=False)
    return loader, recorder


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


def _events(output, chunks=()):
    evs = [
        {"event": "on_llm_start", "name": "agent_thinking", "data": {"input": {}}},
    ]
    for chunk in chunks:
        evs.append(
            {
                "event": "on_chat_model_stream",
                "name": "agent_thinking",
                "data": {"chunk": chunk},
            }
        )
    evs.append(
        {
            "event": "on_chat_model_end",
            "name": "agent_thinking",
            "data": {"output": output},
        }
    )
    return evs


def _response_payloads(recorder) -> list[str]:
    return [
        json.loads(p["payload_json"])
        for p in recorder.payloads
        if p.get("payload_type") == "llm_response"
    ]


def test_ai_message_object_output_is_recorded(_runtime, monkeypatch):
    loader, recorder = _runtime
    output = AIMessage(
        content='Action: entity_search_mcp {"query": "knowledge search"}',
        usage_metadata={"input_tokens": 11, "output_tokens": 7, "total_tokens": 18},
    )
    _collect(_fake_agent(_events(output)), monkeypatch, loader)
    assert _response_payloads(recorder) == [
        'Action: entity_search_mcp {"query": "knowledge search"}'
    ]


def test_content_block_list_output_is_recorded(_runtime, monkeypatch):
    loader, recorder = _runtime
    output = AIMessage(
        content=[
            {"type": "text", "text": "FINAL: "},
            {"type": "text", "text": "blocks answer"},
        ]
    )
    _collect(_fake_agent(_events(output)), monkeypatch, loader)
    assert _response_payloads(recorder) == ["FINAL: blocks answer"]


def test_reasoning_content_fallback_is_recorded(_runtime, monkeypatch):
    loader, recorder = _runtime
    output = AIMessage(
        content="", additional_kwargs={"reasoning_content": "FINAL: reasoned"}
    )
    _collect(_fake_agent(_events(output)), monkeypatch, loader)
    assert _response_payloads(recorder) == ["FINAL: reasoned"]


def test_chat_result_generations_output_is_recorded(_runtime, monkeypatch):
    loader, recorder = _runtime
    output = ChatResult(
        generations=[ChatGeneration(message=AIMessage(content="gen final"))]
    )
    _collect(_fake_agent(_events(output)), monkeypatch, loader)
    assert _response_payloads(recorder) == ["gen final"]


def test_streamed_chunks_fallback_when_end_output_empty(_runtime, monkeypatch):
    loader, recorder = _runtime
    chunks = [
        AIMessageChunk(content=[{"type": "text", "text": "streamed "}]),
        AIMessageChunk(content="answer"),
    ]
    payloads = _collect(
        _fake_agent(_events(AIMessage(content=""), chunks=chunks)),
        monkeypatch,
        loader,
    )
    assert _response_payloads(recorder) == ["streamed answer"]
    thoughts = [p["content"] for p in payloads if p.get("event_type") == "thought"]
    assert thoughts == ["streamed ", "answer"]


def test_extract_llm_response_text_dict_shapes():
    assert (
        streaming_mod._extract_llm_response_text(
            {"messages": [{"content": "old"}, {"content": "new"}]}
        )
        == "new"
    )
    assert (
        streaming_mod._extract_llm_response_text(
            {"messages": [{"content": [{"text": "block"}]}]}
        )
        == "block"
    )
    assert streaming_mod._extract_llm_response_text("plain") == "plain"
    assert streaming_mod._extract_llm_response_text(None) == ""


def test_prompt_messages_flatten_block_content():
    ev = {
        "data": {
            "input": {
                "messages": [HumanMessage(content=[{"type": "text", "text": "hello"}])]
            }
        }
    }
    assert streaming_mod._prompt_messages(ev) == [("human", "hello")]
