"""API tests for the hospital graph query routes."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.modules.hospital_management.routes import router
from common_lib.modules.app_builder.usecases.apps.hospital_management.knowledge_graph import query

_ROUTES = "app.modules.hospital_management.routes.graph"

_NODES = [
    {"id": "HCP-1", "label": "Dr One", "entity_type": "hcp", "description": ""},
    {"id": "ORG-1", "label": "Clinic One", "entity_type": "organisation", "description": ""},
    {"id": "MKT-1", "label": "US", "entity_type": "market", "description": ""},
    {"id": "CA-1", "label": "Asset One", "entity_type": "content_asset", "description": ""},
]

_EDGES = [
    {"from_id": "HCP-1", "to_id": "ORG-1", "label": "affiliated_with"},
    {"from_id": "HCP-1", "to_id": "MKT-1", "label": "practices_in"},
    {"from_id": "ORG-1", "to_id": "CA-1", "label": "supported_by"},
]


@pytest.fixture
def client() -> TestClient:
    app = FastAPI()
    app.include_router(router, prefix="/hospital")
    return TestClient(app)


@pytest.fixture
def wired(monkeypatch: pytest.MonkeyPatch) -> None:
    service = query.HospitalGraphService(loader=lambda: (_NODES, _EDGES))
    monkeypatch.setattr(f"{_ROUTES}._service", service)


def test_neighbourhood_returns_nodes_and_edges(client, wired) -> None:
    response = client.get(
        "/hospital/graph/neighbourhood/HCP-1", params={"depth": 1, "direction": "out"}
    )

    assert response.status_code == 200
    body = response.json()
    assert body["node_id"] == "HCP-1"
    assert {node["id"] for node in body["nodes"]} == {"HCP-1", "ORG-1", "MKT-1"}
    assert len(body["edges"]) == 2


def test_neighbourhood_unknown_node_is_404(client, wired) -> None:
    response = client.get("/hospital/graph/neighbourhood/HCP-404")

    assert response.status_code == 404
    assert response.json()["error"] == "hospital_unknown_entity"


def test_neighbourhood_bad_direction_is_422(client, wired) -> None:
    response = client.get(
        "/hospital/graph/neighbourhood/HCP-1", params={"direction": "sideways"}
    )

    assert response.status_code == 422


def test_path_returns_the_shortest_chain(client, wired) -> None:
    response = client.get(
        "/hospital/graph/path", params={"source": "HCP-1", "target": "CA-1"}
    )

    assert response.status_code == 200
    assert response.json()["nodes"] == ["HCP-1", "ORG-1", "CA-1"]
    assert response.json()["length"] == 2


def test_path_unknown_endpoint_is_404(client, wired) -> None:
    response = client.get(
        "/hospital/graph/path", params={"source": "HCP-1", "target": "NOPE"}
    )

    assert response.status_code == 404


def test_subgraph_filters_by_type_and_relation(client, wired) -> None:
    by_type = client.get("/hospital/graph/subgraph", params={"entity_type": ["hcp", "organisation"]})
    by_relation = client.get("/hospital/graph/subgraph", params={"relation": "practices_in"})

    assert by_type.status_code == 200
    assert by_type.json()["node_count"] == 2
    assert by_type.json()["edge_count"] == 1
    assert by_relation.status_code == 200
    assert {node["id"] for node in by_relation.json()["nodes"]} == {"HCP-1", "MKT-1"}
