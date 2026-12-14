"""Generation-graph route tests (TF-44 routes slice): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_GENERATION_GRAPH_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the dag-bake sibling pattern).
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"

STAGES = [
    {
        "stage_id": "normalize",
        "kind": "terraforge.world.normalize",
        "params": {"v": 1},
        "seed": 42,
    },
    {
        "stage_id": "geography",
        "kind": "terraforge.geo.generate",
        "params": {"cells": 800},
        "seed": 42,
        "depends_on": ["normalize"],
    },
    {
        "stage_id": "hydrology",
        "kind": "terraforge.hydrology.solve",
        "params": {"rain": 1.0},
        "seed": 42,
        "depends_on": ["geography"],
    },
    {
        "stage_id": "terrain",
        "kind": "terraforge.terrain.generate",
        "params": {"oct": 4},
        "seed": 42,
        "depends_on": ["geography", "hydrology"],
    },
    {
        "stage_id": "biomes",
        "kind": "terraforge.biome.classify",
        "params": {},
        "seed": 42,
        "depends_on": ["terrain"],
    },
]


def test_build_graph_200_from_tiny_stages(client):
    resp = client.post(f"{BASE}/generation-graph/build", json={"stages": STAGES})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["valid"] is True
    assert body["stage_ids"] == [
        "normalize",
        "geography",
        "hydrology",
        "terrain",
        "biomes",
    ]
    assert body["dependents_map"]["geography"] == ["hydrology", "terrain"]
    assert all(row["output_hash"] for row in body["stages"])


def test_partial_plan_downstream_only(client):
    resp = client.post(
        f"{BASE}/generation-graph/partial-plan",
        json={"stages": STAGES, "changed_stage_ids": ["hydrology"]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["rerun_stage_ids"] == ["hydrology", "terrain", "biomes"]
    assert body["affected_stage_ids"] == ["hydrology", "terrain", "biomes"]
    assert body["changed_stage_ids"] == ["hydrology"]
    assert body["skipped_locked_stage_ids"] == []


def test_request_regen_deterministic(client):
    payload = {"stages": STAGES, "node_id": "hydrology", "seed": 7}
    first = client.post(f"{BASE}/generation-graph/request-regen", json=payload)
    second = client.post(f"{BASE}/generation-graph/request-regen", json=payload)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json() == second.json()  # seeded determinism
    body = first.json()
    assert body["stage_id"] == body["node_id"] == "hydrology"
    assert body["seed"] == 7 and body["stage"]["seed"] == 7
    assert body["rerun_stage_ids"] == ["hydrology", "terrain", "biomes"]


def test_set_lock_then_plan_skips_locked_stage(client):
    lock_resp = client.post(
        f"{BASE}/generation-graph/set-lock",
        json={"stages": STAGES, "stage_id": "terrain", "locked": True},
    )
    assert lock_resp.status_code == 200
    locked = lock_resp.json()
    assert locked["status"] == "ok" and locked["locked"] is True
    assert locked["lock"]["stage_id"] == "terrain"
    built = client.post(
        f"{BASE}/generation-graph/build", json={"stages": STAGES}
    ).json()
    terrain_hash = next(
        row["output_hash"] for row in built["stages"] if row["id"] == "terrain"
    )
    assert locked["lock"]["override_hash"] == terrain_hash

    plan_resp = client.post(
        f"{BASE}/generation-graph/partial-plan",
        json={
            "stages": STAGES,
            "changed_stage_ids": ["geography"],
            "locks": locked["locks"],
        },
    )
    assert plan_resp.status_code == 200
    plan = plan_resp.json()
    assert plan["skipped_locked_stage_ids"] == ["terrain"]
    assert "terrain" not in plan["rerun_stage_ids"]
    # biomes depends only on terrain's preserved output -> does not rerun.
    assert "biomes" not in plan["rerun_stage_ids"]
    assert plan["rerun_stage_ids"] == ["geography", "hydrology"]


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_GENERATION_GRAPH_ENABLED", "0")
    resp = client.post(f"{BASE}/generation-graph/build", json={"stages": STAGES})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_GENERATION_GRAPH_ENABLED"


def test_bad_input_400_typed(client):
    resp = client.post(
        f"{BASE}/generation-graph/build",
        json={"stages": [{"stage_id": "a", "kind": "k", "depends_on": ["missing"]}]},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert isinstance(detail["details"], dict)
