"""GENQ-11D per-island landscaping route tests: minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_VOXEL_MESH_ENABLED``, the flag the GENQ-11D landscape
facade reuses per the TF-VOX-03 voxel-deform precedent); the flag-off
test sets that env var to ``0``.

Stateless contract pinned here: one posted metres heightfield in ->
landscaped ``heights_m`` + ``masks`` + ``stats`` out; ocean and speck
cells byte-identical; deterministic across calls; typed 400s naming
``heights_m`` / ``cell_size_m`` / ``precip_m`` / ``params``.
"""

from __future__ import annotations

import math

BASE = "/api/v1/game-engine/terraforge"


def _island_grid():
    """Cone island + 3x3 speck on -5 ocean (25x45)."""
    grid = [[-5.0] * 45 for _ in range(25)]
    for y in range(3, 20):
        for x in range(4, 28):
            d = math.hypot(y - 11, x - 16)
            grid[y][x] = max(2.0, 120.0 - 9.0 * d) + (
                30.0 if (y, x) == (11, 16) else 0.0
            )
    for y in range(5, 8):
        for x in range(34, 37):
            grid[y][x] = 80.0
    grid[6][35] = 120.0
    return grid


def _post(client, **overrides):
    payload = {"heights_m": _island_grid(), "cell_size_m": 10.0}
    payload.update(overrides)
    return client.post(f"{BASE}/landscape-island", json=payload)


def test_landscape_roundtrip(client):
    grid = _island_grid()
    resp = _post(client)
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["cell_size_m"] == 10.0
    assert body["sea_level_m"] == 0.0
    heights = body["heights_m"]
    assert len(heights) == 25 and len(heights[0]) == 45
    # Ocean byte-identical; speck (3x3) unchanged; cone was landscaped.
    for y in range(25):
        for x in range(45):
            if grid[y][x] <= 0.0:
                assert heights[y][x] == grid[y][x]
    assert [row[34:37] for row in heights[5:8]] == [row[34:37] for row in grid[5:8]]
    assert heights[11][16] != grid[11][16]
    masks = body["masks"]
    assert set(masks) == {"flow_m", "wear_m", "deposition_m"}
    assert len(masks["flow_m"]) == 25 and len(masks["wear_m"][0]) == 45
    assert max(max(row) for row in masks["flow_m"]) <= 1.0
    assert all(
        v == 0.0
        for row, grow in zip(masks["wear_m"], grid)
        for v, g in zip(row, grow)
        if g <= 0.0
    )
    stats = body["stats"]
    assert set(stats) == {
        "land_cells",
        "steep_share_before",
        "steep_share_after",
        "changed_cells",
    }
    assert stats["land_cells"] == sum(1 for row in grid for v in row if v > 0.0)
    assert stats["steep_share_after"] < stats["steep_share_before"]
    assert stats["changed_cells"] > 0


def test_landscape_deterministic(client):
    first = _post(client)
    second = _post(client)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()


def test_landscape_params_preset(client):
    resp = _post(client, params={"preset": "strong"})
    assert resp.status_code == 200, resp.text
    strong_wear = sum(sum(row) for row in resp.json()["masks"]["wear_m"])
    resp = _post(client, params={"preset": "gentle"})
    assert resp.status_code == 200, resp.text
    gentle_wear = sum(sum(row) for row in resp.json()["masks"]["wear_m"])
    assert strong_wear > gentle_wear


def test_bad_heights_400_typed_field(client):
    resp = client.post(
        f"{BASE}/landscape-island",
        json={"heights_m": [[1.0, 2.0], [3.0]], "cell_size_m": 10.0},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "heights_m"


def test_bad_cell_size_400_typed_field(client):
    resp = _post(client, cell_size_m=0.0)
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "cell_size_m"


def test_bad_precip_shape_400_typed_field(client):
    resp = _post(client, precip_m=[[1.0, 2.0]])
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "precip_m"


def test_unknown_params_400_typed_field(client):
    resp = _post(client, params={"bogus": 1})
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "params"


def test_bad_preset_in_params_400_typed_field(client):
    resp = _post(client, params={"preset": "extreme"})
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "params"


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_VOXEL_MESH_ENABLED", "0")
    resp = _post(client)
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_VOXEL_MESH_ENABLED"
