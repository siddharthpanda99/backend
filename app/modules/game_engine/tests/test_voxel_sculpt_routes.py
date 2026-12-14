"""Voxel sculpt route tests (TF-19n): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_VOXEL_MESH_ENABLED``, the flag the TF-19m sculpt
facade reuses); the flag-off test sets that env var to ``0`` (the
voxel-mesh sibling pattern).

The SDF fixtures mirror the TF-19m facade tests in
``test_voxel_sculpt_service.py`` (common_lib, read-only): the flat
heightfield ``value = z - 3`` on shape ``(ny=5, nx=7, nz=7)`` whose
world centre ``(3, 2, 3)`` is node ``[2][3][3] == 0.0``, and the
5^3 spiked field (centre node ``+2.0``) for smooth — built here as
pure-Python nested lists (shape ``(ny, nx, nz)``) so the route test
needs no numpy of its own.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"

# Flat heightfield SDF: shape (ny=5, nx=7, nz=7), cell 1.0, surface at
# z=3, so centre node [2][3][3] == 0.0 (TF-19m fixture).
_NY, _NX, _NZ = 5, 7, 7
_CENTER = [3.0, 2.0, 3.0]


def _flat_sdf_list() -> list:
    return [
        [[float(iz) - 3.0 for iz in range(_NZ)] for _ix in range(_NX)]
        for _iy in range(_NY)
    ]


def _spiked_sdf_list() -> list:
    sdf = [
        [[float(iz) - 2.0 for iz in range(5)] for _ix in range(5)] for _iy in range(5)
    ]
    sdf[2][2][2] += 2.0  # spike: 0.0 -> 2.0 amid a locally flat-ish field
    return sdf


FLAT_SDF = _flat_sdf_list()
SPIKED_SDF = _spiked_sdf_list()
BASE_PAYLOAD = {
    "sdf": FLAT_SDF,
    "dims": [_NX, _NY, _NZ],
    "cell_size_m": 1.0,
    "center": _CENTER,
    "radius_m": 2.0,
}


def _box_range(sdf: list) -> float:
    values = [
        sdf[iy][ix][iz]
        for iy in range(1, 4)
        for ix in range(1, 4)
        for iz in range(1, 4)
    ]
    return max(values) - min(values)


def test_sculpt_raise_200_centre_exact(client):
    resp = client.post(
        f"{BASE}/voxel/sculpt-raise", json={**BASE_PAYLOAD, "strength_m": 0.75}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["dims"] == [_NX, _NY, _NZ]
    assert body["cell_size_m"] == 1.0
    assert body["z_min_m"] == 0.0
    # Centre node was 0.0; falloff 1 -> decreases by exactly strength.
    assert abs(body["sdf"][2][3][3] - (-0.75)) < 1e-12
    # Far corner untouched exactly.
    assert body["sdf"][0][0][0] == FLAT_SDF[0][0][0]


def test_sculpt_lower_and_flatten_200_centre_exact(client):
    resp = client.post(
        f"{BASE}/voxel/sculpt-lower", json={**BASE_PAYLOAD, "strength_m": 0.5}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # Lower adds exactly strength at the centre (carves inward).
    assert abs(body["sdf"][2][3][3] - 0.5) < 1e-12

    resp = client.post(
        f"{BASE}/voxel/sculpt-flatten", json={**BASE_PAYLOAD, "target_sdf": 0.4}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # Flatten centre becomes exactly target_sdf.
    assert abs(body["sdf"][2][3][3] - 0.4) < 1e-12


def test_sculpt_smooth_variance_down(client):
    before_range = _box_range(SPIKED_SDF)
    resp = client.post(
        f"{BASE}/voxel/sculpt-smooth",
        json={
            "sdf": SPIKED_SDF,
            "dims": [5, 5, 5],
            "cell_size_m": 1.0,
            "center": [2.0, 2.0, 2.0],
            "radius_m": 2.0,
            "iterations": 2,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert _box_range(body["sdf"]) < before_range
    # Spike node moved toward its neighbourhood mean (down from 2.0).
    assert body["sdf"][2][2][2] < SPIKED_SDF[2][2][2]


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_VOXEL_MESH_ENABLED", "0")
    resp = client.post(
        f"{BASE}/voxel/sculpt-raise", json={**BASE_PAYLOAD, "strength_m": 0.75}
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_VOXEL_MESH_ENABLED"


def test_bad_radius_400_typed_field(client):
    resp = client.post(
        f"{BASE}/voxel/sculpt-raise",
        json={**BASE_PAYLOAD, "radius_m": 0.0, "strength_m": 0.75},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert isinstance(detail["details"], dict)
    assert detail["details"]["field"] == "radius_m"
