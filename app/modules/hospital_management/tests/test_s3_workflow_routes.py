"""API tests for the hospital workflow routes."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine

from app.modules.hospital_management.routes import router
from common_lib.modules.app_builder.usecases.apps.hospital_management.core import flags
from common_lib.modules.app_builder.usecases.apps.hospital_management.workflows.service import (
    HospitalWorkflowService,
)

_ROUTES = "app.modules.hospital_management.routes.workflows"


@pytest.fixture
def entity_engine():
    from common_lib.modules.integration.ports.app_builder.entity_registry_port import (
        get_entity_instance_record,
        get_entity_type_definition_record,
        get_entity_type_version_record,
    )

    classes = (
        get_entity_type_definition_record(),
        get_entity_type_version_record(),
        get_entity_instance_record(),
    )
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    SQLModel.metadata.create_all(bind=engine, tables=[c.__table__ for c in classes])
    return engine


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/hospital")
    return TestClient(app)


@pytest.fixture
def flags_off(monkeypatch: pytest.MonkeyPatch):
    for dotted in flags.FLAGS:
        monkeypatch.delenv(flags._env_name(dotted), raising=False)
    flags.reset_cache()
    yield
    flags.reset_cache()


@pytest.fixture
def flags_on(flags_off, monkeypatch: pytest.MonkeyPatch):
    for dotted in (
        "HOSPITAL_MANAGEMENT__ENABLED",
        "HOSPITAL_MANAGEMENT__PERSISTENCE",
        "HOSPITAL_MANAGEMENT__ENCOUNTERS",
        "HOSPITAL_MANAGEMENT__ORDERS",
        "HOSPITAL_MANAGEMENT__WORKFLOWS",
    ):
        monkeypatch.setenv(dotted, "1")
    flags.reset_cache()


@pytest.fixture
def wired(flags_on, entity_engine, monkeypatch: pytest.MonkeyPatch) -> None:
    service = HospitalWorkflowService(engine=entity_engine)
    monkeypatch.setattr(f"{_ROUTES}._service", service)


def test_definition_is_503_when_flags_are_off(client, flags_off) -> None:
    response = client.get("/hospital/workflows/definition")

    assert response.status_code == 503


def test_definition_lists_four_stages(client, wired) -> None:
    response = client.get("/hospital/workflows/definition")

    assert response.status_code == 200
    body = response.json()
    assert body["stage_count"] == 4
    assert [stage["id"] for stage in body["stages"]] == [
        "intake",
        "guardrails",
        "hitl",
        "audit",
    ]


def test_run_then_decide(client, wired) -> None:
    run = client.post("/hospital/workflows/runs", json={"scenario": "baseline"})
    assert run.status_code == 200
    context = run.json()
    assert context["gate"]["decision"]["action"] == "block"
    order_id = context["run"]["id"]

    decided = client.post(
        f"/hospital/workflows/runs/{order_id}/decide",
        json={"decision": "approved", "actor": "Dr Demo", "comment": "checked"},
    )
    assert decided.status_code == 200
    assert decided.json()["hitl"]["status"] == "approved"
    assert decided.json()["audit"]["outcome"] == "approved_release"


def test_bad_scenario_is_400(client, wired) -> None:
    response = client.post("/hospital/workflows/runs", json={"scenario": "nope"})

    assert response.status_code == 400
