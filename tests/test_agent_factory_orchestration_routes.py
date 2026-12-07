"""Route and lifecycle coverage for unified orchestration executions (NAOE §20)."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.agents.models import AgentInstance, AgentProfile
from common_lib.modules.agent_factory.communication.service import CommunicationService
from common_lib.modules.agent_factory.missions.models import Mission
from common_lib.modules.agent_factory.orchestration.service import OrchestrationService
from common_lib.modules.common.feature_flags import FeatureFlagStore

from app.modules.agent_factory.orchestration.routes import (
    get_orchestration_service,
    router,
)


@pytest.fixture()
def orchestration_client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in (
        "agent_factory",
        "agent_factory.orchestration",
        "agent_factory.work_items",
        "agent_factory.communication",
        "agent_factory.events",
    ):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [t for t in SQLModel.metadata.sorted_tables if not t.schema]
    SQLModel.metadata.create_all(engine, tables=tables, checkfirst=True)
    service = OrchestrationService(engine=engine)

    app = FastAPI()
    app.include_router(router, prefix="/agent-factory/orchestration")
    app.dependency_overrides[get_orchestration_service] = lambda: service
    with TestClient(app) as client:
        yield engine, service, client


def _create_agent(engine, name: str, tenant: str = "default"):
    profile = AgentProfile(name=name, role="researcher", tenant_id=tenant)
    with Session(engine, expire_on_commit=False) as session:
        session.add(profile)
        session.commit()
        session.refresh(profile)
        instance = AgentInstance(
            profile_id=profile.id,
            runtime_provider="nexus_native",
            tenant_id=tenant,
        )
        session.add(instance)
        session.commit()
        session.refresh(instance)
    return profile, instance


def test_execution_lifecycle_and_tenant_checks(orchestration_client):
    _, _, client = orchestration_client

    created = client.post(
        "/agent-factory/orchestration/executions",
        json={"objective": "Ship §20", "kind": "MISSION"},
    )
    assert created.status_code == 200, created.text
    execution = created.json()
    assert execution["status"] == "RUNNING"
    assert execution["started_at"] is not None
    execution_id = execution["id"]

    listed = client.get("/agent-factory/orchestration/executions")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    fetched = client.get(f"/agent-factory/orchestration/executions/{execution_id}")
    assert fetched.status_code == 200
    assert fetched.json()["objective"] == "Ship §20"

    patched = client.patch(
        f"/agent-factory/orchestration/executions/{execution_id}",
        json={"objective": "Ship §20 fully"},
    )
    assert patched.status_code == 200
    assert patched.json()["objective"] == "Ship §20 fully"

    paused = client.post(f"/agent-factory/orchestration/executions/{execution_id}/pause")
    assert paused.status_code == 200
    assert paused.json()["status"] == "PAUSED"
    assert (
        client.post(f"/agent-factory/orchestration/executions/{execution_id}/pause").status_code
        == 409
    )

    resumed = client.post(f"/agent-factory/orchestration/executions/{execution_id}/resume")
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "RUNNING"

    cancelled = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/cancel",
        params={"reason": "superseded"},
    )
    assert cancelled.status_code == 200
    assert cancelled.json()["status"] == "CANCELLED"
    assert cancelled.json()["error"] == "superseded"
    assert (
        client.post(f"/agent-factory/orchestration/executions/{execution_id}/resume").status_code
        == 409
    )

    # Tenant isolation: the same id is not visible from another tenant.
    hidden = client.get(
        f"/agent-factory/orchestration/executions/{execution_id}",
        params={"tenant_id": "other"},
    )
    assert hidden.status_code == 404
    assert client.get(
        "/agent-factory/orchestration/executions", params={"tenant_id": "other"}
    ).json()["count"] == 0


def test_execution_subresources_and_message_routing(orchestration_client):
    engine, _, client = orchestration_client
    _, agent = _create_agent(engine, "Worker")
    mission_id = uuid.uuid4()
    with Session(engine) as session:
        session.add(
            Mission(
                id=mission_id,
                tenant_id="default",
                name="§20 mission",
                objective="Expose subresources",
                status="ACTIVE",
            )
        )
        session.commit()
    board = CommunicationService(engine=engine).create_board(
        {"name": "Execution board", "mission_id": mission_id}, "default"
    )

    created = client.post(
        "/agent-factory/orchestration/executions",
        json={
            "objective": "Subresource execution",
            "mission_id": str(mission_id),
            "board_id": str(board.id),
        },
    )
    assert created.status_code == 200, created.text
    execution_id = created.json()["id"]

    added_agent = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/agents",
        json={"agent_instance_id": str(agent.id)},
    )
    assert added_agent.status_code == 200, added_agent.text
    agents = client.get(f"/agent-factory/orchestration/executions/{execution_id}/agents")
    assert agents.status_code == 200
    assert agents.json()["count"] == 1
    assert agents.json()["items"][0]["id"] == str(agent.id)

    task = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/tasks",
        json={
            "title": "Implement execution API",
            "assignee_agent_id": str(agent.id),
            "dependencies": [],
        },
    )
    assert task.status_code == 200, task.text
    assert task.json()["mission_id"] == str(mission_id)
    tasks = client.get(f"/agent-factory/orchestration/executions/{execution_id}/tasks")
    assert tasks.status_code == 200
    assert tasks.json()["count"] == 1

    graph = client.get(f"/agent-factory/orchestration/executions/{execution_id}/graph")
    assert graph.status_code == 200
    assert [node["id"] for node in graph.json()["nodes"]] == [task.json()["id"]]

    board_response = client.get(
        f"/agent-factory/orchestration/executions/{execution_id}/board"
    )
    assert board_response.status_code == 200
    assert board_response.json()["board"]["id"] == str(board.id)

    message = client.post(
        f"/agent-factory/orchestration/executions/{execution_id}/messages",
        json={
            "sender_agent_id": str(agent.id),
            "recipient_agent_id": str(agent.id),
            "subject": "Execution update",
            "body": {"text": "progress"},
        },
    )
    assert message.status_code == 200, message.text
    assert message.json()["mission_id"] == str(mission_id)

    events = client.get(f"/agent-factory/orchestration/executions/{execution_id}/events")
    assert events.status_code == 200
    assert events.json()["total"] == 0

    # Subresources are tenant scoped too.
    assert client.get(
        f"/agent-factory/orchestration/executions/{execution_id}/agents",
        params={"tenant_id": "other"},
    ).status_code == 404


def test_execution_stream_starts_with_reconnect_snapshot(orchestration_client):
    engine, service, client = orchestration_client
    _, agent = _create_agent(engine, "Snapshot Worker")
    execution = service.create_execution({"objective": "Stream me"})
    service.add_agent(execution.id, agent.id)

    async def first_frame():
        stream = service.stream_execution(execution.id)
        try:
            return await anext(stream)
        finally:
            await stream.aclose()

    frame = asyncio.run(first_frame())
    assert frame["event"] == "snapshot"
    snapshot = frame["data"]
    assert snapshot["execution"]["id"] == str(execution.id)
    assert snapshot["agents"][0]["id"] == str(agent.id)
    assert snapshot["tasks"] == []
    assert snapshot["graph"] == {"nodes": [], "edges": []}

    # The streaming endpoint validates the execution before opening the stream.
    missing = client.get(
        f"/agent-factory/orchestration/executions/{uuid.uuid4()}/events/stream"
    )
    assert missing.status_code == 404
