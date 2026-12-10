"""Route coverage for mission approval (NAOE §20)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.missions.service import MissionService
from common_lib.modules.common.feature_flags import FeatureFlagStore

import app.modules.agent_factory.missions.routes as mission_routes


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in ("agent_factory", "agent_factory.missions"):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    service = MissionService(engine=engine)
    monkeypatch.setattr(mission_routes, "_service", service)

    app = FastAPI()
    app.include_router(mission_routes.router, prefix="/agent-factory/missions")
    with TestClient(app) as c:
        yield c


def test_mission_approve_activates_draft_and_enforces_tenant(client):
    created = client.post(
        "/agent-factory/missions",
        json={
            "name": "Approve me",
            "objective": "Ship the approved mission",
            "tenant_id": "tenant-a",
        },
    )
    assert created.status_code == 200, created.text
    mission = created.json()
    assert mission["status"] == "DRAFT"
    mission_id = mission["id"]

    approved = client.post(
        f"/agent-factory/missions/{mission_id}/approve",
        params={"tenant_id": "tenant-a"},
    )
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "ACTIVE"
    assert approved.json()["updated_at"] >= approved.json()["created_at"]

    foreign = client.post(
        f"/agent-factory/missions/{mission_id}/approve",
        params={"tenant_id": "other"},
    )
    assert foreign.status_code == 404, foreign.text

    repeated = client.post(
        f"/agent-factory/missions/{mission_id}/approve",
        params={"tenant_id": "tenant-a"},
    )
    assert repeated.status_code == 409, repeated.text
