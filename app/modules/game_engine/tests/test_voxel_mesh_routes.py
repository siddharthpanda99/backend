"""Voxel mesh route tests (TF-19h): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_VOXEL_MESH_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the generation-graph sibling pattern).

The SDF fixture mirrors the TF-19d authored sphere in
``test_voxel_mesh_service.py`` (common_lib, read-only): same off-node
centre, radius and cell size at the same 11^3 grid, built here as a
pure-Python nested list (shape ``(ny, nx, nz)``) so the route test
needs no numpy of its own.
"""

from __future__ import annotations

import base64
import math
import struct

BASE = "/api/v1/game-engine/terraforge"

# TF-19d sphere convention: centre off-node so no grid node sits
# exactly on the surface.
_SPHERE_CENTRE = (2.53, 2.47, 2.56)
_SPHERE_R = 1.0
_N = 11
_CELL = 0.5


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
PAYLOAD = {"sdf": SPHERE_SDF, "dims": [_N, _N, _N], "cell_size_m": _CELL}


def test_extract_mesh_200_on_authored_sphere(client):
    resp = client.post(f"{BASE}/voxel/extract-mesh", json=PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    stats = body["stats"]
    assert stats["watertight_edges"] is True
    assert stats["watertight"] is True
    assert stats["boundary_edge_count"] == 0
    assert stats["triangle_count"] > 0
    assert stats["vertex_count"] == len(body["vertices"])
    assert stats["triangle_count"] == len(body["triangles"])
    assert all(len(vertex) == 3 for vertex in body["vertices"])
    assert all(len(triangle) == 3 for triangle in body["triangles"])


def test_mesh_obj_counts_with_and_without_normals(client):
    extracted = client.post(f"{BASE}/voxel/extract-mesh", json=PAYLOAD).json()
    stats = extracted["stats"]

    resp = client.post(f"{BASE}/voxel/mesh-obj", json=PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["obj"].startswith("# terraforge voxel mesh\n")
    assert body["counts"] == {
        "v": stats["vertex_count"],
        "vn": 0,
        "f": stats["triangle_count"],
    }

    resp = client.post(
        f"{BASE}/voxel/mesh-obj", json={**PAYLOAD, "include_normals": True}
    )
    assert resp.status_code == 200
    with_normals = resp.json()
    assert with_normals["counts"] == {
        "v": stats["vertex_count"],
        "vn": stats["vertex_count"],
        "f": stats["triangle_count"],
    }
    assert "\nvn " in with_normals["obj"]


def test_mesh_stl_base64_decodes_to_binary_stl_layout(client):
    extracted = client.post(f"{BASE}/voxel/extract-mesh", json=PAYLOAD).json()
    n_triangles = extracted["stats"]["triangle_count"]

    resp = client.post(f"{BASE}/voxel/mesh-stl", json=PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["triangles"] == n_triangles
    assert body["triangle_count"] == n_triangles

    raw = base64.b64decode(body["stl_base64"])
    assert body["size_bytes"] == len(raw)
    assert len(raw) == 84 + 50 * n_triangles
    assert raw[:80].rstrip(b"\x00") == b"terraforge voxel mesh"
    assert struct.unpack("<I", raw[80:84])[0] == n_triangles


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_VOXEL_MESH_ENABLED", "0")
    resp = client.post(f"{BASE}/voxel/extract-mesh", json=PAYLOAD)
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_VOXEL_MESH_ENABLED"


def test_bad_dims_400_typed(client):
    resp = client.post(
        f"{BASE}/voxel/extract-mesh",
        json={"sdf": SPHERE_SDF, "dims": [_N + 1, _N, _N], "cell_size_m": _CELL},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert isinstance(detail["details"], dict)
    assert detail["details"]["field"] == "dims"
