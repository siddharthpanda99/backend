"""Generation-graph executor GRID route tests (TF-44h): live HTTP proof.

TF-44e merged the real TerrainDAG grid registry into the facade
(``handler_kinds="grid"`` -> builtins + grid kinds, lazy-import cycle
guard in ``runtime/service_api._build_handler_registry``) and TF-44g
bound the last two kinds (``blend`` / ``poisson_scatter``) in-process.
TF-44e verified the Backend route pass-through by source-reading only;
this file live-proves it over HTTP with the sibling ``client`` fixture
(terraforge router at ``/api/v1/game-engine/terraforge``, flag-on from
the conftest autouse fixture):

- blend: ``constant -> ridged_multifractal -> thermal_erosion ->
  blend`` (mask from a ``constant`` stage, bound explicitly via
  ``params.port_map``) — grid dims preserved, all values finite, and
  blend cells hand-checked against the device semantics
  ``a*(1-clip(mask)) + b*clip(mask)`` using the thermal grid returned
  in the same HTTP response (a=thermal, b=constant 100, mask in [0, 1]
  so clipping is identity).
- poisson: ``constant`` density grid -> ``poisson_scatter`` — points
  envelope (no grid/shape), ``count <= max_points``, bounds in [0, 1].
- flag-off: one typed 503 (unknown-registry 400 is TF-44e, not
  duplicated here).

Handlers cross HTTP as DATA only: ``handler_kinds="grid"`` is a plain
string on the wire; no callables are sent.
"""

from __future__ import annotations

import math

import pytest

BASE = "/api/v1/game-engine/terraforge"

# 4 rows x 5 cols — the dims the TF-44e facade chain already proves.
ROWS, COLS = 4, 5

# Mask from the constant stage (all values already in [0, 1]).
MASK_GRID = [
    [0.0, 0.5, 0.25, 1.0, 0.0],
    [0.5, 0.25, 0.5, 0.75, 1.0],
    [1.0, 0.75, 0.25, 0.5, 0.0],
    [0.25, 0.0, 1.0, 0.5, 0.75],
]
B_VALUE = 100.0

BLEND_STAGES = [
    {
        "stage_id": "src",
        "kind": "constant",
        "params": {
            "value": {
                "grid": [[0.0] * COLS for _ in range(ROWS)],
                "shape": [ROWS, COLS],
            }
        },
        "depends_on": [],
    },
    {
        "stage_id": "ridged",
        "kind": "ridged_multifractal",
        "params": {"seed": 7, "base_frequency": 0.3},
        "depends_on": ["src"],
    },
    {
        "stage_id": "thermal",
        "kind": "thermal_erosion",
        "params": {"talus_height": 0.03, "iterations": 8},
        "depends_on": ["ridged"],
    },
    {
        "stage_id": "b_const",
        "kind": "constant",
        "params": {
            "value": {
                "grid": [[B_VALUE] * COLS for _ in range(ROWS)],
                "shape": [ROWS, COLS],
            }
        },
        "depends_on": [],
    },
    {
        "stage_id": "mask_const",
        "kind": "constant",
        "params": {"value": {"grid": MASK_GRID, "shape": [ROWS, COLS]}},
        "depends_on": [],
    },
    {
        # depends_on is deliberately mask-first: without port_map the
        # default a/b/mask-by-order convention would bind mask as "a".
        # The explicit port_map must win over HTTP exactly as in-process.
        "stage_id": "blend_out",
        "kind": "blend",
        "params": {"port_map": {"a": "thermal", "b": "b_const", "mask": "mask_const"}},
        "depends_on": ["mask_const", "b_const", "thermal"],
    },
]

POISSON_STAGES = [
    {
        "stage_id": "dens",
        "kind": "constant",
        "params": {
            "value": {"grid": [[1.0] * 20 for _ in range(20)], "shape": [20, 20]}
        },
        "depends_on": [],
    },
    {
        "stage_id": "scatter",
        "kind": "poisson_scatter",
        "params": {"max_points": 5, "min_distance_px": 4, "seed": 7},
        "depends_on": ["dens"],
    },
]


def _finite(grid) -> bool:
    return all(math.isfinite(float(v)) for row in grid for v in row)


def test_execute_plan_grid_blend_chain_http(client):
    resp = client.post(
        f"{BASE}/generation-graph/execute-plan",
        json={
            "stages": BLEND_STAGES,
            "rerun_stage_ids": [
                "blend_out",
                "thermal",
                "mask_const",
                "ridged",
                "b_const",
                "src",
            ],
            "initial_outputs": {},
            "handler_kinds": "grid",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert set(body["executed"]) == {
        "src",
        "ridged",
        "thermal",
        "b_const",
        "mask_const",
        "blend_out",
    }

    ridged = body["outputs"]["ridged"]
    thermal = body["outputs"]["thermal"]
    blend = body["outputs"]["blend_out"]

    # Dims preserved end-to-end through constant -> ridged -> thermal -> blend.
    assert ridged["device_type"] == "ridged_multifractal"
    assert ridged["shape"] == [ROWS, COLS]
    assert thermal["device_type"] == "thermal_erosion"
    assert thermal["shape"] == [ROWS, COLS]
    assert blend["device_type"] == "blend"
    assert blend["shape"] == [ROWS, COLS]
    assert (
        _finite(ridged["grid"]) and _finite(thermal["grid"]) and _finite(blend["grid"])
    )
    assert len(blend["grid"]) == ROWS and all(len(row) == COLS for row in blend["grid"])

    # Hand-check every blend cell from the thermal grid returned in this
    # same response: expected = a*(1-mask) + b*mask (mask already in [0,1]).
    thermal_grid = thermal["grid"]
    for r in range(ROWS):
        for c in range(COLS):
            expected = (
                thermal_grid[r][c] * (1.0 - MASK_GRID[r][c]) + B_VALUE * MASK_GRID[r][c]
            )
            assert blend["grid"][r][c] == pytest.approx(expected)

    # Middle values pinned explicitly (rows 1-2, col 2):
    # (1,2): mask 0.5  -> a*0.5 + 50
    # (2,2): mask 0.25 -> a*0.75 + 25
    assert blend["grid"][1][2] == pytest.approx(thermal_grid[1][2] * 0.5 + 50.0)
    assert blend["grid"][2][2] == pytest.approx(thermal_grid[2][2] * 0.75 + 25.0)


def test_execute_plan_grid_poisson_http(client):
    resp = client.post(
        f"{BASE}/generation-graph/execute-plan",
        json={
            "stages": POISSON_STAGES,
            "rerun_stage_ids": ["scatter", "dens"],
            "initial_outputs": {},
            "handler_kinds": "grid",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["executed"] == ["dens", "scatter"]

    out = body["outputs"]["scatter"]
    # Points envelope only — no grid/shape keys (TF-44g contract).
    assert set(out) == {"points", "count", "device_type"}
    assert out["device_type"] == "poisson_scatter"
    assert out["count"] == len(out["points"])
    assert 1 <= out["count"] <= 5  # max_points bound over HTTP
    for point in out["points"]:
        assert len(point) == 2
        x, y = point
        assert math.isfinite(x) and math.isfinite(y)
        assert 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0


def test_execute_plan_grid_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_GENERATION_GRAPH_ENABLED", "0")
    resp = client.post(
        f"{BASE}/generation-graph/execute-plan",
        json={
            "stages": BLEND_STAGES,
            "rerun_stage_ids": ["src"],
            "initial_outputs": {},
            "handler_kinds": "grid",
        },
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"]["flag"] == "GAME_MECHANICS_GENERATION_GRAPH_ENABLED"
