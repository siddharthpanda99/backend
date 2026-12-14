"""Navmesh journeys route tests (TF-80f): minimal app, real services.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_NAVMESH_JOURNEYS_ENABLED``); the flag-off test sets
the service's own env var to ``0`` (the TF-80b sibling pattern).
Mesh dicts are built through the existing ``POST /navmesh/build``
route (the TF-80e service-facade fixture source); the L-corridor and
walled-mesh fixtures mirror
``common_lib/.../terraforge/tests/test_navmesh_journeys_service.py``.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"

FLAT_5X5 = [[0.0] * 5 for _ in range(5)]
# TF-80d L-corridor: east 3 steps, then south 4 steps on a flat 5x5 mesh.
L_PATH = [[0, 0], [1, 0], [2, 0], [3, 0], [3, 1], [3, 2], [3, 3], [3, 4]]
# Full-height wall at column 2: (0,2) and (4,2) are in different regions.
WALL_OBSTACLES = [{"x0": 2, "y0": 0, "x1": 3, "y1": 5}]


def _mesh_dict(client, obstacles=None):
    payload = {"elevation": FLAT_5X5}
    if obstacles is not None:
        payload["obstacles"] = obstacles
    resp = client.post(f"{BASE}/navmesh/build", json=payload)
    assert resp.status_code == 200
    return resp.json()


def test_journey_from_path_l_corridor_legs_200(client):
    resp = client.post(
        f"{BASE}/navmesh-journeys/from-path",
        json={
            "navmesh": _mesh_dict(client),
            "path_cells": L_PATH,
            "cell_size_m": 10.0,
            "base_speed_mps": 1.0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert len(body["legs"]) == 2
    east, south = body["legs"]
    # Boundary cell (3, 0) shared: last of leg 1, first of leg 2.
    assert east["from_cell"] == [0, 0] and east["to_cell"] == [3, 0]
    assert south["from_cell"] == [3, 0] and south["to_cell"] == [3, 4]
    assert east["distance_m"] == 30.0
    assert south["distance_m"] == 40.0
    assert body["total_distance_m"] == 70.0
    assert body["totals"]["total_distance_m"] == 70.0
    assert body["totals"]["leg_count"] == 2


def test_route_journey_reachable_200(client):
    resp = client.post(
        f"{BASE}/navmesh-journeys/route",
        json={
            "navmesh": _mesh_dict(client),
            "start": [0, 0],
            "goal": [4, 0],
            "cell_size_m": 3.0,
            "base_speed_mps": 1.5,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["reason"] is None
    assert body["journey"] is not None
    assert len(body["journey"]["legs"]) == 1
    assert body["journey"]["legs"][0]["distance_m"] == 12.0


def test_route_journey_unreachable_200_journey_null_region_mismatch(client):
    # As-read service semantics: unreachable is a normal 200 result
    # (status/journey/reason verbatim), not an HTTP error.
    resp = client.post(
        f"{BASE}/navmesh-journeys/route",
        json={
            "navmesh": _mesh_dict(client, WALL_OBSTACLES),
            "start": [0, 2],
            "goal": [4, 2],
            "cell_size_m": 1.0,
            "base_speed_mps": 1.0,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "unreachable"
    assert body["reason"] == "region_mismatch"
    assert body["journey"] is None
    assert body["raw_path_length"] == 0


def _assert_flag_off(resp):
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_NAVMESH_JOURNEYS_ENABLED"


def test_navmesh_journeys_flag_off_503(client, monkeypatch):
    mesh = _mesh_dict(client)  # built before the flag is switched off
    monkeypatch.setenv("GAME_MECHANICS_NAVMESH_JOURNEYS_ENABLED", "0")
    _assert_flag_off(
        client.post(
            f"{BASE}/navmesh-journeys/from-path",
            json={"navmesh": mesh, "path_cells": L_PATH, "cell_size_m": 10.0},
        )
    )
    _assert_flag_off(
        client.post(
            f"{BASE}/navmesh-journeys/route",
            json={
                "navmesh": mesh,
                "start": [0, 0],
                "goal": [4, 0],
                "cell_size_m": 1.0,
            },
        )
    )


def test_bad_navmesh_shape_400_typed(client):
    resp = client.post(
        f"{BASE}/navmesh-journeys/from-path",
        json={
            "navmesh": {"bogus": True},
            "path_cells": [[0, 0], [1, 0]],
            "cell_size_m": 10.0,
            "base_speed_mps": 1.0,
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert isinstance(detail["details"], dict)
    assert detail["details"]["field"] == "navmesh"
