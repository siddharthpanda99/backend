"""CLI bridge router — APIFIRST bearer gate + version health (Track APIFIRST).

Default (``CLI_BRIDGE_REQUIRE_AUTH`` unset): unauthenticated, unchanged.
Required: 401 without/with wrong bearer, 200 with the configured token
(env ``CLI_BRIDGE_TOKEN`` or the bundled token file). Health is public
and reports ``version`` + ``auth_required`` (never token material).
Dummy tokens only — this suite must never carry a real credential.
"""

from __future__ import annotations

import importlib

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

ENV_VARS = ("CLI_BRIDGE_REQUIRE_AUTH", "CLI_BRIDGE_TOKEN", "NEXUS_GLOBAL_DATA")


@pytest.fixture
def client_and_capture(monkeypatch, tmp_path):
    router_mod = importlib.import_module("app.modules.cli.routes.router")
    for var in ENV_VARS:
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NEXUS_GLOBAL_DATA", str(tmp_path))

    captured: dict = {}

    def fake_invoke(payload, via_http=False):
        captured["payload"] = payload
        return {
            "ok": True,
            "node": payload.get("node"),
            "data": {"tasks": []},
            "exit_code": 0,
        }

    monkeypatch.setattr(router_mod, "run_cli_invoke", fake_invoke)
    app = FastAPI()
    app.include_router(router_mod.router, prefix="/api/v1/cli")
    return TestClient(app), captured, router_mod, tmp_path


PAYLOAD = {"node": "cli.tasks.list", "args": {}, "approved": False}


class TestAuthGate:
    def test_default_no_auth_required(self, client_and_capture):
        client, _captured, _mod, _tmp = client_and_capture
        resp = client.post("/api/v1/cli/invoke", json=PAYLOAD)
        assert resp.status_code == 200, resp.text

    def test_required_without_token_is_401(self, client_and_capture, monkeypatch):
        client, captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_REQUIRE_AUTH", "1")
        monkeypatch.setenv("CLI_BRIDGE_TOKEN", "dummy-server-token")
        resp = client.post("/api/v1/cli/invoke", json=PAYLOAD)
        assert resp.status_code == 401
        assert "payload" not in captured  # dispatcher never reached

    def test_required_wrong_token_is_401(self, client_and_capture, monkeypatch):
        client, _captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_REQUIRE_AUTH", "1")
        monkeypatch.setenv("CLI_BRIDGE_TOKEN", "dummy-server-token")
        resp = client.post(
            "/api/v1/cli/invoke",
            json=PAYLOAD,
            headers={"Authorization": "Bearer wrong-token"},
        )
        assert resp.status_code == 401

    def test_required_correct_env_token_is_200(self, client_and_capture, monkeypatch):
        client, captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_REQUIRE_AUTH", "1")
        monkeypatch.setenv("CLI_BRIDGE_TOKEN", "dummy-server-token")
        resp = client.post(
            "/api/v1/cli/invoke",
            json=PAYLOAD,
            headers={"Authorization": "Bearer dummy-server-token"},
        )
        assert resp.status_code == 200, resp.text
        assert captured["payload"]["node"] == "cli.tasks.list"

    def test_required_bundled_token_file_is_200(self, client_and_capture, monkeypatch):
        client, _captured, _mod, tmp_path = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_REQUIRE_AUTH", "1")
        token_file = tmp_path / "serve" / "cli-bridge.token"
        token_file.parent.mkdir(parents=True)
        token_file.write_text("dummy-file-token", encoding="utf-8")
        resp = client.post(
            "/api/v1/cli/invoke",
            json=PAYLOAD,
            headers={"Authorization": "Bearer dummy-file-token"},
        )
        assert resp.status_code == 200, resp.text

    def test_required_but_no_token_configured_fails_closed(
        self, client_and_capture, monkeypatch
    ):
        client, captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_REQUIRE_AUTH", "1")
        resp = client.post(
            "/api/v1/cli/invoke",
            json=PAYLOAD,
            headers={"Authorization": "Bearer anything"},
        )
        assert resp.status_code == 401
        assert "payload" not in captured


class TestHealthVersion:
    def test_health_reports_version_and_auth_flag(
        self, client_and_capture, monkeypatch
    ):
        client, _captured, _mod, _tmp = client_and_capture
        resp = client.get("/api/v1/cli/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["ok"] is True
        assert body["version"]
        assert body["auth_required"] is False
        monkeypatch.setenv("CLI_BRIDGE_REQUIRE_AUTH", "1")
        body = client.get("/api/v1/cli/health").json()
        assert body["auth_required"] is True
        assert "dummy" not in str(body)  # never token material


class TestBridgeClientEndToEndAuth:
    """bridge_client → router via MockTransport: token + version headers."""

    def test_bridge_sends_bearer_and_router_accepts(
        self, client_and_capture, monkeypatch
    ):
        import json as _json

        import httpx

        from common_lib.modules.cli.runtime.bridge_client import call_node_via_bridge

        client, captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_REQUIRE_AUTH", "1")
        monkeypatch.setenv("CLI_BRIDGE_TOKEN", "dummy-e2e-token")
        monkeypatch.setenv("NEXUS_API_TOKEN", "dummy-e2e-token")

        def _to_router(request: httpx.Request) -> httpx.Response:
            resp = client.post(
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

        out = call_node_via_bridge(
            "cli.tasks.list",
            args={},
            url="http://bridge.test",
            transport=httpx.MockTransport(_to_router),
        )
        assert out
        assert captured["payload"]["node"] == "cli.tasks.list"


class TestEntitlementGate:
    PRO_PAYLOAD = {"node": "orchestration.universal_search", "args": {"q": "x"}, "approved": True}

    def test_pro_node_free_plan_is_403_entitlement(self, client_and_capture, monkeypatch):
        client, captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_PLAN", "free")
        resp = client.post("/api/v1/cli/invoke", json=self.PRO_PAYLOAD)
        assert resp.status_code == 403
        assert "entitlement_required" in resp.json()["detail"]
        assert "payload" not in captured  # dispatcher never reached

    def test_pro_node_with_pro_plan_executes(self, client_and_capture, monkeypatch):
        client, captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_PLAN", "pro")
        resp = client.post("/api/v1/cli/invoke", json=self.PRO_PAYLOAD)
        assert resp.status_code == 200, resp.text
        assert captured["payload"]["node"] == "orchestration.universal_search"

    def test_pro_node_with_enterprise_plan_executes(self, client_and_capture, monkeypatch):
        client, _captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_PLAN", "enterprise")
        resp = client.post("/api/v1/cli/invoke", json=self.PRO_PAYLOAD)
        assert resp.status_code == 200, resp.text

    def test_free_node_unaffected_by_plan(self, client_and_capture, monkeypatch):
        client, _captured, _mod, _tmp = client_and_capture
        monkeypatch.setenv("CLI_BRIDGE_PLAN", "free")
        resp = client.post("/api/v1/cli/invoke", json=PAYLOAD)
        assert resp.status_code == 200, resp.text

    def test_health_reports_entitlement_table_size(self, client_and_capture):
        client, _captured, _mod, _tmp = client_and_capture
        body = client.get("/api/v1/cli/health").json()
        assert body["entitlement_table_size"] >= 1
