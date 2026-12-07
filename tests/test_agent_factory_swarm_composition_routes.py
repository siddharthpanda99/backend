"""Route coverage for reusable swarm compositions (NAOE §7.8)."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import SQLModel, create_engine

import common_lib.modules.agent_factory.db as agent_factory_db
import common_lib.modules.agent_factory.feature_flags  # noqa: F401
from common_lib.modules.agent_factory.swarm.service import SwarmService
from common_lib.modules.common.feature_flags import FeatureFlagStore

import app.modules.agent_factory.swarm.routes as swarm_routes


@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in ("agent_factory", "agent_factory.swarm"):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    tables = [t for t in SQLModel.metadata.sorted_tables if not t.schema]
    SQLModel.metadata.create_all(engine, tables=tables, checkfirst=True)
    service = SwarmService(engine=engine)
    monkeypatch.setattr(swarm_routes, "_get_service", lambda: service)

    app = FastAPI()
    app.include_router(swarm_routes.router, prefix="/agent-factory/swarm")
    with TestClient(app) as c:
        yield c


def test_saved_composition_crud_routes(client):
    payload = {
        "name": "research-flow",
        "description": "Research then consolidate",
        "steps": [
            {
                "name": "research",
                "strategy": "PARALLEL",
                "config": {"agents": {"min_agents": 2, "max_agents": 2}},
            }
        ],
        "metadata": {"source": "route-test"},
    }
    created = client.post("/agent-factory/swarm/compositions", json=payload)
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["name"] == "research-flow"
    assert body["version"] == 1
    assert body["metadata"] == {"source": "route-test"}

    listed = client.get("/agent-factory/swarm/compositions")
    assert listed.status_code == 200
    assert listed.json()["count"] == 1

    got = client.get("/agent-factory/swarm/compositions/research-flow")
    assert got.status_code == 200
    assert got.json()["id"] == body["id"]

    updated = client.post(
        "/agent-factory/swarm/compositions",
        json={**payload, "description": "Updated"},
    )
    assert updated.status_code == 200
    assert updated.json()["id"] == body["id"]
    assert updated.json()["version"] == 2
    assert updated.json()["description"] == "Updated"

    deleted = client.delete("/agent-factory/swarm/compositions/research-flow")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get("/agent-factory/swarm/compositions/research-flow").status_code == 404


def test_startup_swarm_composition_seed_helper(monkeypatch):
    monkeypatch.setattr(FeatureFlagStore, "_instance", None)
    store = FeatureFlagStore()
    for flag in ("agent_factory", "agent_factory.swarm"):
        store.set_enabled(flag, True, persist=False)

    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    monkeypatch.setattr(agent_factory_db, "get_agent_factory_engine", lambda: engine)

    from app.core.agent_factory_bootstrap import (
        seed_agent_factory_swarm_compositions,
    )

    assert seed_agent_factory_swarm_compositions() == 3
    assert seed_agent_factory_swarm_compositions() == 0


def test_builtin_seed_and_version_history_routes(client):
    seeded = client.post("/agent-factory/swarm/compositions/seed")
    assert seeded.status_code == 200
    assert seeded.json()["created"] == 3
    assert client.post("/agent-factory/swarm/compositions/seed").json()["created"] == 0

    created = client.post(
        "/agent-factory/swarm/compositions",
        json={"name": "versioned", "steps": [{"name": "one", "strategy": "PIPELINE"}]},
    )
    assert created.status_code == 200
    client.post(
        "/agent-factory/swarm/compositions",
        json={
            "name": "versioned",
            "steps": [
                {"name": "one", "strategy": "PIPELINE"},
                {"name": "two", "strategy": "COLLABORATIVE"},
            ],
        },
    )

    versions = client.get("/agent-factory/swarm/compositions/versioned/versions")
    assert versions.status_code == 200, versions.text
    assert versions.json()["count"] == 2
    assert [item["version"] for item in versions.json()["items"]] == [2, 1]
