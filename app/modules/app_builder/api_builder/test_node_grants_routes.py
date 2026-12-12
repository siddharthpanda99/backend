"""Wave J item 5: node permission grant endpoints (thin transport).

Real sqlite subset tables, real router, flag ON/OFF behaviour.
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel

from app.modules.app_builder.api_builder.routes import (
    get_db_session,
    router,
)
from common_lib.modules.app_builder.node_permissions.models import NodePermissionRecord


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine(
        f"sqlite:///{tmp_path / 'grants.db'}", connect_args={"check_same_thread": False}
    )
    SQLModel.metadata.create_all(
        eng, tables=[NodePermissionRecord.__table__], checkfirst=True
    )
    return eng


@pytest.fixture()
def client(engine):
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/api-builder")
    app.dependency_overrides[get_db_session] = lambda: Session(engine)
    return TestClient(app)


@pytest.fixture()
def flag_on(monkeypatch):
    monkeypatch.setenv("APP_BUILDER_NODE_PERMISSIONS_ENABLED", "true")


def test_grants_crud_round_trip(client, flag_on):
    created = client.post(
        "/api/v1/api-builder/nodes/grants",
        json={
            "node_id": "hospital_app.notes.create",
            "visibility": "private",
            "allowed_roles": ["admin"],
            "allowed_users": ["u1"],
            "owner_app": "hospital_app",
            "source_packet": "pkt-1",
            "source_version": "1.2.0",
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["node_id"] == "hospital_app.notes.create"
    assert body["visibility"] == "private"
    assert body["allowed_roles"] == ["admin"]
    assert body["allowed_users"] == ["u1"]
    assert body["owner_app"] == "hospital_app"
    assert body["source_packet"] == "pkt-1"
    assert body["source_version"] == "1.2.0"
    assert body["id"]

    got = client.get("/api/v1/api-builder/nodes/grants/hospital_app.notes.create")
    assert got.status_code == 200 and got.json()["node_id"] == body["node_id"]

    listed = client.get("/api/v1/api-builder/nodes/grants")
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    filtered = client.get(
        "/api/v1/api-builder/nodes/grants", params={"owner_app": "other"}
    )
    assert filtered.json()["total"] == 0

    deleted = client.delete(
        "/api/v1/api-builder/nodes/grants/hospital_app.notes.create"
    )
    assert deleted.status_code == 200 and deleted.json()["deleted"] is True

    gone = client.get("/api/v1/api-builder/nodes/grants/hospital_app.notes.create")
    assert gone.status_code == 404


def test_grants_upsert_updates_existing(client, flag_on):
    payload = {"node_id": "n1", "visibility": "private", "owner_app": "app_a"}
    first = client.post("/api/v1/api-builder/nodes/grants", json=payload)
    assert first.status_code == 200
    payload["visibility"] = "shared"
    second = client.post("/api/v1/api-builder/nodes/grants", json=payload)
    assert second.status_code == 200
    assert second.json()["id"] == first.json()["id"]
    assert second.json()["visibility"] == "shared"


def test_grants_flag_off_is_403(client, monkeypatch):
    monkeypatch.setenv("APP_BUILDER_NODE_PERMISSIONS_ENABLED", "false")
    resp = client.get("/api/v1/api-builder/nodes/grants")
    assert resp.status_code == 403
    resp = client.post("/api/v1/api-builder/nodes/grants", json={"node_id": "n1"})
    assert resp.status_code == 403
