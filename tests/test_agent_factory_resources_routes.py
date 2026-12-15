"""Route coverage for Agent Factory resource accounting (budgets/limits/usage).

Exercises the wired ResourceAccountingService-backed endpoints (previously
stubs) against a real service on an in-memory SQLite engine.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.resources.service import ResourceAccountingService
from common_lib.modules.common.feature_flags import FeatureFlagStore

from app.modules.agent_factory.resources.routes import get_resource_service, router
from app.modules.auth.dependencies import require_tenant


@pytest.fixture()
def client_and_service():
    FeatureFlagStore._instance = None
    store = FeatureFlagStore()
    for flag in ("agent_factory", "agent_factory.resources"):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    service = ResourceAccountingService(engine=engine)

    app = FastAPI()
    app.include_router(router, prefix="/agent-factory/resources")
    app.dependency_overrides[get_resource_service] = lambda: service
    app.dependency_overrides[require_tenant] = lambda: "default"
    with TestClient(app) as client:
        yield client, service


def test_budget_crud_and_utilization(client_and_service):
    client, _ = client_and_service

    created = client.post(
        "/agent-factory/resources/budgets",
        json={
            "name": "march",
            "level": "tenant",
            "scope_id": "default",
            "limit_usd": 100.0,
            "limit_tokens": 10000,
            "tenant_id": "default",
        },
    )
    assert created.status_code == 200, created.text
    budget = created.json()
    assert budget["name"] == "march"
    assert budget["limit_usd"] == 100.0
    budget_id = budget["id"]

    fetched = client.get(f"/agent-factory/resources/budgets/{budget_id}")
    assert fetched.status_code == 200
    assert fetched.json()["id"] == budget_id

    listed = client.get("/agent-factory/resources/budgets")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    util = client.get(f"/agent-factory/resources/budgets/{budget_id}/utilization")
    assert util.status_code == 200
    assert util.json()["utilization_usd_pct"] == 0.0

    updated = client.patch(
        f"/agent-factory/resources/budgets/{budget_id}",
        json={"limit_usd": 250.0},
    )
    assert updated.status_code == 200
    assert updated.json()["limit_usd"] == 250.0

    missing = client.get(
        "/agent-factory/resources/budgets/00000000-0000-0000-0000-000000000000"
    )
    assert missing.status_code == 404

    deleted = client.delete(f"/agent-factory/resources/budgets/{budget_id}")
    assert deleted.status_code == 200
    assert deleted.json()["success"] is True


def test_resource_limits_and_usage(client_and_service):
    client, service = client_and_service

    created = client.post(
        "/agent-factory/resources/resource-limits",
        json={
            "name": "gpu-pool",
            "resource_type": "gpu",
            "total_available": 4,
            "unit": "count",
            "tenant_id": "default",
        },
    )
    assert created.status_code == 200, created.text
    assert created.json()["name"] == "gpu-pool"

    listed = client.get("/agent-factory/resources/resource-limits")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    limits = client.get("/agent-factory/resources/limits")
    assert limits.status_code == 200
    assert "gpu:gpu-pool" in limits.json()["limits"]

    usage = client.get("/agent-factory/resources/usage")
    assert usage.status_code == 200, usage.text
    body = usage.json()
    assert body["tokens"] == 0
    assert body["by_model"] == {}

    # recording spending through the service is reflected in usage/utilization
    budget = service.create_budget(
        {
            "name": "ops",
            "level": "tenant",
            "scope_id": "default",
            "limit_usd": 50.0,
        },
        "default",
    )
    service.record_spending(budget.id, usd=25.0, tenant_id="default")
    util = client.get(f"/agent-factory/resources/budgets/{budget.id}/utilization")
    assert util.status_code == 200
    assert util.json()["utilization_usd_pct"] == 50.0
