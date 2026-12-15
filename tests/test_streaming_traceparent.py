"""SSE streaming traceparent continuation (SOTA Wave F2).

Pre-fix: ``stream_agent_generator`` never looked at request headers, so an
SSE turn's trace ended at the socket. These tests drive the real generator
with a fake LangGraph source (same seam as ``test_streaming_token_usage``)
and the real ``POST /stream`` handler via TestClient, asserting:

* a valid W3C ``traceparent`` continues the SAME trace into every inner
  pull and the server span ends with that trace_id when the stream ends,
* a malformed traceparent starts a fresh trace and the stream completes,
* client disconnect (``aclose`` / GeneratorExit) still ends the span and
  closes the inner generator,
* the route handler forwards request headers into the generator.
"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from app.modules.agents.runtime.core import streaming as streaming_mod

TRACE_ID = "b2c3d4e5f60718293a4b5c6d7e8f90a1"
PARENT_ID = "0123456789abcdef"
TRACEPARENT = f"00-{TRACE_ID}-{PARENT_ID}-01"
SPAN_NAME = "POST /api/v1/agents/runtime/stream"


@pytest.fixture()
def exporter(monkeypatch):
    sink = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(sink))
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider, raising=False)
    return sink


class _DummyRecorder:
    def __getattr__(self, _name):
        return lambda *a, **kw: None


def _fake_agent(events, captured: dict):
    async def _gen():
        from common_lib.modules.integration.core.tracing import get_current_trace_id

        captured["inner_closed"] = False
        try:
            for ev in events:
                captured.setdefault("trace_ids", []).append(get_current_trace_id())
                yield ev
        finally:
            captured["inner_closed"] = True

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
    monkeypatch.setattr(loader, "get_master_agent", lambda: _fake_agent([], {}))
    import common_lib.modules.orchestration.agents.agent.tracing as tracing_pkg

    monkeypatch.setattr(tracing_pkg, "TraceRecorder", lambda _mem: _DummyRecorder())
    import common_lib.modules.integration.ports.observability.tracing_port as tport

    monkeypatch.setattr(tport, "get_current_correlation_id", lambda: None)
    import common_lib.modules.observability.constants as consts

    monkeypatch.setattr(consts, "TRACE_FULL_PAYLOADS", False)
    import app.core.common_lib_integration as cli_mod

    monkeypatch.setattr(cli_mod, "common_memory", object(), raising=False)
    return loader


def _events():
    return [
        {"event": "on_llm_start", "name": "agent_thinking", "data": {"input": {}}},
        {
            "event": "on_chat_model_end",
            "name": "agent_thinking",
            "data": {"output": {}},
        },
    ]


def _collect(agent, monkeypatch, loader, **kwargs) -> list[dict]:
    monkeypatch.setattr(loader, "get_master_agent", lambda: agent)

    async def _run():
        out = []
        async for chunk in streaming_mod.stream_agent_generator(
            message="hi", session_id="s1", **kwargs
        ):
            for line in chunk.splitlines():
                if line.startswith("data: "):
                    out.append(json.loads(line[6:]))
        return out

    return asyncio.run(_run())


def test_traceparent_continues_into_stream_and_span_ends(
    exporter, _patched_runtime, monkeypatch
):
    loader = _patched_runtime
    captured: dict = {}
    payloads = _collect(
        _fake_agent(_events(), captured),
        monkeypatch,
        loader,
        request_headers={"traceparent": TRACEPARENT},
    )
    assert payloads, "stream must emit events"
    assert all(p.get("trace_id") == TRACE_ID for p in payloads), payloads
    assert captured["trace_ids"], "inner pulls must have observed the span"
    assert all(t == TRACE_ID for t in captured["trace_ids"]), captured["trace_ids"]
    spans = [s for s in exporter.get_finished_spans() if s.name == SPAN_NAME]
    assert spans, "server span must be finished (ended) at stream end"
    assert format(spans[0].context.trace_id, "032x") == TRACE_ID


def test_malformed_traceparent_still_completes_with_fresh_trace(
    exporter, _patched_runtime, monkeypatch
):
    loader = _patched_runtime
    captured: dict = {}
    payloads = _collect(
        _fake_agent(_events(), captured),
        monkeypatch,
        loader,
        request_headers={"traceparent": "not-a-traceparent"},
    )
    assert payloads, "malformed header must never fail the stream"
    assert captured["trace_ids"]
    fresh = captured["trace_ids"][0]
    assert fresh and fresh != "not-a-traceparent"
    assert len(fresh) == 32 and all(c in "0123456789abcdef" for c in fresh)
    spans = [s for s in exporter.get_finished_spans() if s.name == SPAN_NAME]
    assert spans and format(spans[0].context.trace_id, "032x") == fresh


def test_client_disconnect_ends_span_and_closes_inner(
    exporter, _patched_runtime, monkeypatch
):
    loader = _patched_runtime
    captured: dict = {}

    async def _one_then_close():
        events = [{"event": "on_llm_start", "name": "x", "data": {"input": {}}}]

        # Long-lived fake: second pull would block if ever reached.
        async def _blocking():
            from common_lib.modules.integration.core.tracing import (
                get_current_trace_id,
            )

            captured["trace_ids"] = [get_current_trace_id()]
            try:
                yield events[0]
                await asyncio.sleep(3600)
                yield events[0]
            finally:
                captured["inner_closed"] = True

        class _Graph:
            def get_state(self, _cfg):
                raise RuntimeError("no checkpointer in test")

            def update_state(self, *_a, **_kw):
                raise RuntimeError("no checkpointer in test")

            def astream_events(self, *_a, **_kw):
                from common_lib.modules.integration.core.tracing import (
                    get_current_trace_id,
                )

                captured["trace_ids"] = [get_current_trace_id()]
                return _blocking()

        monkeypatch.setattr(
            loader, "get_master_agent", lambda: SimpleNamespace(graph=_Graph())
        )
        gen = streaming_mod.stream_agent_generator(
            message="hi",
            session_id="s1",
            request_headers={"traceparent": TRACEPARENT},
        )
        first = await gen.__anext__()
        assert first.startswith("data:")
        second = await gen.__anext__()  # pulls the fake stream once
        assert second.startswith("data:")
        await gen.aclose()  # client disconnect -> GeneratorExit inside wrapper
        return captured

    asyncio.run(_one_then_close())
    assert captured.get("trace_ids") == [TRACE_ID]
    assert captured.get("inner_closed") is True
    spans = [s for s in exporter.get_finished_spans() if s.name == SPAN_NAME]
    assert spans and format(spans[0].context.trace_id, "032x") == TRACE_ID


def test_route_handler_forwards_traceparent_headers(monkeypatch):
    import importlib

    router_mod = importlib.import_module("app.modules.agents.routes.runtime_routes")
    captured: dict = {}

    async def fake_stream(*args, **kwargs):
        captured["args"] = args
        captured["kwargs"] = kwargs
        yield 'data: {"event_type": "agent_complete", "content": "ok"}\n\n'

    monkeypatch.setattr(router_mod, "stream_agent_generator", fake_stream)
    import common_lib.modules.agents.chat_settings.service as chat_settings

    monkeypatch.setattr(
        chat_settings, "get_settings", lambda *_a, **_k: {}, raising=False
    )
    monkeypatch.setattr(
        chat_settings,
        "get_chat_settings_service",
        lambda: SimpleNamespace(get_settings=lambda _sid: {}),
        raising=False,
    )

    app = FastAPI()
    app.include_router(router_mod.router, prefix="/api/v1/agents/runtime")
    client = TestClient(app)
    resp = client.post(
        "/api/v1/agents/runtime/stream",
        json={"message": "hi", "session_id": "s1"},
        headers={"traceparent": TRACEPARENT},
    )
    assert resp.status_code == 200, resp.text
    assert "agent_complete" in resp.text
    forwarded = captured["kwargs"].get("request_headers") or {}
    # Starlette lower-cases header keys.
    assert forwarded.get("traceparent") == TRACEPARENT
