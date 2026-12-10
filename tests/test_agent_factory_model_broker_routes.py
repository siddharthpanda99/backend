"""Route coverage for the NAOE §14 model broker and routing policies."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

import common_lib.modules.agent_factory.feature_flags  # noqa: F401
import common_lib.modules.agent_factory.agents.flags  # noqa: F401
from common_lib.modules.agent_factory.agents.runtime_adapter import (
    AgentRuntimeAdapter,
    RuntimeCapabilities,
    RuntimeHealth,
    RuntimeSessionHandle,
    RuntimeSessionSpec,
    get_runtime_adapter_registry,
    register_runtime_adapter,
    resolve_runtime_adapter,
)
from common_lib.modules.agent_factory.agents.runtime_exceptions import (
    RuntimeAdapterUnavailableError,
)
from common_lib.modules.agent_factory.resources.broker import ModelBroker
from common_lib.modules.agent_factory.resources.models import BudgetCreate, BudgetLevel
from common_lib.modules.agent_factory.resources.service import ResourceAccountingService
from common_lib.modules.common.feature_flags import FeatureFlagStore

from app.modules.agent_factory.resources.routes import get_model_broker, router
from app.modules.auth.dependencies import require_tenant


class _RouteLifecycleAdapter(AgentRuntimeAdapter):
    provider = "test"

    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict]] = []

    def start_session(self, spec: RuntimeSessionSpec) -> RuntimeSessionHandle:
        return RuntimeSessionHandle(
            provider=self.provider, session_id=spec.session_id, agent_id=spec.agent_id
        )

    def stop_session(self, handle: RuntimeSessionHandle) -> None:
        return None

    def health(self) -> RuntimeHealth:
        return RuntimeHealth(provider=self.provider, healthy=True)

    def capabilities(self) -> RuntimeCapabilities:
        return RuntimeCapabilities(
            provider=self.provider,
            runtime_kind="test",
            supports_model_warmup=True,
            supports_model_unload=True,
        )

    def warm_up_model(self, model, execution_environment=None):
        self.calls.append(("warm", model, dict(execution_environment or {})))
        return {"warmed": model}

    def unload_model(self, model, execution_environment=None):
        self.calls.append(("unload", model, dict(execution_environment or {})))
        return {"unloaded": model}


class _UnavailableRouteAdapter(_RouteLifecycleAdapter):
    provider = "unavailable"

    def warm_up_model(self, model, execution_environment=None):
        raise RuntimeAdapterUnavailableError(
            f"provider {self.provider!r} runtime is not reachable",
            provider=self.provider,
        )

    def unload_model(self, model, execution_environment=None):
        raise RuntimeAdapterUnavailableError(
            f"provider {self.provider!r} runtime is not reachable",
            provider=self.provider,
        )


@pytest.fixture()
def broker_and_client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in (
        "agent_factory",
        "agent_factory.resources",
        "agent_factory.agents",
        "agent_factory.agents.runtime_adapters",
    ):
        store.set_enabled(flag, True, persist=False)

    lifecycle_adapter = _RouteLifecycleAdapter()
    register_runtime_adapter("test", lifecycle_adapter)

    try:
        engine = create_engine(
            "sqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
        )
        broker = ModelBroker(engine=engine)

        app = FastAPI()
        app.include_router(router, prefix="/agent-factory/resources")
        app.dependency_overrides[get_model_broker] = lambda: broker
        app.dependency_overrides[require_tenant] = lambda: "default"
        with TestClient(app) as client:
            yield broker, engine, client
    finally:
        get_runtime_adapter_registry().unregister("test")


def _register(client, name, **overrides):
    payload = {
        "name": name,
        "provider": "test",
        "model": f"{name}-v1",
        "capabilities": ["text"],
        "roles": ["worker"],
        "context_window": 8192,
        "max_output_tokens": 2048,
        "cost_per_1k_input": 0.2,
        "cost_per_1k_output": 0.2,
        "latency_ms": 20,
        "quality_score": 0.7,
        "is_local": True,
        "max_concurrency": 1,
    }
    payload.update(overrides)
    response = client.post("/agent-factory/resources/models", json=payload)
    assert response.status_code == 200, response.text
    return response.json()


def test_model_broker_and_routing_routes(broker_and_client):
    _, engine, client = broker_and_client

    local = _register(client, "local-fast")
    cloud = _register(
        client,
        "cloud-cheap",
        is_local=False,
        cost_per_1k_input=0.05,
        cost_per_1k_output=0.05,
        latency_ms=80,
        context_window=32768,
        quality_score=0.9,
    )

    listed = client.get("/agent-factory/resources/models")
    assert listed.status_code == 200
    assert listed.json()["count"] == 2
    assert client.get(f"/agent-factory/resources/models/{local['id']}").json()["name"] == "local-fast"

    loaded = client.patch(
        f"/agent-factory/resources/models/{local['id']}/load-state",
        json={"state": "loaded", "execution_environment": {"device": "cuda"}},
    )
    assert loaded.status_code == 200
    assert loaded.json()["load_state"] == "loaded"
    adapter = resolve_runtime_adapter("test")
    assert adapter.calls == [("warm", "local-fast-v1", {"device": "cuda"})]

    unloaded = client.patch(
        f"/agent-factory/resources/models/{local['id']}/load-state",
        json={"state": "unloaded"},
    )
    assert unloaded.status_code == 200
    assert unloaded.json()["load_state"] == "unloaded"
    assert adapter.calls[-1] == ("unload", "local-fast-v1", {})

    assert client.patch(
        f"/agent-factory/resources/models/{local['id']}/load-state",
        json={"state": "bogus"},
    ).status_code == 400

    policy = client.post(
        "/agent-factory/resources/routing-policies",
        json={"name": "cheap-cloud", "strategy": "cost", "prefer_local": False},
    )
    assert policy.status_code == 200, policy.text
    policy_id = policy.json()["id"]
    assert client.get("/agent-factory/resources/routing-policies").json()["count"] == 1
    assert client.get(f"/agent-factory/resources/routing-policies/{policy_id}").json()["name"] == "cheap-cloud"

    updated = client.put(
        f"/agent-factory/resources/routing-policies/{policy_id}",
        json={
            "name": "cheap-cloud",
            "strategy": "cost",
            "priority": 5,
            "prefer_local": False,
        },
    )
    assert updated.status_code == 200
    assert updated.json()["priority"] == 5

    selected = client.post(
        "/agent-factory/resources/route/select",
        json={"policy": policy_id},
    )
    assert selected.status_code == 200
    assert selected.json()["model"]["name"] == "cloud-cheap"
    assert "strategy=cost" in selected.json()["reason"]

    assert (
        client.post(
            "/agent-factory/resources/route/select",
            json={"strategy": "local_only"},
        ).json()["model"]["name"]
        == "local-fast"
    )

    accounting = ResourceAccountingService(engine=engine)
    budget = accounting.create_budget(
        BudgetCreate(
            name="route-budget",
            level=BudgetLevel.TENANT,
            scope_id="default",
            limit_usd=10.0,
        )
    )
    invocation = client.post(
        "/agent-factory/resources/invocations",
        json={
            "policy": policy_id,
            "context_tokens": 1000,
            "expected_output_tokens": 100,
            "budget_id": str(budget.id),
            "priority": 3,
        },
    )
    assert invocation.status_code == 200, invocation.text
    body = invocation.json()
    assert body["invocation"]["status"] == "queued"
    assert body["estimated_tokens"] == 1100

    finished = client.post(
        f"/agent-factory/resources/invocations/{body['invocation']['id']}/finish",
        json={"status": "completed", "tokens_used": 1100, "cost_usd": 0.02},
    )
    assert finished.status_code == 200
    assert finished.json()["status"] == "completed"
    assert accounting.get_budget(budget.id).spent_usd == pytest.approx(0.02)

    assert client.get(
        f"/agent-factory/resources/models/{local['id']}/concurrency"
    ).json()["active"] == 0
    assert client.get(
        f"/agent-factory/resources/models/{local['id']}/slots"
    ).json()["capacity"] == 1
    acquired = client.post(
        f"/agent-factory/resources/models/{local['id']}/slots/acquire",
        json={"timeout": 0.2},
    )
    assert acquired.status_code == 200
    assert acquired.json()["active"] == 1
    saturated = client.post(
        f"/agent-factory/resources/models/{local['id']}/slots/acquire",
        json={"timeout": 0.01},
    )
    assert saturated.status_code == 429
    released = client.post(
        f"/agent-factory/resources/models/{local['id']}/slots/release",
        json={},
    )
    assert released.status_code == 200
    assert released.json()["active"] == 0

    missing = client.get(
        "/agent-factory/resources/models/00000000-0000-0000-0000-000000000000"
    )
    assert missing.status_code == 404

    deleted = client.delete(
        f"/agent-factory/resources/routing-policies/{policy_id}"
    )
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get(
        f"/agent-factory/resources/routing-policies/{policy_id}"
    ).status_code == 404


def test_model_load_state_returns_503_for_unregistered_provider(broker_and_client):
    _, _, client = broker_and_client
    model = _register(client, "orphan-model", provider="unregistered-provider")

    response = client.patch(
        f"/agent-factory/resources/models/{model['id']}/load-state",
        json={"state": "loaded"},
    )

    assert response.status_code == 503
    assert "unregistered-provider" in response.json()["detail"]
    stored = client.get(f"/agent-factory/resources/models/{model['id']}")
    assert stored.json()["load_state"] == "failed"


def test_model_load_state_returns_503_for_unavailable_registered_adapter(
    broker_and_client,
):
    _, _, client = broker_and_client
    register_runtime_adapter("unavailable", _UnavailableRouteAdapter())
    try:
        model = _register(client, "unreachable-model", provider="unavailable")

        response = client.patch(
            f"/agent-factory/resources/models/{model['id']}/load-state",
            json={"state": "loaded"},
        )

        assert response.status_code == 503, response.text
        assert "runtime is not reachable" in response.json()["detail"]
        stored = client.get(f"/agent-factory/resources/models/{model['id']}")
        assert stored.json()["load_state"] == "failed"

        # The unloaded transition runs the adapter's unload path, which is just as
        # unavailable: same 503 and the same persisted failure marker.
        unload_model = _register(
            client, "unreachable-unload-model", provider="unavailable"
        )
        unload = client.patch(
            f"/agent-factory/resources/models/{unload_model['id']}/load-state",
            json={"state": "unloaded"},
        )

        assert unload.status_code == 503, unload.text
        assert "runtime is not reachable" in unload.json()["detail"]
        unloaded_stored = client.get(
            f"/agent-factory/resources/models/{unload_model['id']}"
        )
        assert unloaded_stored.json()["load_state"] == "failed"
    finally:
        get_runtime_adapter_registry().unregister("unavailable")


def test_model_broker_routes_enforce_tenant_isolation(broker_and_client):
    _, _, client = broker_and_client
    client.app.dependency_overrides[require_tenant] = lambda: "tenant-a"

    cross_tenant = client.post(
        "/agent-factory/resources/models",
        json={
            "name": "sneaky-model",
            "provider": "test",
            "model": "sneaky-v1",
            "tenant_id": "tenant-b",
        },
    )
    assert cross_tenant.status_code == 403

    assert client.get(
        "/agent-factory/resources/models", params={"tenant_id": "tenant-a"}
    ).json()["count"] == 0

    created = client.post(
        "/agent-factory/resources/models",
        json={
            "name": "tenant-a-model",
            "provider": "test",
            "model": "tenant-a-v1",
            "tenant_id": "tenant-a",
        },
    )
    assert created.status_code == 200

    own_models = client.get(
        "/agent-factory/resources/models", params={"tenant_id": "tenant-a"}
    )
    assert own_models.status_code == 200
    assert own_models.json()["count"] == 1

    assert client.get(
        "/agent-factory/resources/models", params={"tenant_id": "tenant-b"}
    ).status_code == 403
    assert client.get(
        f"/agent-factory/resources/models/{created.json()['id']}",
        params={"tenant_id": "tenant-b"},
    ).status_code == 403
    assert client.get(
        f"/agent-factory/resources/models/{created.json()['id']}/slots",
        params={"tenant_id": "tenant-b"},
    ).status_code == 403

    policy = client.post(
        "/agent-factory/resources/routing-policies",
        json={"name": "tenant-a-policy", "tenant_id": "tenant-a"},
    )
    assert policy.status_code == 200
    assert client.get(
        f"/agent-factory/resources/routing-policies/{policy.json()['id']}",
        params={"tenant_id": "tenant-b"},
    ).status_code == 403
    assert client.get(
        "/agent-factory/resources/routing-policies",
        params={"tenant_id": "tenant-b"},
    ).status_code == 403
    assert client.delete(
        f"/agent-factory/resources/routing-policies/{policy.json()['id']}",
        params={"tenant_id": "tenant-b"},
    ).status_code == 403

    assert client.post(
        "/agent-factory/resources/route/select",
        json={"tenant_id": "tenant-b"},
    ).status_code == 403
