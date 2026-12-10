"""Route test for the Agent Factory team-template registry (NAOE §12.3)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import create_engine

import common_lib.modules.agent_factory.db as agent_factory_db
import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.teams.service import TeamService
from common_lib.modules.common.feature_flags import FeatureFlagStore

from app.modules.agent_factory.teams.routes import get_team_service, router


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in ("agent_factory", "agent_factory.agents", "agent_factory.teams"):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    service = TeamService(engine=engine)

    app = FastAPI()
    app.include_router(router, prefix="/agent-factory/teams")
    app.dependency_overrides[get_team_service] = lambda: service
    with TestClient(app) as c:
        yield c


def test_team_template_registry_routes(client):
    # seed (idempotent)
    seeded = client.post("/agent-factory/teams/templates/seed")
    assert seeded.status_code == 200
    assert seeded.json()["created"] == 12
    assert client.post("/agent-factory/teams/templates/seed").json()["created"] == 0

    # list + category filter
    listed = client.get("/agent-factory/teams/templates")
    assert listed.status_code == 200
    assert listed.json()["count"] == 12
    research = client.get("/agent-factory/teams/templates?category=research")
    assert research.status_code == 200
    assert research.json()["count"] == 2

    # get
    template = next(
        t for t in listed.json()["items"] if t["name"] == "Debate and Consensus"
    )
    got = client.get(f"/agent-factory/teams/templates/{template['id']}")
    assert got.status_code == 200
    assert got.json()["version"] == 1

    # save: create
    created = client.post(
        "/agent-factory/teams/templates",
        json={
            "name": "Incident Response",
            "category": "security",
            "description": "Triage and contain an incident.",
            "members": [{"role": "commander"}, {"role": "investigator"}],
            "metadata": {"source": "route-test"},
        },
    )
    assert created.status_code == 200
    body = created.json()
    template_id = body["id"]
    assert body["version"] == 1
    assert body["is_builtin"] is False

    # save: update bumps version
    updated = client.put(
        f"/agent-factory/teams/templates/{template_id}",
        json={"members": [{"role": "commander"}, {"role": "scribe"}]},
    )
    assert updated.status_code == 200
    assert updated.json()["version"] == 2
    assert updated.json()["members"][1]["role"] == "scribe"

    # instantiate
    inst = client.post(
        f"/agent-factory/teams/templates/{template_id}/instantiate",
        json={"team_name": "IR-1"},
    )
    assert inst.status_code == 200
    team = inst.json()
    assert team["name"] == "IR-1"
    assert team["members"] == updated.json()["members"]
    assert team["metadata_json"]["template_id"] == template_id
    assert team["metadata_json"]["template_version"] == 2

    # existing team routes still work through the same dependency
    team_id = team["id"]
    got_team = client.get(f"/agent-factory/teams/{team_id}")
    assert got_team.status_code == 200
    assert got_team.json()["name"] == "IR-1"
    teams = client.get("/agent-factory/teams")
    assert teams.status_code == 200
    assert teams.json()["count"] == 1


def test_team_patch_updates_fields_and_enforces_tenant(client):
    created = client.post(
        "/agent-factory/teams",
        json={"name": "Alpha", "description": "Before", "tenant_id": "tenant-a"},
    )
    assert created.status_code == 200, created.text
    team_id = created.json()["id"]

    patched = client.patch(
        f"/agent-factory/teams/{team_id}",
        json={
            "name": "Alpha Prime",
            "description": "After",
            "members": [{"role": "lead"}, {"role": "reviewer"}],
            "metadata": {"source": "patch-test"},
            "tenant_id": "tenant-a",
        },
    )
    assert patched.status_code == 200, patched.text
    body = patched.json()
    assert body["name"] == "Alpha Prime"
    assert body["description"] == "After"
    assert [member["role"] for member in body["members"]] == ["lead", "reviewer"]
    assert body["metadata_json"] == {"source": "patch-test"}
    assert body["tenant_id"] == "tenant-a"

    foreign = client.patch(
        f"/agent-factory/teams/{team_id}",
        json={"name": "Hijacked", "tenant_id": "other"},
    )
    assert foreign.status_code == 404, foreign.text
    foreign_query = client.patch(
        f"/agent-factory/teams/{team_id}",
        params={"tenant_id": "other"},
        json={"name": "Hijacked"},
    )
    assert foreign_query.status_code == 404, foreign_query.text

    unchanged = client.get(
        f"/agent-factory/teams/{team_id}", params={"tenant_id": "tenant-a"}
    )
    assert unchanged.status_code == 200
    assert unchanged.json()["name"] == "Alpha Prime"
    assert (
        client.patch(
            "/agent-factory/teams/00000000-0000-0000-0000-000000000000",
            json={"name": "Missing", "tenant_id": "tenant-a"},
        ).status_code
        == 404
    )


def test_startup_seed_helper_is_idempotent(monkeypatch):
    """The lifespan helper seeds the built-ins without requiring a request."""
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in ("agent_factory", "agent_factory.agents", "agent_factory.teams"):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    monkeypatch.setattr(agent_factory_db, "get_agent_factory_engine", lambda: engine)
    from app.core.agent_factory_bootstrap import (
        seed_agent_factory_team_templates,
    )

    assert seed_agent_factory_team_templates() == 12
    assert seed_agent_factory_team_templates() == 0
