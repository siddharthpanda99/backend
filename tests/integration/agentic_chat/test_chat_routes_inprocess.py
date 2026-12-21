"""In-process route tests for the agentic-chat Backend router (no live server).

R3.1 conversion of the live-server agentic-flow suite: these tests mount
``app.modules.agentic_chat.routes.router`` on a bare FastAPI app and drive it
with FastAPI's ``TestClient`` (ASGI transport, in-process). No socket is
opened, no dev-server socket is touched, and the suite passes
while other agents hot-restart the dev server.

Coverage vs. the live suite (``test_agentic_flow_integration.py``, now the
opt-in ``live`` marker):

- ``POST /chat`` LCA calculate happy path with exact seeded values
  (``flow_demo_co2 == 8.0``, ``climate_change == 8.0`` kg CO2-eq for
  ``sys_demo`` / EF3.0) asserted in BOTH the rich blocks and the nested
  tool-result payload.
- ETRM tool-not-enabled -> typed 400 (non-stream) and in-stream SSE
  ``error`` event carrying ``error_class == "ToolNotEnabledError"``
  (stream, where headers are already sent).
- Capability cap: ``dispatch.select_capabilities`` never selects more than
  ``MAX_ENABLED_CAPABILITIES`` (5) tools per turn. The cap is enforced in
  ``common_lib`` dispatch; the route's ``ChatResponse`` model does not
  expose ``selected_capabilities``, so the cap is asserted directly at the
  dispatch seam plus route-level (only the preferred tool is called even
  when >5 tools are enabled).
- ``GET /health``.

DB: the seeded SQLite file ``Backend/test.db`` at the repo root, located the
same way ``common_lib/modules/agentic_chat/tests/test_dispatch.py`` does
(the ``Backend Monorepo/Backend/test.db`` sibling is a 0-byte placeholder).
"""

from __future__ import annotations

import json
import os
import sys
import uuid
from pathlib import Path

# Locate the seeded SQLite DB relative to this file before any common_lib /
# app import touches database configuration.
# parents[5] == repo root, parents[4] == "Backend Monorepo".
_CANDIDATES = [
    Path(__file__).resolve().parents[5] / "Backend" / "test.db",
    Path(__file__).resolve().parents[4] / "Backend" / "test.db",
]
_REPO_DB = next(
    (p for p in _CANDIDATES if p.exists() and p.stat().st_size > 0), _CANDIDATES[0]
)
if _REPO_DB.exists():
    os.environ.setdefault("DATABASE_URL", f"sqlite:///{_REPO_DB}")

# Self-bootstrap import paths (same inserts as tests/integration/conftest.py)
# so the module imports cleanly regardless of the pytest invocation cwd:
# when rootdir is this directory, parent conftests above it are not loaded
# (confcutdir), and `app` / `common_lib` would otherwise be unresolvable
# when pytest is launched from "Backend Monorepo" instead of "Backend".
_BACKEND_ROOT = Path(__file__).resolve().parents[3]
_COMMON_LIB_SRC = (
    Path(__file__).resolve().parents[4] / "Python Libs" / "common_lib" / "src"
)
for _p in (str(_BACKEND_ROOT), str(_COMMON_LIB_SRC)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pytest  # noqa: E402
from fastapi import FastAPI  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.modules.agentic_chat.routes import router  # noqa: E402
from common_lib.modules.agentic_chat.dispatch import (  # noqa: E402
    MAX_ENABLED_CAPABILITIES,
    select_capabilities,
)

pytestmark = pytest.mark.integration

requires_db = pytest.mark.skipif(
    not _REPO_DB.exists() or _REPO_DB.stat().st_size == 0,
    reason="seeded Backend/test.db not present",
)

LCA_MESSAGE = (
    "Calculate life cycle assessment for sys_demo using EF3.0, "
    "include inventory and impact assessment"
)


def _instance_id(tag: str) -> str:
    """Unique per test: the route caches chat instances by instance_id and
    the first-created config wins, so reuse across tests would leak config."""
    return f"{tag}-{uuid.uuid4().hex[:8]}"


def _payload(
    instance_id: str, usecase_id: str, enabled_tools: list, message: str
) -> dict:
    return {
        "instance_id": instance_id,
        "config": {
            "usecase_id": usecase_id,
            "enabled_tools": enabled_tools,
            "model": "inprocess-test",
        },
        "message": message,
        "stream": False,
    }


@pytest.fixture(scope="module")
def client() -> TestClient:
    """Bare app with only the agentic-chat router mounted at its production
    prefix (``/api/v1/agentic-chat``, cf. ``app/core/routers.py``)."""
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/agentic-chat")
    return TestClient(app, raise_server_exceptions=False)


def _parse_sse(text: str) -> list:
    events = []
    for line in text.splitlines():
        if line.startswith("data: "):
            events.append(json.loads(line[len("data: ") :]))
    return events


class TestHealthEndpoint:
    def test_health_returns_healthy(self, client: TestClient):
        resp = client.get("/api/v1/agentic-chat/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["service"] == "agentic-chat"


@requires_db
class TestLCAChatRoute:
    def test_lca_calculate_exact_demo_values(self, client: TestClient):
        resp = client.post(
            "/api/v1/agentic-chat/chat",
            json=_payload(
                _instance_id("lca-calc"), "lca", ["lca.calculate"], LCA_MESSAGE
            ),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()

        assert body["tool_calls"][0]["name"] == "lca.calculate"
        assert body["tool_results"][0]["success"] is True
        assert body["conversation_id"]

        # Exact seeded values in the nested tool-result payload.
        inner = body["tool_results"][0]["result"]["result"]
        flows = inner["results"]["lci"]["values"]["elementary_flows"]
        assert flows["flow_demo_co2"] == 8.0
        categories = inner["results"]["lcia"]["values"]["categories"]
        assert categories["climate_change"]["value"] == 8.0
        assert categories["climate_change"]["unit"] == "kg CO2-eq"

        # Same exact values shaped into the rich blocks.
        rows = {
            tuple(row[:2]): row
            for block in body["blocks"]
            for row in block["data"].get("rows", [])
        }
        assert rows[("flow_demo_co2", 8.0)][1] == 8.0
        assert rows[("climate_change", 8.0)][1] == 8.0
        stat_values = [
            block["data"].get("value")
            for block in body["blocks"]
            if block["component_id"] == "stat_card"
        ]
        assert 8.0 in stat_values

    def test_lca_stream_completes_with_blocks(self, client: TestClient):
        resp = client.post(
            "/api/v1/agentic-chat/chat/stream",
            json=_payload(
                _instance_id("lca-stream"), "lca", ["lca.calculate"], LCA_MESSAGE
            ),
        )
        assert resp.status_code == 200, resp.text
        events = _parse_sse(resp.text)
        types = [e["type"] for e in events]
        assert types[0] == "start"
        assert types[-1] == "complete"
        assert "error" not in types
        block_events = [e for e in events if e["type"] == "block"]
        assert block_events, "expected at least one rich block event"
        tables = [e["data"] for e in block_events if isinstance(e["data"], dict)]
        assert any(b.get("component_id") == "rich_table" for b in tables)

    def test_lca_health_via_route(self, client: TestClient):
        resp = client.post(
            "/api/v1/agentic-chat/chat",
            json=_payload(
                _instance_id("lca-health"),
                "lca",
                ["lca.health"],
                "LCA health status check",
            ),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["tool_calls"][0]["name"] == "lca.health"
        assert body["tool_results"][0]["success"] is True


@requires_db
class TestETRMChatRoute:
    def test_etrm_health_via_route(self, client: TestClient):
        resp = client.post(
            "/api/v1/agentic-chat/chat",
            json=_payload(
                _instance_id("etrm-health"),
                "etrm",
                ["etrm.health"],
                "ETRM health status check",
            ),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert body["tool_calls"][0]["name"] == "etrm.health"
        assert body["tool_results"][0]["success"] is True

    def test_etrm_tool_not_enabled_returns_typed_400(self, client: TestClient):
        # trade.capture intent, but only etrm.health is enabled for the session.
        resp = client.post(
            "/api/v1/agentic-chat/chat",
            json=_payload(
                _instance_id("etrm-off"),
                "etrm",
                ["etrm.health"],
                "Capture a trade for BP at Henry Hub",
            ),
        )
        assert resp.status_code == 400, resp.text
        detail = resp.json()["detail"]
        assert "etrm.trade.capture" in detail
        assert "not in this session's enabled_tools" in detail

    def test_etrm_tool_not_enabled_stream_emits_error_event(self, client: TestClient):
        # Streaming: headers are already sent when dispatch raises, so the
        # typed error surfaces as an in-stream SSE ERROR event (HTTP 200).
        resp = client.post(
            "/api/v1/agentic-chat/chat/stream",
            json=_payload(
                _instance_id("etrm-off-stream"),
                "etrm",
                ["etrm.health"],
                "Capture a trade for BP at Henry Hub",
            ),
        )
        assert resp.status_code == 200, resp.text
        events = _parse_sse(resp.text)
        error_events = [e for e in events if e["type"] == "error"]
        assert len(error_events) == 1
        assert error_events[0]["data"]["error_class"] == "ToolNotEnabledError"
        assert "etrm.trade.capture" in error_events[0]["data"]["message"]


class TestCapabilityCap:
    """The per-turn capability cap (MAX_ENABLED_CAPABILITIES) lives in
    ``common_lib`` dispatch; ``ChatResponse`` does not expose
    ``selected_capabilities``, so assert the cap at the dispatch seam and
    its route-visible effect (single preferred tool call)."""

    def test_select_capabilities_capped_at_five(self):
        tools = [f"tool.{i}" for i in range(8)]
        selected = select_capabilities(tools, tools)
        assert len(selected) == MAX_ENABLED_CAPABILITIES == 5

    def test_select_capabilities_intersects_enabled(self):
        selected = select_capabilities(["a"], ["a", "b", "c"])
        assert selected == ["a"]

    @requires_db
    def test_route_calls_only_preferred_tool_when_many_enabled(
        self, client: TestClient
    ):
        enabled = ["lca.calculate"] + [f"extra.tool_{i}" for i in range(7)]
        resp = client.post(
            "/api/v1/agentic-chat/chat",
            json=_payload(_instance_id("lca-cap"), "lca", enabled, LCA_MESSAGE),
        )
        assert resp.status_code == 200, resp.text
        body = resp.json()
        assert [tc["name"] for tc in body["tool_calls"]] == ["lca.calculate"]
