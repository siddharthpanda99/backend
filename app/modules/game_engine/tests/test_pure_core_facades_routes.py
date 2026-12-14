"""Pure-core facade route tests (TF-80b): minimal app, real services.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
each ``GAME_MECHANICS_<MOD>_ENABLED`` flag); the flag-off tests set the
owning module's env var to ``0`` (the civilization/generation-graph
sibling pattern). Fixtures mirror
``common_lib/.../terraforge/tests/test_pure_core_facades.py``.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"

FLAT_3X3 = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
BOWL_3X3 = [[5.0, 5.0, 5.0], [5.0, 1.0, 5.0], [5.0, 5.0, 5.0]]
ITEMS = [
    {"id": "a", "x": 0.0, "y": 0.0, "tags": ["town"], "name": "Alpha town"},
    {"id": "b", "x": 3.0, "y": 4.0, "tags": ["port"], "name": "Beta port"},
]
PLATES = [
    {"id": "A", "seed": [0.0, 0.0], "velocity": [1.0, 0.0], "kind": "continental"},
    {"id": "B", "seed": [2.0, 0.0], "velocity": [-1.0, 0.0], "kind": "oceanic"},
]


# ----------------------------------------------------------------------
# Navmesh happy paths
# ----------------------------------------------------------------------


def test_navmesh_build_200(client):
    resp = client.post(f"{BASE}/navmesh/build", json={"elevation": FLAT_3X3})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert (body["cols"], body["rows"]) == (3, 3)
    assert body["walkable_count"] == 9 and body["region_count"] == 1
    assert body["water_level"] is None  # -inf serialises as null


def test_navmesh_find_path_200(client):
    resp = client.post(
        f"{BASE}/navmesh/find-path",
        json={"elevation": FLAT_3X3, "start": [0, 0], "goal": [2, 2]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["reachable"] is True
    assert body["cells"][0] == [0, 0] and body["cells"][-1] == [2, 2]
    assert body["cost"] == 4.0 and body["reason"] is None


# ----------------------------------------------------------------------
# Spatial happy paths
# ----------------------------------------------------------------------


def test_spatial_build_index_200(client):
    resp = client.post(f"{BASE}/spatial/build-index", json={"items": ITEMS})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["count"] == 2
    assert [row["id"] for row in body["items"]] == ["a", "b"]
    assert body["verify_no_ghost"] is True


def test_spatial_build_and_search_200(client):
    resp = client.post(
        f"{BASE}/spatial/build-and-search",
        json={
            "items": ITEMS,
            "query": {"kind": "radius", "x": 0.0, "y": 0.0, "r": 5.0},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["query_kind"] == "radius"
    # 3-4-5 triangle: b is exactly 5.0 from origin — boundary inclusive.
    assert body["result_ids"] == ["a", "b"] and body["count"] == 2


# ----------------------------------------------------------------------
# Hydrology-fill happy paths
# ----------------------------------------------------------------------


def test_hydrology_fill_depressions_200(client):
    resp = client.post(
        f"{BASE}/hydrology-fill/fill-depressions",
        json={"elev": BOWL_3X3, "cell_size_m": 10.0},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["filled"][1][1] == 5.0
    assert body["depression_count"] == 1 and body["filled_cell_count"] == 1
    assert body["depressions"][0]["volume_m3"] == 400.0  # (5 - 1) m * 100 m^2


def test_hydrology_fill_lake_volume_200(client):
    resp = client.post(
        f"{BASE}/hydrology-fill/lake-volume",
        json={"cells": [[1, 1]], "elev": BOWL_3X3, "level": 5.0, "cell_size_m": 10.0},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["volume_m3"] == 400.0
    assert body["cell_count"] == 1


# ----------------------------------------------------------------------
# Tectonics happy paths
# ----------------------------------------------------------------------


def test_tectonics_assign_plates_200(client):
    resp = client.post(
        f"{BASE}/tectonics/assign-plates",
        json={"plates": PLATES, "width": 3, "height": 1},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # x=0 -> A, x=1 equidistant tie -> sorted-first A, x=2 -> B.
    assert body["grid"] == [["A", "A", "B"]]
    assert body["plate_ids"] == ["A", "B"]


def test_tectonics_classify_boundary_200(client):
    resp = client.post(
        f"{BASE}/tectonics/classify-boundary",
        json={"plate_a": PLATES[0], "plate_b": PLATES[1], "dt_myr": 2.0},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok" and body["kind"] == "convergent"
    assert body["rate"] == -2.0 and body["axis"] == [1.0, 0.0]
    assert body["uplift"] == 6.4


# ----------------------------------------------------------------------
# Flag-off per segment: typed 503 carrying details.flag (rule 13/10)
# ----------------------------------------------------------------------


def _assert_flag_off(resp, flag_name):
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == flag_name


def test_navmesh_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_NAVMESH_ENABLED", "0")
    _assert_flag_off(
        client.post(f"{BASE}/navmesh/build", json={"elevation": FLAT_3X3}),
        "GAME_MECHANICS_NAVMESH_ENABLED",
    )
    _assert_flag_off(
        client.post(
            f"{BASE}/navmesh/find-path",
            json={"elevation": FLAT_3X3, "start": [0, 0], "goal": [2, 2]},
        ),
        "GAME_MECHANICS_NAVMESH_ENABLED",
    )


def test_spatial_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_SPATIAL_ENABLED", "0")
    _assert_flag_off(
        client.post(f"{BASE}/spatial/build-index", json={"items": ITEMS}),
        "GAME_MECHANICS_SPATIAL_ENABLED",
    )
    _assert_flag_off(
        client.post(f"{BASE}/spatial/build-and-search", json={"items": ITEMS}),
        "GAME_MECHANICS_SPATIAL_ENABLED",
    )


def test_hydrology_fill_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_HYDROLOGY_FILL_ENABLED", "0")
    _assert_flag_off(
        client.post(f"{BASE}/hydrology-fill/fill-depressions", json={"elev": BOWL_3X3}),
        "GAME_MECHANICS_HYDROLOGY_FILL_ENABLED",
    )
    _assert_flag_off(
        client.post(
            f"{BASE}/hydrology-fill/lake-volume",
            json={"cells": [[1, 1]], "elev": BOWL_3X3, "level": 5.0},
        ),
        "GAME_MECHANICS_HYDROLOGY_FILL_ENABLED",
    )


def test_tectonics_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_TECTONICS_ENABLED", "0")
    _assert_flag_off(
        client.post(
            f"{BASE}/tectonics/assign-plates",
            json={"plates": PLATES, "width": 3, "height": 1},
        ),
        "GAME_MECHANICS_TECTONICS_ENABLED",
    )
    _assert_flag_off(
        client.post(
            f"{BASE}/tectonics/classify-boundary",
            json={"plate_a": PLATES[0], "plate_b": PLATES[1]},
        ),
        "GAME_MECHANICS_TECTONICS_ENABLED",
    )
