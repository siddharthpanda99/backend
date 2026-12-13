"""SSOT-INT1 route tests: thin /ssot/* handlers over TerraForgeService.

Real service paths, minimal app (sibling conftest). Fresh 300-point
world per request; route cap points<=800 typed 400; flag-off 503.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"
WORLD = {"seed": 42, "points": 300}


def test_ssot_macro_200(client):
    resp = client.post(f"{BASE}/ssot/macro", json=WORLD)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["total_cell_count"] == 300
    assert body["land_cell_count"] > 0
    assert body["world_form"]


def test_ssot_seasonal_200_full_arrays_under_5mb(client):
    resp = client.post(f"{BASE}/ssot/seasonal", json={**WORLD, "season": "summer"})
    assert resp.status_code == 200, resp.text
    assert len(resp.content) < 5_000_000
    body = resp.json()
    assert body["season"] == "summer"
    assert body["summary"]["cell_count"] == 300
    assert len(body["temperature"]) == 300
    assert len(body["precipitation"]) == 300
    assert len(body["biome_ids"]) == 300


def test_ssot_railways_200(client):
    resp = client.post(f"{BASE}/ssot/railways", json=WORLD)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["count"] == len(body["railways"])


def test_ssot_floorplan_200_rectangle(client):
    resp = client.post(
        f"{BASE}/ssot/floorplan",
        json={
            "footprint": [[0, 0], [20, 0], [20, 15], [0, 15]],
            "floors": 2,
            "seed": 42,
            "style": "residential",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["interior"]["rooms"]
    assert body["interior"]["floors"] == 2


def test_ssot_package_manifest_200(client):
    resp = client.post(
        f"{BASE}/ssot/package-manifest", json={**WORLD, "heightmap_res": 64}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["world_id"].startswith("world-")
    kinds = {a["kind"] for a in body["artifacts"]}
    assert kinds == {"world_json", "heightmap_png"}
    assert body["package_dir"]


def test_ssot_cave_and_dungeon_200_small(client):
    cave = client.post(f"{BASE}/ssot/cave", json={"seed": 42, "chamber_count": 6})
    assert cave.status_code == 200, cave.text
    assert len(cave.json()["cave"]["chambers"]) == 6

    dungeon = client.post(f"{BASE}/ssot/dungeon", json={"seed": 42, "room_count": 6})
    assert dungeon.status_code == 200, dungeon.text
    assert len(dungeon.json()["dungeon"]["rooms"]) >= 6  # +1 secret room possible


def test_ssot_preflight_200_injected_resources(client):
    resp = client.post(
        f"{BASE}/ssot/preflight",
        json={"points": 300, "resources": {"ram_gb_free": 16.0, "disk_gb_free": 100.0}},
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["tier"] in {"preview", "standard", "high", "tiled"}


def test_ssot_traversal_200_arrays(client):
    resp = client.post(f"{BASE}/ssot/traversal", json=WORLD)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert len(body["cell_ids"]) == 300
    assert len(body["classes"]["foot"]) == 300


def test_ssot_points_cap_400_typed(client):
    resp = client.post(f"{BASE}/ssot/macro", json={"seed": 1, "points": 801})
    assert resp.status_code == 400, resp.text
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "points"
    assert detail["details"]["requested"] == 801
    assert detail["details"]["maximum"] == 800


def test_ssot_bad_season_400(client):
    resp = client.post(f"{BASE}/ssot/seasonal", json={**WORLD, "season": "nope"})
    assert resp.status_code == 400, resp.text
    assert resp.json()["detail"]["details"]["field"] == "season"


def test_ssot_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    resp = client.post(f"{BASE}/ssot/macro", json=WORLD)
    assert resp.status_code == 503, resp.text
    assert "disabled" in resp.json()["detail"]["error"].lower()
