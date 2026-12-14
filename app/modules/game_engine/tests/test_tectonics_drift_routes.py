"""Tectonics drift route tests (TF-68j): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_TECTONICS_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the TF-80b tectonics sibling pattern).

Fixtures mirror the TF-68i facade pins in
``common_lib/.../terraforge/tests/test_tectonics_drift_service.py``
(read-only): convergent a=(2,1) v=(+1,0) continental d=0.2 and
b=(17,1) v=(-0.5,0) oceanic d=-0.1 on a 20x3 grid at dt=1.0 Myr/tick
give a per-tick delta of 2.58, so after 5 ticks the cumulative cell
[0][10] is 5*2.58 = 12.9 (with [0][9]=2.58 and [0][11]=4*2.58=10.32
at the moving seam).
"""

from __future__ import annotations

import pytest

BASE = "/api/v1/game-engine/terraforge"

PLATES = [
    {
        "id": "a",
        "seed": [2.0, 1.0],
        "velocity": [1.0, 0.0],
        "kind": "continental",
        "density_contrast": 0.2,
    },
    {
        "id": "b",
        "seed": [17.0, 1.0],
        "velocity": [-0.5, 0.0],
        "kind": "oceanic",
        "density_contrast": -0.1,
    },
]
CONVERGENT_PER_TICK = 2.58
ADVANCE_PAYLOAD = {
    "plates": PLATES,
    "ticks": 5,
    "dt_myr_per_tick": 1.0,
    "grid_w": 20,
    "grid_h": 3,
}
BASE_ELEV = [[0.0, 0.5], [-1.0, 2.0]]
CUMULATIVE_UPLIFT = [[CONVERGENT_PER_TICK, 0.0], [0.0, -0.6225]]
ELEVATION_PAYLOAD = {
    "base_elev": BASE_ELEV,
    "cumulative_uplift": CUMULATIVE_UPLIFT,
}


def _assert_close_grid(actual, expected) -> None:
    assert len(actual) == len(expected)
    for row_a, row_e in zip(actual, expected, strict=True):
        assert len(row_a) == len(row_e)
        for v_a, v_e in zip(row_a, row_e, strict=True):
            assert v_a == pytest.approx(v_e)


def test_tectonics_advance_convergent_200(client):
    resp = client.post(f"{BASE}/tectonics/advance", json=ADVANCE_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    cumulative = body["cumulative_uplift_grid"]
    # Hand-derived cumulative cells (5 ticks, moving seam).
    assert cumulative[0][10] == pytest.approx(5 * CONVERGENT_PER_TICK)  # 12.9
    assert cumulative[0][9] == pytest.approx(CONVERGENT_PER_TICK)
    assert cumulative[0][11] == pytest.approx(4 * CONVERGENT_PER_TICK)
    assert cumulative[0][0] == 0.0
    # Seeds: a (2,1)+5*(1,0), b (17,1)+5*(-0.5,0).
    after = {p["id"]: p for p in body["plates_after"]}
    assert after["a"]["seed"] == [7.0, 1.0]
    assert after["b"]["seed"] == [14.5, 1.0]
    assert body["final_grid"] == [["a"] * 11 + ["b"] * 9 for _ in range(3)]
    assert [h["tick"] for h in body["history"]] == [1, 2, 3, 4, 5]


def test_tectonics_elevation_after_hand_sum_200(client):
    resp = client.post(f"{BASE}/tectonics/elevation-after", json=ELEVATION_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    _assert_close_grid(
        body["elevation"],
        [[CONVERGENT_PER_TICK, 0.5], [-1.0, 2.0 - 0.6225]],
    )
    # No clamp: raw sum passes through far outside any elevation band.
    resp = client.post(
        f"{BASE}/tectonics/elevation-after",
        json={"base_elev": [[10.0]], "cumulative_uplift": [[5.0]]},
    )
    assert resp.status_code == 200
    assert resp.json()["elevation"] == [[15.0]]


def test_tectonics_drift_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_TECTONICS_ENABLED", "0")
    for path, payload in (
        ("/tectonics/advance", ADVANCE_PAYLOAD),
        ("/tectonics/elevation-after", ELEVATION_PAYLOAD),
    ):
        resp = client.post(f"{BASE}{path}", json=payload)
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert "disabled" in detail["error"].lower()
        assert detail["details"]["flag"] == "GAME_MECHANICS_TECTONICS_ENABLED"


def test_tectonics_advance_bad_ticks_type_400_field(client):
    # ticks must be a non-negative int; a string names the ticks field.
    resp = client.post(
        f"{BASE}/tectonics/advance",
        json={**ADVANCE_PAYLOAD, "ticks": "five"},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["error"]
    assert isinstance(detail["details"], dict)
    assert detail["details"]["field"] == "ticks"
