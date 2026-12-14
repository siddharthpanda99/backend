"""Voxel octree route tests (TF-19i): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_VOXEL_MESH_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the TF-19h sibling pattern).

The SDF fixture mirrors the TF-19g sphere in
``test_voxel_octree_facade.py`` (common_lib, read-only): 9^3 grid,
cell 1.0, centre (4, 4, 4), r=2.4, depth cap 2, epsilon 0.25 — the
TF-19f equivalence fixture (16 surface leaves, 648 triangles with the
default halo 1, 729 dense voxels), built here as a pure-Python nested
list (shape ``(ny, nx, nz)``) so the route test needs no numpy.
"""

from __future__ import annotations

import math

BASE = "/api/v1/game-engine/terraforge"

# TF-19g sphere fixture (read-only pattern): centre (4, 4, 4), r=2.4.
_SPHERE_CENTRE = (4.0, 4.0, 4.0)
_SPHERE_R = 2.4
_N = 9
_CELL = 1.0
_DEPTH = 2
_EPSILON = 0.25


def _sphere_sdf_list() -> list:
    sdf = []
    for iy in range(_N):
        rows = []
        for ix in range(_N):
            layers = []
            for iz in range(_N):
                dist = math.sqrt(
                    (ix * _CELL - _SPHERE_CENTRE[0]) ** 2
                    + (iy * _CELL - _SPHERE_CENTRE[1]) ** 2
                    + (iz * _CELL - _SPHERE_CENTRE[2]) ** 2
                )
                value = dist - _SPHERE_R
                assert value != 0.0
                layers.append(value)
            rows.append(layers)
        sdf.append(rows)
    return sdf


SPHERE_SDF = _sphere_sdf_list()
MESH_PAYLOAD = {
    "sdf": SPHERE_SDF,
    "dims": [_N, _N, _N],
    "cell_size_m": _CELL,
    "max_depth": _DEPTH,
    "epsilon_m": _EPSILON,
}
STATS_PAYLOAD = {
    "sdf": SPHERE_SDF,
    "dims": [_N, _N, _N],
    "cell_size_m": _CELL,
    "max_depth": _DEPTH,
    "epsilon_m": _EPSILON,
}


def test_octree_mesh_200_on_sphere_fixture(client):
    resp = client.post(f"{BASE}/voxel/octree-mesh", json=MESH_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    stats = body["stats"]
    # TF-19g/TF-19f pins for this fixture (depth 2, default halo 1).
    assert stats["triangle_count"] == 648
    assert stats["watertight_edges"] is True
    assert stats["vertex_count"] == len(body["vertices"])
    assert stats["triangle_count"] == len(body["triangles"])
    assert all(len(vertex) == 3 for vertex in body["vertices"])
    assert all(len(triangle) == 3 for triangle in body["triangles"])


def test_octree_stats_200_compression_counts(client):
    resp = client.post(f"{BASE}/voxel/octree-stats", json=STATS_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    stats = body["stats"]
    assert body["compression_stats"] == stats
    # TF-19g pins: 9^3 dense voxels, 16 surface leaves at depth 2.
    assert stats["dense_voxels"] == _N**3 == 729
    assert body["dense_voxels"] == 729
    assert stats["surface_leaves"] == 16
    assert body["surface_leaf_count"] == 16
    assert body["surface_leaf_bounds_count"] == 16
    assert len(body["surface_leaf_bounds"]) == 16
    assert all(len(bounds) == 6 for bounds in body["surface_leaf_bounds"])
    # Octree vs dense: far fewer leaves than dense voxels, classes partition.
    assert stats["leaves"] < stats["dense_voxels"]
    assert (
        stats["surface_leaves"] + stats["solid_leaves"] + stats["air_leaves"]
        == stats["leaves"]
    )
    assert stats["ratio_vs_dense"] == 729 / stats["leaves"]


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_VOXEL_MESH_ENABLED", "0")
    for path, payload in (
        ("/voxel/octree-mesh", MESH_PAYLOAD),
        ("/voxel/octree-stats", STATS_PAYLOAD),
    ):
        resp = client.post(f"{BASE}{path}", json=payload)
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert "disabled" in detail["error"].lower()
        assert detail["details"]["flag"] == "GAME_MECHANICS_VOXEL_MESH_ENABLED"


def test_bad_dims_400_typed_field(client):
    bad_dims = [_N + 1, _N, _N]
    for path, payload in (
        ("/voxel/octree-mesh", MESH_PAYLOAD),
        ("/voxel/octree-stats", STATS_PAYLOAD),
    ):
        resp = client.post(f"{BASE}{path}", json={**payload, "dims": bad_dims})
        assert resp.status_code == 400
        detail = resp.json()["detail"]
        assert detail["error"]
        assert isinstance(detail["details"], dict)
        assert detail["details"]["field"] == "dims"
