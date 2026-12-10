"""End-to-end backend loop for the Agent Factory (spec §24 scenario).

Drives the real HTTP routers on one shared SQLite engine:

    mission (DRAFT -> ACTIVE)
      -> agent profile + instance (READY)
      -> work item A, work item B depending on A
      -> dispatch A to the instance (CLAIMED)
      -> IN_PROGRESS -> COMPLETED
      -> B becomes eligible, mission progress advances
      -> event store holds the lifecycle events

This is the "close it" check for the non-UI backend: every plane (control,
execution, observability) is exercised through its route module rather than by
calling services directly.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine

import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.agents.service import (
    AgentInstanceService,
    AgentProfileService,
    AgentSessionService,
)
from common_lib.modules.agent_factory.dispatch.service import DispatchService
from common_lib.modules.agent_factory.events.service import EventStoreService
from common_lib.modules.agent_factory.missions.service import MissionService
from common_lib.modules.agent_factory.work_items.service import WorkItemService
from common_lib.modules.common.feature_flags import FeatureFlagStore

import app.modules.agent_factory.agents.routes as agent_routes
import app.modules.agent_factory.dispatch.routes as dispatch_routes
import app.modules.agent_factory.events.routes as event_routes
import app.modules.agent_factory.missions.routes as mission_routes
import app.modules.agent_factory.work_items.routes as work_item_routes

FLAGS = (
    "agent_factory",
    "agent_factory.missions",
    "agent_factory.agents",
    "agent_factory.work_items",
    "agent_factory.dispatch",
    "agent_factory.events",
)


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in FLAGS:
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [t for t in SQLModel.metadata.sorted_tables if not t.schema]
    SQLModel.metadata.create_all(engine, tables=tables, checkfirst=True)

    monkeypatch.setattr(mission_routes, "_service", MissionService(engine=engine))
    monkeypatch.setattr(
        agent_routes, "_profile_service", AgentProfileService(engine=engine)
    )
    monkeypatch.setattr(
        agent_routes, "_instance_service", AgentInstanceService(engine=engine)
    )
    monkeypatch.setattr(
        agent_routes, "_session_service", AgentSessionService(engine=engine)
    )
    monkeypatch.setattr(
        work_item_routes, "_service", WorkItemService(engine=engine)
    )
    monkeypatch.setattr(dispatch_routes, "_service", DispatchService(engine=engine))
    monkeypatch.setattr(
        event_routes,
        "_get_service",
        lambda: EventStoreService(engine=engine),
    )

    app = FastAPI()
    app.include_router(mission_routes.router, prefix="/agent-factory/missions")
    app.include_router(agent_routes.router, prefix="/agent-factory/agents")
    app.include_router(work_item_routes.router, prefix="/agent-factory/work-items")
    app.include_router(dispatch_routes.router, prefix="/agent-factory/dispatch")
    app.include_router(event_routes.router, prefix="/agent-factory/events")
    with TestClient(app) as test_client:
        yield test_client


def _post(client, path, payload=None, **kwargs):
    resp = client.post(path, json=payload or {}, **kwargs)
    assert resp.status_code in (200, 201, 202), f"{path} -> {resp.status_code} {resp.text}"
    return resp.json()


def _get(client, path, **kwargs):
    resp = client.get(path, **kwargs)
    assert resp.status_code == 200, f"{path} -> {resp.status_code} {resp.text}"
    return resp.json()


def test_mission_to_completed_work_item_with_dependents(client):
    # --- control plane: mission -------------------------------------------
    mission = _post(
        client,
        "/agent-factory/missions",
        {"name": "E2E mission", "objective": "Deliver the loop end to end"},
    )
    mission_id = mission["id"]
    assert mission["status"] == "DRAFT"

    approved = _post(
        client,
        f"/agent-factory/missions/{mission_id}/approve",
        params={"tenant_id": "default"},
    )
    assert approved["status"] == "ACTIVE"

    # --- execution plane: agent profile + instance -------------------------
    profile = _post(
        client,
        "/agent-factory/agents/profiles",
        {"name": "E2E builder", "role": "builder"},
    )
    instance = _post(
        client,
        "/agent-factory/agents/instances",
        {"profile_id": profile["id"], "runtime_provider": "nexus_native"},
    )
    instance_id = instance["id"]
    # Instances follow CREATED -> INITIALIZING -> IDLE -> READY.
    for next_status in ("INITIALIZING", "IDLE", "READY"):
        current = _post(
            client,
            f"/agent-factory/agents/instances/{instance_id}/status",
            {"new_status": next_status},
        )
        assert current["status"] == next_status

    # --- work graph: A, then B depends on A --------------------------------
    item_a = _post(
        client,
        "/agent-factory/work-items",
        {
            "title": "Build the thing",
            "mission_id": mission_id,
            "priority": 5,
            "work_type": "TASK",
        },
    )
    item_b = _post(
        client,
        "/agent-factory/work-items",
        {
            "title": "Verify the thing",
            "mission_id": mission_id,
            "priority": 3,
            "work_type": "TASK",
            "dependencies": [
                {"work_item_id": item_a["id"], "type": "DEPENDS_ON"}
            ],
        },
    )
    # New items start OPEN. A can be made claimable; B cannot, because its
    # mandatory dependency is still open.
    _post(
        client,
        f"/agent-factory/work-items/{item_a['id']}/status",
        {"status": "READY"},
    )
    blocked = client.post(
        f"/agent-factory/work-items/{item_b['id']}/status",
        json={"status": "READY"},
    )
    assert blocked.status_code == 500, blocked.text
    assert "dependenc" in blocked.text.lower(), blocked.text

    eligible = _get(
        client, f"/agent-factory/dispatch/next-eligible/{instance_id}"
    )["items"]
    assert [i["id"] for i in eligible] == [item_a["id"]], eligible
    # --- dispatch + execution ---------------------------------------------
    claimed = _post(
        client,
        "/agent-factory/dispatch",
        {
            "work_item_id": item_a["id"],
            "target": {"type": "AGENT", "agent_id": instance_id},
        },
    )
    assert claimed["status"] == "CLAIMED"
    assert str(claimed["assignee_agent_id"]) == instance_id

    started = _post(
        client,
        f"/agent-factory/work-items/{item_a['id']}/status",
        {"status": "IN_PROGRESS", "agent_id": instance_id},
    )
    assert started["status"] == "IN_PROGRESS"

    # Work items move IN_PROGRESS -> SUBMITTED -> REVIEW -> COMPLETED.
    for next_status in ("SUBMITTED", "REVIEW", "COMPLETED"):
        current = _post(
            client,
            f"/agent-factory/work-items/{item_a['id']}/status",
            {"status": next_status, "agent_id": instance_id},
        )
        assert current["status"] == next_status

    # Completing A unblocks B, and B becomes claimable.
    _post(
        client,
        f"/agent-factory/work-items/{item_b['id']}/status",
        {"status": "READY"},
    )
    eligible = _get(
        client, f"/agent-factory/dispatch/next-eligible/{instance_id}"
    )["items"]
    assert [i["id"] for i in eligible] == [item_b["id"]], eligible

    # --- observability: mission progress + events -------------------------
    progress = _get(
        client, f"/agent-factory/missions/{mission_id}/progress"
    )
    assert progress["total_work_items"] == 2
    assert progress["completed_work_items"] == 1
    assert progress["percent_complete"] == pytest.approx(50.0)

    events = _get(client, "/agent-factory/events/events", params={"limit": 200})
    event_types = {e["event_type"] for e in events["events"]}
    assert "mission.created" in event_types
    assert "mission.activated" in event_types
    assert "work.created" in event_types
    assert "work.claimed" in event_types
    assert "work.completed" in event_types

    linked = [
        e
        for e in events["events"]
        if str(e.get("work_item_id")) == item_a["id"]
    ]
    assert {"work.created", "work.claimed", "work.completed"} <= {
        e["event_type"] for e in linked
    }, linked
