"""Backend smokes for the app_builder runtime waves.

Covers: entity-registry routes mounted + create/provision via HTTP, forms
submit route present, ext_apps router imports, LCA single-prefix, MCP
static + dynamic tool registration (handlers called directly).
"""

from __future__ import annotations

import asyncio
import tempfile

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlmodel import Session, SQLModel

from common_lib.modules.app_builder.entity_registry.models import (
    EntityInstanceRecord,
    EntityTypeDefinitionRecord,
    EntityTypeVersionRecord,
    PipelineExecutionRecord,
)
from common_lib.modules.app_builder.forms.models import FormDefinitionRecord


@pytest.fixture()
def backend_flags(monkeypatch):
    monkeypatch.setenv("APP_BUILDER_RUNTIME_AUTO_CRUD_ENABLED", "true")
    monkeypatch.setenv("APP_BUILDER_RUNTIME_FORM_SUBMIT_ENABLED", "true")
    monkeypatch.setenv("APP_BUILDER_RUNTIME_MCP_DYNAMIC_ENABLED", "true")
    monkeypatch.setenv("APP_BUILDER_RUNTIME_GRAPHQL_ENABLED", "true")


@pytest.fixture()
def engine():
    tmp = tempfile.mkdtemp()
    eng = create_engine(
        f"sqlite:///{tmp}/backend_runtime.db",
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


def _client(engine) -> TestClient:
    from app.modules.app_builder.entity_registry.routes import (
        get_db_session,
        router as entity_registry_router,
    )

    app = FastAPI()
    app.include_router(entity_registry_router, prefix="/api/v1/entity-registry")

    def _override():
        with Session(engine) as session:
            yield session

    app.dependency_overrides[get_db_session] = _override
    return TestClient(app)


_DEFINITION = {
    "id": "backend_runtime_app",
    "name": "Backend Runtime App",
    "category": "general",
    "version": "1.0.0",
    "schema": {
        "tables": [
            {
                "name": "item",
                "columns": [
                    {"name": "id", "type": "uuid", "primary_key": True},
                    {"name": "name", "type": "string", "required": True},
                ],
            }
        ],
        "relationships": [],
    },
    "api_config": {"auto_crud": True},
    "ui_config": {},
}


def test_entity_registry_routes_mounted_create_and_provision(engine, backend_flags):
    client = _client(engine)
    created = client.post("/api/v1/entity-registry/", json={"definition": _DEFINITION})
    assert created.status_code == 201, created.text
    assert created.json()["id"] == "backend_runtime_app"

    provisioned = client.post(
        "/api/v1/entity-registry/backend_runtime_app/provision",
        json={"entity_type_id": "backend_runtime_app", "environment": "dev"},
    )
    assert provisioned.status_code == 200, provisioned.text
    body = provisioned.json()
    assert body["success"] is True, body
    assert body["tables_created"] == 1

    listed = client.get("/api/v1/entity-registry/")
    assert listed.status_code == 200
    assert any(item["id"] == "backend_runtime_app" for item in listed.json()["items"])


def test_forms_submit_route_exists():
    from app.modules.app_builder.forms.routes.forms import router as forms_router

    paths = {
        (route.path, tuple(sorted(route.methods or [])))
        for route in forms_router.routes
    }
    assert any(
        path.endswith("/submit") and "POST" in methods for path, methods in paths
    )


def test_ext_apps_router_imports():
    from app.modules.ext_apps import router

    assert len(router.routes) >= 1


def test_lca_router_single_prefix():
    from app.modules.life_cycle_assessment.routes import router

    # ROUTER_DEFINITIONS mounts /life-cycle-assessment; the router itself
    # must not repeat it (double-prefix bug fixed to match etrm pattern).
    assert router.prefix in ("", None)


class _FakeMCP:
    def __init__(self):
        self.tools: dict[str, object] = {}

    def tool(self, name=None):
        def decorator(fn):
            self.tools[name or fn.__name__] = fn
            return fn

        return decorator


def test_mcp_static_and_dynamic_registration(engine, backend_flags):
    from common_lib.modules.app_builder.entity_registry.service import (
        EntityRegistryService,
    )
    from common_lib.modules.app_builder.entity_registry.provisioner import (
        EntityProvisioner,
    )

    with Session(engine) as db:
        EntityRegistryService().create_entity_type(db, dict(_DEFINITION))
    with Session(engine) as db:
        result = EntityProvisioner().provision_sync(
            "backend_runtime_app", db=db, engine=engine
        )
    assert result["success"] is True

    from app.mcp.tools.app_builder import (
        refresh_dynamic_app_tools,
        register_app_builder_tools,
    )

    fake = _FakeMCP()
    registry: dict[str, object] = {}
    register_app_builder_tools(
        fake, session_factory=lambda: Session(engine), registry=registry
    )
    for expected in (
        "appbuilder_list_apps",
        "appbuilder_get_app_schema",
        "appbuilder_provision_app",
        "appbuilder_orchestrate_app_task",
    ):
        assert expected in registry, sorted(registry)

    dynamic = refresh_dynamic_app_tools(
        fake,
        session_factory=lambda: Session(engine),
        registry=registry,
        db=Session(engine),
    )
    for verb in ("list", "get", "create", "update", "delete"):
        assert f"appbuilder_backend_runtime_app_item_{verb}" in dynamic

    async def _call():
        created = await registry["appbuilder_backend_runtime_app_item_create"](
            data={"name": "mcp item"}
        )
        assert created["record"]["name"] == "mcp item"
        listed = await registry["appbuilder_backend_runtime_app_item_list"]()
        assert listed["total"] == 1

    asyncio.run(_call())
