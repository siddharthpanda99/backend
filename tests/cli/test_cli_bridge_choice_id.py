"""Backend CLI bridge: choice_id forwarding (Track U item 6).

``CliInvokeRequest`` must carry ``choice_id`` (additive, payload-level
per dispatcher.py Track L protocol) and ``invoke_cli`` must forward it
to ``run_cli_invoke`` only when present — absent leaves the payload
byte-identical to the pre-field shape. Flag/approval behaviour is
unchanged (dispatcher still owns the gate via ``via_http=True``).
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import importlib

# NOTE: routes/__init__.py re-exports the APIRouter as ``router``, which
# shadows the submodule attribute — import_module returns the module.
cli_router = importlib.import_module("app.modules.cli.routes.router")


@pytest.fixture()
def captured(monkeypatch):
    calls: list[dict] = []

    def _fake_invoke(payload, via_http=False):
        calls.append({"payload": dict(payload), "via_http": via_http})
        return {"ok": True, "exit_code": 0, "data": {"echo": True}}

    monkeypatch.setattr(cli_router, "run_cli_invoke", _fake_invoke)
    app = FastAPI()
    app.include_router(cli_router.router, prefix="/api/v1/cli")
    return TestClient(app), calls


def test_choice_id_forwarded_with_approval(captured):
    client, calls = captured
    resp = client.post(
        "/api/v1/cli/invoke",
        json={
            "node": "iil.search",
            "args": {"query": "x"},
            "approved": True,
            "choice_id": "etl_pipeline",
        },
    )
    assert resp.status_code == 200, resp.text
    assert calls and calls[0]["payload"]["choice_id"] == "etl_pipeline"
    assert calls[0]["payload"]["approved"] is True
    assert calls[0]["via_http"] is True


def test_choice_id_absent_payload_unchanged(captured):
    client, calls = captured
    resp = client.post(
        "/api/v1/cli/invoke",
        json={"node": "iil.search", "args": {"query": "x"}, "approved": True},
    )
    assert resp.status_code == 200, resp.text
    assert "choice_id" not in calls[0]["payload"]
    assert calls[0]["payload"] == {
        "node": "iil.search",
        "module": "",
        "method": "",
        "args": {"query": "x"},
        "approved": True,
    }
