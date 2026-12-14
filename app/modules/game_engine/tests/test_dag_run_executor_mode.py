"""TF-44o ``POST /dag/run`` executor-handler dispatch tests (real paths).

Pins the additive ``handler_mode`` request field on the existing
route (default ``"legacy"`` = pre-change ``TerrainDAGExecutor``
dispatch, byte-identical; ``"executor"`` = TF-44 generation-executor
dispatch via ``execute_plan`` + ``default_handler_registry()``):

- legacy default (field absent AND explicit ``"legacy"``) matches the
  pre-change fixture response exactly (preview sha256 + stats pinned
  from the pre-TF-44o baseline capture);
- executor mode on the same tiny DAG (ridged -> thermal) returns the
  EXACT same preview list (same ``DEFAULT_DEVICES`` adapters under
  both dispatches; measured sha256 identical) with min/max exact and
  mean within the measured float64 list round-trip delta (2.4e-08,
  asserted at 1e-6); ``output_node`` preview, blend ``port_map``
  translation, splatmap color preview and poisson stats-kind all
  equivalent the same way;
- the seam really switches: executor mode never calls
  ``TerrainDAGExecutor.execute`` and does call
  ``runtime.executor.execute_plan`` (counting patches, TF-44i style);
- unknown kind in executor mode is a typed 400 from the executor
  preflight (``field="handlers"``, stage kind/id) — never a silent
  legacy fallback (legacy mode keeps its own typed 400 shape);
- flag-off is unchanged (503 in both modes);
- executor-mode-only divergences pinned honestly: TF-44c builtin
  ``constant`` accepted (legacy rejects it as an unknown device) and
  ``bypass`` nodes fail loud typed (legacy honours bypass).
"""

import hashlib
import json
import math

import pytest

BASE = "/api/v1/game-engine/terraforge"

# Pre-change (pre-TF-44o) legacy fixture: ridged(seed 5) -> thermal
# (talus 0.001, 12 iters) at 32x32, captured before this slice landed.
LEGACY_FIXTURE_PREVIEW_SHA256 = (
    "b077bb23557c0f7d26db9b621f39929f9b746c47be23fbae4e7f76cb2de10f18"
)
LEGACY_FIXTURE_STATS = {
    "min": 0.28853198885917664,
    "max": 0.5695165395736694,
    "mean": 0.4256209433078766,
}
MEAN_ROUNDTRIP_TOL = 1e-6  # measured delta 2.33e-08 (float32->list->float64 mean)


def _dag() -> dict:
    return {
        "nodes": [
            {
                "id": "src",
                "device_type": "ridged_multifractal",
                "params": {"seed": 5, "device": "cpu"},
            },
            {
                "id": "th",
                "device_type": "thermal_erosion",
                "params": {
                    "talus_height": 0.001,
                    "iterations": 12,
                    "rate": 1.0,
                    "device": "cpu",
                },
            },
        ],
        "edges": [
            {
                "id": "e1",
                "source_node": "src",
                "source_port": "height",
                "target_node": "th",
                "target_port": "height",
            }
        ],
    }


def _post(client, dag: dict, **extra):
    payload = {"dag": dag, "width": 32, "height": 32}
    payload.update(extra)
    return client.post(f"{BASE}/dag/run", json=payload)


def _sha(values: list) -> str:
    return hashlib.sha256(json.dumps(values).encode()).hexdigest()


def _assert_stats_close(actual: dict, expected: dict) -> None:
    assert actual["min"] == expected["min"]  # exact (measured)
    assert actual["max"] == expected["max"]  # exact (measured)
    assert actual["mean"] == pytest.approx(expected["mean"], abs=MEAN_ROUNDTRIP_TOL)


class TestLegacyDefaultUnchanged:
    def test_absent_handler_mode_matches_prechange_fixture(self, client):
        resp = _post(client, _dag())
        assert resp.status_code == 200
        body = resp.json()
        assert body["order"] == ["src", "th"]
        assert body["cache_hits"] == 0
        assert body["cache_misses"] == 2
        assert (body["preview_width"], body["preview_height"]) == (32, 32)
        assert len(body["preview"]) == 32 * 32
        assert body["preview_kind"] == "raster"
        assert body["stats"] == LEGACY_FIXTURE_STATS
        assert _sha(body["preview"]) == LEGACY_FIXTURE_PREVIEW_SHA256

    def test_explicit_legacy_equals_default(self, client):
        default = _post(client, _dag())
        legacy = _post(client, _dag(), handler_mode="legacy")
        assert default.status_code == legacy.status_code == 200
        assert legacy.json() == default.json()

    def test_invalid_handler_mode_422(self, client):
        resp = _post(client, _dag(), handler_mode="bogus")
        assert resp.status_code == 422


class TestExecutorEquivalence:
    def test_executor_tiny_dag_exact_preview_vs_legacy(self, client):
        legacy = _post(client, _dag()).json()
        resp = _post(client, _dag(), handler_mode="executor")
        assert resp.status_code == 200
        body = resp.json()
        # Exact preview equality (measured: identical sha256; same
        # adapters underneath both dispatches).
        assert body["preview"] == legacy["preview"]
        assert _sha(body["preview"]) == LEGACY_FIXTURE_PREVIEW_SHA256
        assert len(body["preview"]) == 1024
        assert all(math.isfinite(v) for v in body["preview"])
        _assert_stats_close(body["stats"], legacy["stats"])
        assert body["order"] == legacy["order"] == ["src", "th"]
        assert body["cache_hits"] == legacy["cache_hits"] == 0
        assert body["cache_misses"] == legacy["cache_misses"] == 2
        assert body["preview_kind"] == legacy["preview_kind"] == "raster"
        assert body["output_node"] is None and body["output_port"] is None
        assert body["node_stats"] is None
        for nid in ("src", "th"):
            assert (
                body["nodes"][nid]["device_type"] == legacy["nodes"][nid]["device_type"]
            )
            assert (
                body["nodes"][nid]["status"]
                == legacy["nodes"][nid]["status"]
                == "computed"
            )
            for port, lstats in legacy["nodes"][nid]["outputs"].items():
                _assert_stats_close(body["nodes"][nid]["outputs"][port], lstats)

    def test_executor_output_node_preview_exact_vs_legacy(self, client):
        legacy = _post(client, _dag(), output_node="src")
        executor = _post(client, _dag(), handler_mode="executor", output_node="src")
        assert legacy.status_code == executor.status_code == 200
        lb, eb = legacy.json(), executor.json()
        assert eb["preview"] == lb["preview"]
        assert eb["output_node"] == lb["output_node"] == "src"
        assert eb["output_port"] == lb["output_port"] == "height"
        assert (
            eb["node_stats"]
            == lb["node_stats"]
            == {
                "node_id": "src",
                "device_type": "ridged_multifractal",
                "cache_hit": False,
            }
        )
        _assert_stats_close(eb["stats"], lb["stats"])

    def test_executor_blend_port_map_translation_exact(self, client):
        dag = {
            "nodes": [
                {
                    "id": "src",
                    "device_type": "ridged_multifractal",
                    "params": {"seed": 42, "device": "cpu"},
                },
                {
                    "id": "clamp",
                    "device_type": "clamp",
                    "params": {"minimum": -1.0, "maximum": 1.0},
                },
                {
                    "id": "curve",
                    "device_type": "curve_remap",
                    "params": {"curve_points": [[-1.0, 0.0], [0.0, 0.4], [1.0, 1.0]]},
                },
                {
                    "id": "masknode",
                    "device_type": "select_elevation",
                    "params": {"low": -0.1, "high": 0.9},
                },
                {"id": "sink", "device_type": "blend", "params": {}},
            ],
            "edges": [
                {
                    "id": "e1",
                    "source_node": "src",
                    "source_port": "height",
                    "target_node": "clamp",
                    "target_port": "height",
                },
                {
                    "id": "e2",
                    "source_node": "src",
                    "source_port": "height",
                    "target_node": "curve",
                    "target_port": "height",
                },
                {
                    "id": "e3",
                    "source_node": "src",
                    "source_port": "height",
                    "target_node": "masknode",
                    "target_port": "height",
                },
                {
                    "id": "e4",
                    "source_node": "clamp",
                    "source_port": "height",
                    "target_node": "sink",
                    "target_port": "a",
                },
                {
                    "id": "e5",
                    "source_node": "curve",
                    "source_port": "height",
                    "target_node": "sink",
                    "target_port": "b",
                },
                {
                    "id": "e6",
                    "source_node": "masknode",
                    "source_port": "mask",
                    "target_node": "sink",
                    "target_port": "mask",
                },
            ],
        }
        legacy = _post(client, dag)
        executor = _post(client, dag, handler_mode="executor")
        assert legacy.status_code == executor.status_code == 200
        lb, eb = legacy.json(), executor.json()
        assert eb["preview"] == lb["preview"]  # exact (sha-equal measured)
        assert eb["order"] == lb["order"]
        _assert_stats_close(eb["stats"], lb["stats"])

    def test_executor_splatmap_color_preview_exact(self, client):
        dag = {
            "nodes": [
                {
                    "id": "src",
                    "device_type": "ridged_multifractal",
                    "params": {"seed": 3, "device": "cpu"},
                },
                {
                    "id": "th",
                    "device_type": "thermal_erosion",
                    "params": {"talus_height": 0.001, "iterations": 4, "device": "cpu"},
                },
                {"id": "pack", "device_type": "splatmap_packer", "params": {}},
            ],
            "edges": [
                {
                    "id": "e1",
                    "source_node": "src",
                    "source_port": "height",
                    "target_node": "th",
                    "target_port": "height",
                },
                {
                    "id": "e2",
                    "source_node": "th",
                    "source_port": "height",
                    "target_node": "pack",
                    "target_port": "mask0",
                },
            ],
        }
        legacy = _post(client, dag)
        executor = _post(client, dag, handler_mode="executor")
        assert legacy.status_code == executor.status_code == 200
        lb, eb = legacy.json(), executor.json()
        assert eb["preview_kind"] == lb["preview_kind"] == "color"
        assert eb["preview"] == lb["preview"] == []
        assert eb["preview_rgba"] == lb["preview_rgba"]  # exact (measured)
        assert len(eb["preview_rgba"]) == 32 * 32 * 4
        assert eb["stats"] == lb["stats"]

    def test_executor_poisson_stats_kind_equivalent(self, client):
        dag = {
            "nodes": [
                {
                    "id": "src",
                    "device_type": "ridged_multifractal",
                    "params": {"seed": 5, "device": "cpu"},
                },
                {
                    "id": "scatter",
                    "device_type": "poisson_scatter",
                    "params": {"max_points": 16, "seed": 5},
                },
            ],
            "edges": [
                {
                    "id": "e1",
                    "source_node": "src",
                    "source_port": "height",
                    "target_node": "scatter",
                    "target_port": "mask",
                }
            ],
        }
        legacy = _post(client, dag, output_node="scatter")
        executor = _post(client, dag, handler_mode="executor", output_node="scatter")
        assert legacy.status_code == executor.status_code == 200
        lb, eb = legacy.json(), executor.json()
        assert eb["preview_kind"] == lb["preview_kind"] == "stats"
        assert eb["preview"] == lb["preview"] == []
        assert eb["output_port"] == lb["output_port"] == "positions"
        # Points round-trip as lists: measured max delta 3.7e-08.
        for key in ("min", "max", "mean"):
            assert eb["stats"][key] == pytest.approx(
                lb["stats"][key], abs=MEAN_ROUNDTRIP_TOL
            )


class TestExecutorSeamSwitch:
    def test_executor_never_calls_terrain_dag_executor(self, client, monkeypatch):
        from common_lib.modules.game_engine.terraforge import service as service_mod
        from common_lib.modules.game_engine.terraforge.runtime import (
            executor as executor_mod,
        )

        counter = {"legacy_execute": 0, "execute_plan": 0}
        real_executor = service_mod.TerrainDAGExecutor

        class CountingExecutor(real_executor):
            def execute(self, *args, **kwargs):
                counter["legacy_execute"] += 1
                return super().execute(*args, **kwargs)

        real_execute_plan = executor_mod.execute_plan

        def counting_execute_plan(*args, **kwargs):
            counter["execute_plan"] += 1
            return real_execute_plan(*args, **kwargs)

        monkeypatch.setattr(service_mod, "TerrainDAGExecutor", CountingExecutor)
        monkeypatch.setattr(executor_mod, "execute_plan", counting_execute_plan)

        legacy = _post(client, _dag())
        assert legacy.status_code == 200
        assert counter["legacy_execute"] == 1
        assert counter["execute_plan"] == 0

        executor = _post(client, _dag(), handler_mode="executor")
        assert executor.status_code == 200
        # The seam really switched: dispatch went through the TF-44
        # generation executor, never TerrainDAGExecutor.execute.
        assert counter["legacy_execute"] == 1
        assert counter["execute_plan"] == 1
        assert executor.json()["preview"] == legacy.json()["preview"]


class TestExecutorFailLoud:
    def _bogus_dag(self) -> dict:
        return {
            "nodes": [
                {
                    "id": "n",
                    "device_type": "ridged_multifractal",
                    "params": {"seed": 5, "device": "cpu"},
                },
                {"id": "bogusnode", "device_type": "bogus_kind_xyz", "params": {}},
            ],
            "edges": [
                {
                    "id": "e1",
                    "source_node": "n",
                    "source_port": "height",
                    "target_node": "bogusnode",
                    "target_port": "height",
                }
            ],
        }

    def test_unknown_kind_executor_mode_typed_400(self, client):
        resp = _post(client, self._bogus_dag(), handler_mode="executor")
        assert resp.status_code == 400
        detail = resp.json()["detail"]
        # Executor preflight shape (never a silent legacy fallback,
        # whose 400 names device_type/node_id instead).
        assert detail["details"]["field"] == "handlers"
        assert detail["details"]["kind"] == "bogus_kind_xyz"
        assert detail["details"]["stage_id"] == "bogusnode"

        legacy = _post(client, self._bogus_dag())
        assert legacy.status_code == 400
        ldetails = legacy.json()["detail"]["details"]
        assert ldetails["device_type"] == "bogus_kind_xyz"
        assert ldetails["node_id"] == "bogusnode"

    def test_bypass_node_fails_loud_executor_mode(self, client):
        dag = {
            "nodes": [
                {
                    "id": "n",
                    "device_type": "ridged_multifractal",
                    "params": {"seed": 5, "device": "cpu"},
                },
                {
                    "id": "cl",
                    "device_type": "clamp",
                    "params": {"minimum": -2.0, "maximum": 2.0},
                    "bypass": True,
                },
            ],
            "edges": [
                {
                    "id": "e1",
                    "source_node": "n",
                    "source_port": "height",
                    "target_node": "cl",
                    "target_port": "height",
                }
            ],
        }
        resp = _post(client, dag, handler_mode="executor")
        assert resp.status_code == 400
        details = resp.json()["detail"]["details"]
        assert details["reason"] == "bypass_unsupported"
        assert details["stage_id"] == "cl"
        assert details["kind"] == "clamp"
        # Legacy mode honours bypass as before.
        assert _post(client, dag).status_code == 200

    def test_builtin_constant_executor_only(self, client):
        dag = {
            "nodes": [
                {
                    "id": "c",
                    "device_type": "constant",
                    "params": {"value": [[0.25] * 32 for _ in range(32)]},
                },
                {
                    "id": "cl",
                    "device_type": "clamp",
                    "params": {"minimum": 0.0, "maximum": 1.0},
                },
            ],
            "edges": [
                {
                    "id": "e1",
                    "source_node": "c",
                    "source_port": "output",
                    "target_node": "cl",
                    "target_port": "height",
                }
            ],
        }
        resp = _post(client, dag, handler_mode="executor")
        assert resp.status_code == 200
        body = resp.json()
        assert body["order"] == ["c", "cl"]
        assert body["stats"] == {"min": 0.25, "max": 0.25, "mean": 0.25}
        assert all(v == 0.25 for v in body["preview"])
        # Legacy rejects the builtin kind as an unknown device.
        legacy = _post(client, dag)
        assert legacy.status_code == 400
        assert legacy.json()["detail"]["details"]["device_type"] == "constant"


class TestExecutorFlagOff:
    def test_flag_off_503_both_modes(self, client, monkeypatch):
        monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
        legacy = _post(client, _dag())
        executor = _post(client, _dag(), handler_mode="executor")
        assert legacy.status_code == 503
        assert executor.status_code == 503
        assert executor.json()["detail"]["details"]["flag"] == "TERRAFORGE_DEVICES"
