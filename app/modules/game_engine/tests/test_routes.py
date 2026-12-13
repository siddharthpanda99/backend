"""TerraForge thin-route tests: minimal app, real service paths."""

BASE = "/api/v1/game-engine/terraforge"


def _cycle_dag() -> dict:
    return {
        "dag": {
            "nodes": [
                {
                    "id": "a",
                    "device_type": "thermal_erosion",
                    "params": {"device": "cpu"},
                },
                {
                    "id": "b",
                    "device_type": "thermal_erosion",
                    "params": {"device": "cpu"},
                },
            ],
            "edges": [
                {
                    "id": "e1",
                    "source_node": "a",
                    "source_port": "height",
                    "target_node": "b",
                    "target_port": "height",
                },
                {
                    "id": "e2",
                    "source_node": "b",
                    "source_port": "height",
                    "target_node": "a",
                    "target_port": "height",
                },
            ],
        },
        "width": 32,
        "height": 32,
    }


def test_health_200(client):
    resp = client.get(f"{BASE}/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["module"] == "terraforge"
    assert body["version"] == "0.1.0"
    assert body["flags"]["GAME_ENGINE_ENABLED"] is True
    assert body["flags"]["TERRAFORGE_ENABLED"] is True


def test_devices_lists_registry_incl_hydraulic_erosion(client):
    resp = client.get(f"{BASE}/devices")
    assert resp.status_code == 200
    body = resp.json()
    types = {d["device_type"] for d in body["devices"]}
    assert "hydraulic_erosion" in types
    assert body["count"] == len(types) >= 10


def test_generate_200_shape(client):
    resp = client.post(
        f"{BASE}/generate",
        json={"seed": 1, "num_cells": 100, "preview_res": 32},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["width"] == 32 and body["height"] == 32
    assert len(body["preview"]) == 32 * 32
    assert body["stats"]["min"] <= body["stats"]["mean"] <= body["stats"]["max"]
    assert body["cell_count"] == 100


def test_generate_preview_cap_400_typed_body(client):
    resp = client.post(f"{BASE}/generate", json={"seed": 1, "preview_res": 257})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "preview_res"
    assert detail["details"]["maximum"] == 256


def test_dag_run_cycle_400_typed_body(client):
    resp = client.post(f"{BASE}/dag/run", json=_cycle_dag())
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "cycle" in detail["error"].lower()
    assert set(detail["details"]["nodes"]) == {"a", "b"}


def test_dag_run_200_preview_shape(client):
    payload = {
        "dag": {
            "nodes": [
                {
                    "id": "src",
                    "device_type": "ridged_multifractal",
                    "params": {"seed": 3, "device": "cpu"},
                }
            ],
            "edges": [],
        },
        "width": 64,
        "height": 64,
    }
    resp = client.post(f"{BASE}/dag/run", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    assert body["order"] == ["src"]
    assert body["preview_width"] == 64
    assert len(body["preview"]) == 64 * 64


def test_validation_run_200_report_shape(client):
    ramp = [float(col) for _row in range(32) for col in range(32)]
    payload = {
        "height_raster": ramp,
        "raster_width": 32,
        "raster_height": 32,
        "world_size_m": [3200.0, 3200.0],
        "elevation_scale_m": 1.0,
        "landmarks": [{"id": "keep1", "type": "castle", "x": 0.95, "y": 0.5}],
    }
    resp = client.post(f"{BASE}/validation/run", json=payload)
    assert resp.status_code == 200
    body = resp.json()
    check_ids = {c["check_id"] for c in body["checks"]}
    assert "slope.p95" in check_ids
    assert "seam.continuity" in check_ids
    assert body["landmark_placements"][0]["landmark_id"] == "keep1"
    assert body["landmark_placements"][0]["elevation_percentile"] > 90.0
    assert body["pass_count"] + body["warn_count"] + body["fail_count"] + body[
        "skip_count"
    ] == len(body["checks"])


def test_disabled_flag_503(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/generate",
        json={"seed": 1, "num_cells": 50, "preview_res": 32},
    )
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()
    # Health stays available and honestly reports the flag state.
    health = client.get(f"{BASE}/health")
    assert health.status_code == 200
    assert health.json()["flags"]["GAME_ENGINE_ENABLED"] is True
    assert health.json()["flags"]["TERRAFORGE_ENABLED"] is False
