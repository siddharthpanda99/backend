"""Wave J item 1: live-mounted entity auto-CRUD on the platform app.

Real entity-registry router on a bare FastAPI app (closest equivalent to
the platform factory for this surface — the full create_app() boot is
covered by the lifespan hook wiring, exercised here via
mount_all_provisioned directly). Flag ON -> provision mounts CRUD;
flag OFF -> 404. Startup sweep is idempotent (routes exactly once).
"""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel

from app.modules.app_builder.entity_registry import routes as er_routes
from app.modules.app_builder.entity_registry.live_mount import (
    mount_all_provisioned,
)
from common_lib.modules.app_builder.entity_registry.models import (
    EntityInstanceRecord,
    EntityTypeDefinitionRecord,
    EntityTypeVersionRecord,
    PipelineExecutionRecord,
)
from common_lib.modules.app_builder.forms.models import FormDefinitionRecord


def _definition(entity_id: str) -> dict:
    return {
        "id": entity_id,
        "name": "Live Mount App",
        "category": "general",
        "version": "1.0.0",
        "schema": {
            "tables": [
                {
                    "name": "note",
                    "columns": [
                        {"name": "id", "type": "uuid", "primary_key": True},
                        {"name": "title", "type": "string", "required": True},
                        {"name": "body", "type": "text"},
                    ],
                }
            ],
            "relationships": [],
            "seed_data": {"note": [{"title": "seeded"}]},
        },
        "api_config": {"auto_crud": True, "pagination_default_limit": 10},
        "ui_config": {},
    }


@pytest.fixture()
def engine(tmp_path):
    eng = create_engine(
        f"sqlite:///{tmp_path / 'live_mount.db'}",
        connect_args={"check_same_thread": False},
    )
    tables = [
        m.__table__
        for m in (
            EntityTypeDefinitionRecord,
            EntityTypeVersionRecord,
            EntityInstanceRecord,
            PipelineExecutionRecord,
            FormDefinitionRecord,
        )
    ]
    SQLModel.metadata.create_all(eng, tables=tables, checkfirst=True)
    return eng


def _build_app(engine) -> FastAPI:
    from common_lib.modules.app_builder.entity_registry.registrar import APIRegistrar

    app = FastAPI()
    app.include_router(er_routes.router, prefix="/api/v1/entity-registry")
    app.dependency_overrides[er_routes.get_db_session] = lambda: Session(engine)
    # Pre-seed the per-app registrar with the test engine factory (in the
    # platform app this factory comes from the data-storage port and points
    # at the same DB the routes use).
    app.state.entity_crud_registrar = APIRegistrar(
        app=app, session_factory=lambda: Session(engine)
    )
    return app


def _provision_via_api(client: TestClient, entity_id: str) -> dict:
    created = client.post(
        "/api/v1/entity-registry/", json={"definition": _definition(entity_id)}
    )
    assert created.status_code == 201, created.text
    provisioned = client.post(
        f"/api/v1/entity-registry/{entity_id}/provision",
        json={
            "entity_type_id": entity_id,
            "environment": "dev",
            "dry_run": False,
            "skip_migrations": True,
            "skip_seeding": False,
            "skip_testing": True,
        },
    )
    assert provisioned.status_code == 200, provisioned.text
    return provisioned.json()


def test_provision_live_mounts_crud_when_flag_on(engine, monkeypatch):
    monkeypatch.setenv("APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED", "true")
    app = _build_app(engine)
    client = TestClient(app)
    entity_id = "live_mount_app_a"

    result = _provision_via_api(client, entity_id)
    assert result["success"] is True, result

    created = client.post(
        f"/api/v1/entities/{entity_id}/note", json={"title": "live", "body": "b"}
    )
    assert created.status_code == 200, created.text
    record_id = created.json()["record"]["id"]

    listed = client.get(f"/api/v1/entities/{entity_id}/note")
    assert listed.status_code == 200
    assert {i["title"] for i in listed.json()["items"]} == {"seeded", "live"}

    fetched = client.get(f"/api/v1/entities/{entity_id}/note/{record_id}")
    assert fetched.status_code == 200 and fetched.json()["record"]["title"] == "live"

    updated = client.put(
        f"/api/v1/entities/{entity_id}/note/{record_id}", json={"title": "live2"}
    )
    assert updated.status_code == 200 and updated.json()["record"]["title"] == "live2"

    deleted = client.delete(f"/api/v1/entities/{entity_id}/note/{record_id}")
    assert deleted.status_code == 200


def test_provision_does_not_mount_when_flag_off(engine, monkeypatch):
    monkeypatch.delenv("APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED", raising=False)
    app = _build_app(engine)
    client = TestClient(app)
    entity_id = "live_mount_app_b"

    result = _provision_via_api(client, entity_id)
    assert result["success"] is True, result

    resp = client.get(f"/api/v1/entities/{entity_id}/note")
    assert resp.status_code == 404


def test_startup_sweep_mounts_existing_and_is_idempotent(engine, monkeypatch):
    monkeypatch.setenv("APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED", "true")
    entity_id = "live_mount_app_c"

    # Provision with the mount switched off first (DB state only).
    monkeypatch.delenv("APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED", raising=False)
    app1 = _build_app(engine)
    assert _provision_via_api(TestClient(app1), entity_id)["success"] is True

    # Fresh app: startup sweep mounts the already-provisioned type.
    monkeypatch.setenv("APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED", "true")
    app2 = _build_app(engine)
    report = mount_all_provisioned(app2, session_factory=lambda: Session(engine))
    assert entity_id in report["mounted"]
    assert report["routes"] >= 5

    client2 = TestClient(app2)
    listed = client2.get(f"/api/v1/entities/{entity_id}/note")
    assert listed.status_code == 200
    assert {i["title"] for i in listed.json()["items"]} == {"seeded"}

    # Exactly once: a second sweep registers nothing new.
    def _route_count() -> int:
        return sum(
            1
            for r in app2.routes
            if getattr(r, "path", "").startswith(f"/api/v1/entities/{entity_id}/")
        )

    before = _route_count()
    report2 = mount_all_provisioned(app2, session_factory=lambda: Session(engine))
    assert report2["mounted"] == []
    assert _route_count() == before
