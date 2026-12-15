"""Voxel terrain deform route tests (TF-VOX-03): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_VOXEL_MESH_ENABLED``, the flag the TF-VOX-03 deform
facade reuses — the TF-19n sculpt sibling pattern); the flag-off test
sets that env var to ``0``.

Stateless posted-SDF contract pinned here: the terrain dict returned
by ``/voxel/heightfield-to-voxel`` is posted back into ``/voxel/deform``
and its returned terrain into ``/voxel/extract-heightfield`` — a carved
tunnel persists in occupancy (bore node air, roof solid, plateau
extracts unchanged) across those calls.
"""

from __future__ import annotations

BASE = "/api/v1/game-engine/terraforge"


def _flat_heights():
    return [[3.0] * 7 for _ in range(5)]


def _step_hill_heights():
    """Plateau block (h=6 for cols 4..8) on a low plain (h=2); tunnel host."""
    return [[6.0 if 4 <= x <= 8 else 2.0 for x in range(13)] for _ in range(5)]


def _lift(client, heights):
    resp = client.post(
        f"{BASE}/voxel/heightfield-to-voxel",
        json={"heights_m": heights, "cell_size_m": 1.0},
    )
    assert resp.status_code == 200, resp.text
    return resp.json()


def test_heightfield_to_voxel_then_raise_then_extract_roundtrip(client):
    lifted = _lift(client, _flat_heights())
    assert lifted["status"] == "ok"
    assert lifted["terrain"]["format"] == "terraforge-voxel-terrain-v1"
    assert lifted["shape_ny_nx"] == [5, 7]
    assert lifted["solid_voxel_count"] > 0

    resp = client.post(
        f"{BASE}/voxel/deform",
        json={
            "terrain": lifted["terrain"],
            "op": {
                "kind": "raise",
                "center_xy_m": [3.0, 2.0],
                "radius_m": 3.0,
                "params": {"strength_m": 1.0},
            },
        },
    )
    assert resp.status_code == 200, resp.text
    raised = resp.json()
    assert raised["status"] == "ok"
    # TF-VOX-01 measured pin: centre column rises by 0.7702 m.
    assert abs(raised["heights_m"][2][3] - 3.7702) < 0.02
    assert raised["op"]["kind"] == "raise"
    assert raised["terrain"]["format"] == "terraforge-voxel-terrain-v1"

    resp = client.post(
        f"{BASE}/voxel/extract-heightfield", json={"terrain": raised["terrain"]}
    )
    assert resp.status_code == 200, resp.text
    extracted = resp.json()
    assert extracted["status"] == "ok"
    assert abs(extracted["heights_m"][2][3] - raised["heights_m"][2][3]) < 1e-9


def test_tunnel_persists_across_posted_calls_plateau_unchanged(client):
    lifted = _lift(client, _step_hill_heights())
    resp = client.post(
        f"{BASE}/voxel/deform",
        json={
            "terrain": lifted["terrain"],
            "op": {
                "kind": "carve_tunnel",
                "path": [[3.0, 2.0, 3.0], [9.0, 2.0, 3.0]],
                "radius_m": 2.0,
                "params": {"strength_m": 6.0},
            },
        },
    )
    assert resp.status_code == 200, resp.text
    tunneled = resp.json()
    # TF-VOX-01 measured pin: 33 voxels flip; occupancy moved...
    assert tunneled["occupancy_changed_voxel_count"] == 33
    assert tunneled["solid_voxel_count_after"] < tunneled["solid_voxel_count_before"]
    # ...bore is air and roof solid in the posted SDF...
    sdf = tunneled["terrain"]["sdf_m"]
    assert sdf[2][6][3] > 0.0
    assert sdf[2][6][5] < 0.0

    # ...while the extracted plateau above the bore is unchanged.
    resp = client.post(
        f"{BASE}/voxel/extract-heightfield", json={"terrain": tunneled["terrain"]}
    )
    assert resp.status_code == 200, resp.text
    extracted = resp.json()
    assert extracted["heights_m"][2][4:9] == [6.0] * 5
    assert extracted["solid_voxel_count"] == tunneled["solid_voxel_count_after"]


def test_deform_is_deterministic(client):
    lifted = _lift(client, _flat_heights())
    payload = {
        "terrain": lifted["terrain"],
        "op": {
            "kind": "flatten",
            "center_xy_m": [3.0, 2.0],
            "radius_m": 4.0,
            "params": {"target_height_m": 5.0},
        },
    }
    first = client.post(f"{BASE}/voxel/deform", json=payload)
    second = client.post(f"{BASE}/voxel/deform", json=payload)
    assert first.status_code == second.status_code == 200
    assert first.json() == second.json()
    assert first.json()["heights_m"][2][3] == 5.0


def test_bad_op_kind_400_typed_field(client):
    lifted = _lift(client, _flat_heights())
    resp = client.post(
        f"{BASE}/voxel/deform",
        json={
            "terrain": lifted["terrain"],
            "op": {"kind": "explode", "radius_m": 2.0, "params": {}},
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert detail["details"]["field"] == "kind"


def test_bad_radius_400_typed_field(client):
    lifted = _lift(client, _flat_heights())
    resp = client.post(
        f"{BASE}/voxel/deform",
        json={
            "terrain": lifted["terrain"],
            "op": {
                "kind": "raise",
                "center_xy_m": [3.0, 2.0],
                "radius_m": 0.0,
                "params": {"strength_m": 1.0},
            },
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert detail["details"]["field"] == "radius_m"


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_VOXEL_MESH_ENABLED", "0")
    resp = client.post(
        f"{BASE}/voxel/heightfield-to-voxel",
        json={"heights_m": _flat_heights(), "cell_size_m": 1.0},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_VOXEL_MESH_ENABLED"
