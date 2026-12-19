"""Route tests for the six TerraForge network endpoints."""

from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from common_lib.modules.game_engine.terraforge.two_d.azgaar.engine import build_fmg_world

from app.modules.game_engine.routes import terraforge_router

app = FastAPI()
app.include_router(terraforge_router.router)

client = TestClient(app)


@pytest.fixture(scope="module")
def world_payload():
    world = build_fmg_world(seed=42, points=300, template="highIsland")
    return world.model_dump()


@pytest.fixture(scope="module")
def burg_ids(world_payload):
    burgs = world_payload.get("burgs") or []
    ids = [int(b.get("id") if isinstance(b, dict) else b.id) for b in burgs]
    ids = [i for i in ids if i is not None]
    assert len(ids) >= 2
    return ids


def test_network_layers_endpoint(world_payload):
    r = client.post("/worlds/layer-mappings/network-layers", json={"world": world_payload})
    assert r.status_code == 200
    data = r.json()
    assert data["total_networks"] >= 1
    assert "entries" in data


def test_network_distribution_endpoint(world_payload):
    r = client.post("/worlds/layer-mappings/network-distribution", json={"world": world_payload, "max_placements": 20})
    assert r.status_code == 200
    data = r.json()
    assert data["total_placements"] <= 20


def test_network_interactions_endpoint(world_payload):
    r = client.post("/worlds/layer-mappings/network-interactions", json={"world": world_payload, "max_interactions": 30})
    assert r.status_code == 200
    data = r.json()
    assert data["total"] <= 30


def test_network_resolve_endpoint(world_payload):
    layers = client.post("/worlds/layer-mappings/network-layers", json={"world": world_payload}).json()
    net_id = layers["entries"][0]["entry_id"]
    r = client.post("/worlds/layer-mappings/network-resolve", json={"world": world_payload, "network_id": net_id})
    assert r.status_code == 200
    assert r.json()["network_id"] == net_id


def test_network_route_endpoint(world_payload, burg_ids):
    r = client.post(
        "/worlds/layer-mappings/network-route",
        json={"world": world_payload, "from_burg_id": burg_ids[0], "to_burg_id": burg_ids[-1], "mode": "road"},
    )
    assert r.status_code == 200
    assert r.json()["ok"] is True


def test_network_validate_endpoint(world_payload):
    r = client.post("/worlds/layer-mappings/network-validate", json={"world": world_payload})
    assert r.status_code == 200
    data = r.json()
    assert data["ok"] is True
    assert data["errors"] == 0
