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
from common_lib.modules.agent_evals.flags import ENABLED_FLAG, set_flag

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
    finally:
        set_flag(ENABLED_FLAG, False)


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


def test_async_evaluator_job_no_persisted_schema() -> None:
    set_flag(ENABLED_FLAG, True)
    try:
        client = _client()
        resp = client.post(
            f"{PREFIX}/jobs/evaluator/evaluate",
            json={"evaluator_metadata": _metadata(), "context": {}},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["async"] is True
        assert body["persisted"] is False
        assert body["job_kind"] == "agent_evals.evaluator.evaluate"
        result = body["result"]
        assert result["execution_status"] == "skipped"
        assert result["outcome"] == "not_evaluated"
    finally:
        set_flag(ENABLED_FLAG, False)
