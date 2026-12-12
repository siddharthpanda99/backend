"""Wave I: Backend entity-registry live GraphQL execution routes.

Covers POST /{entity_type_id}/graphql (per-entity) and the aggregate
POST /graphql platform default, engine selection via ?engine=, unknown
engine 422, and the APP_BUILDER_RUNTIME_GRAPHQL_ENABLED flag gate (403).
All engines execute through the same EntityRuntimeService store as REST.
"""

from __future__ import annotations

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
    monkeypatch.setenv("APP_BUILDER_RUNTIME_GRAPHQL_ENABLED", "true")
    monkeypatch.delenv("APP_BUILDER_GRAPHQL_ENGINE", raising=False)


@pytest.fixture()
def engine():
    tmp = tempfile.mkdtemp()
    eng = create_engine(
        f"sqlite:///{tmp}/backend_graphql.db",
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
    "id": "backend_gql_app",
    "name": "Backend GQL App",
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


def _provisioned_client(engine) -> TestClient:
    client = _client(engine)
    created = client.post("/api/v1/entity-registry/", json={"definition": _DEFINITION})
    assert created.status_code == 201, created.text
    provisioned = client.post(
        "/api/v1/entity-registry/backend_gql_app/provision",
        json={"entity_type_id": "backend_gql_app", "environment": "dev"},
    )
    assert provisioned.status_code == 200, provisioned.text
    assert provisioned.json()["success"] is True
    return client


def test_per_entity_graphql_execute_default_engine(engine, backend_flags):
    client = _provisioned_client(engine)

    created = client.post(
        "/api/v1/entity-registry/backend_gql_app/graphql",
        json={
            "query": 'mutation { createItem(input: {name: "via backend gql"}) { id name } }'
        },
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["errors"] == []
    record = body["data"]["createItem"]
    assert record["name"] == "via backend gql"

    listed = client.post(
        "/api/v1/entity-registry/backend_gql_app/graphql",
        json={"query": "{ items { id name } }"},
    )
    assert listed.status_code == 200, listed.text
    assert listed.json()["data"]["items"] == [record]

    # Same store: SDL/descriptor surface still flag-gated and present.
    sdl = client.get("/api/v1/entity-registry/backend_gql_app/graphql/sdl")
    assert sdl.status_code == 200 and "type Item" in sdl.text


@pytest.mark.parametrize("engine_name", ["ariadne", "graphene"])
def test_per_entity_graphql_engine_query_param(engine_name, engine, backend_flags):
    client = _provisioned_client(engine)
    if engine_name == "graphene":
        query = (
            'mutation { createItem(input: {name: "via param"}) { item { id name } } }'
        )
    else:
        query = 'mutation { createItem(input: {name: "via param"}) { id name } }'
    created = client.post(
        f"/api/v1/entity-registry/backend_gql_app/graphql?engine={engine_name}",
        json={"query": query},
    )
    assert created.status_code == 200, created.text
    body = created.json()
    assert body["errors"] == [], body
    payload = body["data"]["createItem"]
    if engine_name == "graphene":
        payload = payload["item"]
    assert payload["name"] == "via param"


def test_aggregate_graphql_execute(engine, backend_flags):
    client = _provisioned_client(engine)
    created = client.post(
        "/api/v1/entity-registry/graphql",
        json={"query": 'mutation { createItem(input: {name: "agg"}) { id name } }'},
    )
    assert created.status_code == 200, created.text
    assert created.json()["data"]["createItem"]["name"] == "agg"

    listed = client.post(
        "/api/v1/entity-registry/graphql",
        json={"query": "{ items { name } }"},
    )
    assert listed.json()["data"]["items"] == [{"name": "agg"}]


def test_unknown_engine_is_422(engine, backend_flags):
    client = _provisioned_client(engine)
    response = client.post(
        "/api/v1/entity-registry/backend_gql_app/graphql?engine=bogus",
        json={"query": "{ items { id } }"},
    )
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert "bogus" in detail
    assert "strawberry" in detail and "ariadne" in detail and "graphene" in detail


def test_graphql_flag_off_is_403(engine, backend_flags, monkeypatch):
    monkeypatch.setenv("APP_BUILDER_RUNTIME_GRAPHQL_ENABLED", "false")
    client = _provisioned_client(engine)
    response = client.post(
        "/api/v1/entity-registry/backend_gql_app/graphql",
        json={"query": "{ items { id } }"},
    )
    assert response.status_code == 403, response.text
    aggregate = client.post(
        "/api/v1/entity-registry/graphql", json={"query": "{ items { id } }"}
    )
    assert aggregate.status_code == 403, aggregate.text
