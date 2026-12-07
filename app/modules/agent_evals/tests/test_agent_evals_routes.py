"""Thin `agent_evals` route tests.

No schema/DB/Alembic. No commits. Feature flag `agent_evals.enabled` OFF ->
typed 404. Reused `agent_evals` service + `@node` wrappers. No dup
`evaluation`/`hitl`. No `# noqa`. Absolute imports.
"""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.agent_evals.routes.router import router
from app.modules.auth.dependencies.authz import get_current_identity
from common_lib.modules.agent_evals.exceptions import CODE_FEATURE_DISABLED
from common_lib.modules.agent_evals.flags import ENABLED_FLAG, SCHEMA_FLAG, set_flag

PREFIX = "/api/v1/agent-evals"


def _client() -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix=PREFIX)
    app.dependency_overrides[get_current_identity] = lambda: None
    return TestClient(app)


def _metadata() -> dict[str, Any]:
    return {"id": "ev.test", "version": "1.0.0", "name": "Test evaluator"}


def test_flag_off_returns_typed_404() -> None:
    set_flag(ENABLED_FLAG, False)
    try:
        client = _client()
        resp = client.get(f"{PREFIX}/health")
        assert resp.status_code == 404
        detail = resp.json()["detail"]
        assert detail["code"] == CODE_FEATURE_DISABLED
        assert detail["status_hint"] == 404
        assert detail["error_class"] == "FeatureDisabledError"
    finally:
        set_flag(ENABLED_FLAG, False)


def test_nodes_paginated_when_flag_on() -> None:
    set_flag(ENABLED_FLAG, True)
    try:
        client = _client()
        resp = client.get(f"{PREFIX}/nodes", params={"limit": 1, "offset": 0})
        assert resp.status_code == 200
        body = resp.json()
        assert body["limit"] == 1
        assert body["offset"] == 0
        assert body["returned"] == 1
        assert body["total"] >= 1
        assert isinstance(body["data"], list)

        all_resp = client.get(f"{PREFIX}/nodes", params={"limit": 200, "offset": 0})
        assert all_resp.status_code == 200
        all_names = all_resp.json()["data"]
        assert "agent_evals.health" in all_names
        assert "agent_evals.evaluator.validate" in all_names
        assert "agent_evals.evaluator.evaluate" in all_names
        assert "agent_evals.apply_schema" in all_names
        assert "agent_evals_health" not in all_names
    finally:
        set_flag(ENABLED_FLAG, False)


def test_schema_status_reports_schema_not_applied() -> None:
    set_flag(ENABLED_FLAG, True)
    set_flag(SCHEMA_FLAG, False)
    try:
        client = _client()
        resp = client.get(f"{PREFIX}/schema-status")
        assert resp.status_code == 501
        detail = resp.json()["detail"]
        assert detail["error_class"] == "SchemaNotAppliedError"
        assert detail["code"] == "AGENT_EVALS_SCHEMA_NOT_APPLIED"
        assert detail["status_hint"] == 501
    finally:
        set_flag(ENABLED_FLAG, False)
        set_flag(SCHEMA_FLAG, False)


def test_all_routes_declare_response_model_and_schema_status_is_mounted() -> None:
    from app.modules.agent_evals.routes.router import router as agent_evals_router

    routes = [
        route for route in agent_evals_router.routes if getattr(route, "methods", None)
    ]
    assert routes
    for route in routes:
        assert route.response_model is not None, route.path
    paths = {route.path for route in routes}
    assert "/schema-status" in paths
    assert "/nodes" in paths


def test_evaluator_validate_reuses_node_when_flag_on() -> None:
    set_flag(ENABLED_FLAG, True)
    try:
        client = _client()
        resp = client.post(
            f"{PREFIX}/evaluator/validate",
            json={"evaluator_metadata": _metadata(), "context": {}},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["valid"] is True
    finally:
        set_flag(ENABLED_FLAG, False)


def test_async_evaluator_job_no_persisted_schema_unknown_evaluator_honest(
    monkeypatch: Any,
) -> None:
    set_flag(ENABLED_FLAG, True)
    try:
        from common_lib.modules.agent_evals.runs.orchestrator import (
            get_agent_eval_runner,
        )

        monkeypatch.setattr(
            get_agent_eval_runner(), "_persist_result", lambda *args, **kwargs: False
        )
        client = _client()
        resp = client.post(
            f"{PREFIX}/jobs/evaluator/evaluate",
            json={"evaluator_metadata": _metadata(), "context": {}},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["async"] is True
        assert body["persisted"] == body["result"]["persisted"]
        assert body["job_kind"] == "agent_evals.evaluator.evaluate"
        result = body["result"]
        assert result["execution_status"] == "failed"
        assert result["outcome"] == "not_evaluated"
        assert result["outcome"] != "pass"
        assert result["failure_diagnostic"]["code"] == "AGENT_EVALS_UNKNOWN_EVALUATOR"
    finally:
        set_flag(ENABLED_FLAG, False)
