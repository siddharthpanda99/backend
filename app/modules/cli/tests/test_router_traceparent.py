"""CLI bridge router trace propagation (SOTA Wave F1).

Pre-fix break: ``POST /api/v1/cli/invoke`` never looked at request
headers, so the cli bridge client's trace ended at the socket. These
tests drive the real router through TestClient with the dispatcher
stubbed at the router module seam, asserting:

* a W3C ``traceparent`` header continues the SAME trace into the handler
  (``get_current_trace_id()`` inside ``run_cli_invoke`` matches),
* the trace id is echoed back as ``X-Trace-Id``,
* a malformed traceparent is logged-and-ignored (fresh trace), never a
  failed invocation.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry import trace
from opentelemetry.sdk.trace import TracerProvider
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

TRACE_ID = "a1b2c3d4e5f60718293a4b5c6d7e8f90"
PARENT_ID = "0123456789abcdef"
TRACEPARENT = f"00-{TRACE_ID}-{PARENT_ID}-01"


@pytest.fixture
def exporter(monkeypatch):
    sink = InMemorySpanExporter()
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(sink))
    monkeypatch.setattr(trace, "_TRACER_PROVIDER", provider, raising=False)
    return sink


@pytest.fixture
def client_and_capture(monkeypatch):
    import importlib

    # NB: importlib, not `import ... as` — routes/__init__ re-exports the
    # APIRouter object AS `router`, shadowing the submodule attribute.
    router_mod = importlib.import_module("app.modules.cli.routes.router")
    from common_lib.modules.integration.core.tracing import get_current_trace_id

    captured: dict = {}

    def fake_invoke(payload, via_http=False):
        captured["payload"] = payload
        captured["trace_id"] = get_current_trace_id()
        return {
            "ok": True,
            "node": payload.get("node"),
            "data": {"tasks": []},
            "exit_code": 0,
        }

    monkeypatch.setattr(router_mod, "run_cli_invoke", fake_invoke)
    app = FastAPI()
    app.include_router(router_mod.router, prefix="/api/v1/cli")
    return TestClient(app), captured


class TestRouterTraceparent:
    def test_traceparent_continues_into_handler(self, exporter, client_and_capture):
        client, captured = client_and_capture
        resp = client.post(
            "/api/v1/cli/invoke",
            json={"node": "cli.tasks.list", "args": {}, "approved": False},
            headers={"traceparent": TRACEPARENT},
        )
        assert resp.status_code == 200, resp.text
        assert captured["trace_id"] == TRACE_ID
        assert resp.headers.get("x-trace-id") == TRACE_ID
        server_spans = [
            s
            for s in exporter.get_finished_spans()
            if s.name == "POST /api/v1/cli/invoke"
        ]
        assert server_spans
        assert format(server_spans[0].context.trace_id, "032x") == TRACE_ID

    def test_malformed_traceparent_still_invokes(self, exporter, client_and_capture):
        client, captured = client_and_capture
        resp = client.post(
            "/api/v1/cli/invoke",
            json={"node": "cli.tasks.list", "args": {}, "approved": False},
            headers={"traceparent": "not-a-traceparent"},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["ok"] is True
        # Fresh trace started (handler still ran); never the bogus value.
        assert captured["trace_id"] != "not-a-traceparent"

    def test_no_header_still_invokes(self, exporter, client_and_capture):
        client, _captured = client_and_capture
        resp = client.post(
            "/api/v1/cli/invoke",
            json={"node": "cli.tasks.list", "args": {}, "approved": False},
        )
        assert resp.status_code == 200, resp.text
        assert resp.json()["ok"] is True


class TestBridgeToRouterEndToEnd:
    """One traced turn across layers, in-process (Backend subprocess was
    down at audit time; ASGITransport is the live-wire substitute):

    cli root span → bridge_client ``cli.bridge.invoke`` span + traceparent
    header → Backend router server span → dispatcher observes the SAME
    trace_id, echoed back as X-Trace-Id and carried on the router log.
    """

    def test_same_trace_id_across_bridge_and_router(
        self, exporter, client_and_capture, caplog
    ):
        import logging

        import httpx

        from common_lib.modules.cli.runtime.bridge_client import call_node_via_bridge
        from common_lib.modules.integration.core.tracing import start_root_span

        _client, captured = client_and_capture

        import json as _json

        def _to_router(request: httpx.Request) -> httpx.Response:
            # Live-wire substitute: forward the REAL bridge request (headers
            # included) into the real router via TestClient. (httpx's
            # ASGITransport cannot back a sync Client reused per-call.)
            resp = _client.post(
                str(request.url),
                json=_json.loads(request.content) if request.content else {},
                headers=dict(request.headers),
            )
            return httpx.Response(
                resp.status_code,
                json=resp.json()
                if resp.headers.get("content-type", "").startswith("application/json")
                else {},
                headers=dict(resp.headers),
            )

        transport = httpx.MockTransport(_to_router)

        with start_root_span("cli.turn.e2e") as root:
            root_trace_id = format(root.get_span_context().trace_id, "032x")
            with caplog.at_level(logging.INFO, logger="app.modules.cli.routes.router"):
                out = call_node_via_bridge(
                    "cli.tasks.list",
                    args={"verbose": True},
                    url="http://bridge.test",
                    transport=transport,
                )
        assert out  # serialised dispatcher data
        # Dispatcher observed the CLI turn's trace id (same across layers).
        assert captured["trace_id"] == root_trace_id
        # Router log record carries the same trace_id (grep-able debug key).
        invoke_logs = [
            r for r in caplog.records if r.getMessage() == "cli.http.invoke.completed"
        ]
        assert invoke_logs, [r.getMessage() for r in caplog.records]
        assert getattr(invoke_logs[-1], "trace_id", None) == root_trace_id
