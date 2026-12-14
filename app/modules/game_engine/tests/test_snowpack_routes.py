"""Snowpack route tests (TF-02k): minimal app, real service.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Flag-on comes from the conftest
autouse fixture (``GAME_ENGINE_ENABLED=1`` + staging defaults chain to
``GAME_MECHANICS_SNOWPACK_ENABLED``); the flag-off test sets the
service's own env var to ``0`` (the TF-19i voxel sibling pattern).

Hand values mirror the TF-02g pure-core trajectory in
``common_lib/.../terraforge/tests/test_snowpack.py`` (read-only) and
the TF-02h facade pins in ``test_snowpack_service.py``:
50 idx x 10 mm/pt @ -5C -> 500 mm snowfall; melt of 500 mm @ 5C with
factor 4.0 -> 20 mm; the 3-day season (50 @ -5C, 0 @ 5C, 10 @ 0.5C)
ends at 528 mm.
"""

from __future__ import annotations

from common_lib.modules.game_engine.terraforge.two_d.snowpack import (
    simulate_season as pure_simulate_season,
)

BASE = "/api/v1/game-engine/terraforge"

ACCUMULATE_PAYLOAD = {
    "precip_idx": [[50.0]],
    "temp_c": [[-5.0]],
    "precip_index_to_mm": 10.0,
}
MELT_STEP_PAYLOAD = {
    "snow_mm": [[500.0]],
    "temp_c": [[5.0]],
    "degree_day_factor_mm_per_deg_day": 4.0,
}
# TF-02g 3-day hand trajectory (1x1, factor 10, degree-day 4.0, dt 1):
#   day 1: precip 50 @ -5C -> snow 500, melt 0          -> 500
#   day 2: precip  0 @  5C -> snow   0, melt 20 (=5*4)  -> 480
#   day 3: precip 10 @ 0.5C -> snow 50 / rain 50, pack 530 intra-day,
#          melt 2 (=0.5*4)                              -> 528
#   final 528, peak 530, total melt/runoff 22; days_per_month=2 ->
#   monthly_peak [500, 530].
SEASON_PRECIP = [[[50.0]], [[0.0]], [[10.0]]]
SEASON_TEMP = [[[-5.0]], [[5.0]], [[0.5]]]
SEASON_PARAMS = {
    "precip_index_to_mm": 10.0,
    "degree_day_factor_mm_per_deg_day": 4.0,
    "dt_days": 1.0,
    "days_per_month": 2,
}
SIMULATE_PAYLOAD = {
    "precip_series": SEASON_PRECIP,
    "temp_series": SEASON_TEMP,
    "params": SEASON_PARAMS,
}


def test_snowpack_accumulate_cold_snap_200_hand_values(client):
    resp = client.post(f"{BASE}/snowpack/accumulate", json=ACCUMULATE_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # 50 idx * 10 mm/pt = 500 mm, all snow at -5C.
    assert body["snowfall_mm"] == [[500.0]]
    assert body["snow_mm"] == [[500.0]]
    assert body["rainfall_mm"] == [[0.0]]


def test_snowpack_melt_step_200_hand_values(client):
    resp = client.post(f"{BASE}/snowpack/melt-step", json=MELT_STEP_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    # melt = min(500, 5 * 4 * 1) = 20; after 480; runoff == melt.
    assert body["melt_mm"] == [[20.0]]
    assert body["snow_after"] == [[480.0]]
    assert body["runoff_mm"] == [[20.0]]


def test_snowpack_simulate_season_200_equals_pure_tf02g_trajectory(client):
    resp = client.post(f"{BASE}/snowpack/simulate-season", json=SIMULATE_PAYLOAD)
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    pure = pure_simulate_season(SEASON_PRECIP, SEASON_TEMP, SEASON_PARAMS)
    assert body["final_snow"] == [[528.0]] == pure["final_snow"]
    assert body["peak_snow"] == [[530.0]] == pure["peak_snow"]
    assert body["total_melt"] == [[22.0]] == pure["total_melt"]
    assert body["total_runoff"] == [[22.0]] == pure["total_runoff"]
    assert body["monthly_peak"] == [500.0, 530.0] == pure["monthly_peak"]


def test_snowpack_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_SNOWPACK_ENABLED", "0")
    for path, payload in (
        ("/snowpack/accumulate", ACCUMULATE_PAYLOAD),
        ("/snowpack/melt-step", MELT_STEP_PAYLOAD),
        ("/snowpack/simulate-season", SIMULATE_PAYLOAD),
    ):
        resp = client.post(f"{BASE}{path}", json=payload)
        assert resp.status_code == 503
        detail = resp.json()["detail"]
        assert "disabled" in detail["error"].lower()
        assert detail["details"]["flag"] == "GAME_MECHANICS_SNOWPACK_ENABLED"


def test_snowpack_bad_grid_shape_400_typed_field(client):
    # Paired grids with mismatched shapes: foundation names temp_c.
    cases = (
        (
            "/snowpack/accumulate",
            {"precip_idx": [[50.0, 50.0]], "temp_c": [[-5.0]]},
        ),
        (
            "/snowpack/melt-step",
            {"snow_mm": [[500.0, 500.0]], "temp_c": [[5.0]]},
        ),
    )
    for path, payload in cases:
        resp = client.post(f"{BASE}{path}", json=payload)
        assert resp.status_code == 400
        detail = resp.json()["detail"]
        assert detail["error"]
        assert isinstance(detail["details"], dict)
        assert detail["details"]["field"] == "temp_c"
