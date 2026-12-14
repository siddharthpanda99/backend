"""DAG-1 route tests: enriched /devices + output_node preview (real paths)."""

BASE = "/api/v1/game-engine/terraforge"


def _dag() -> dict:
    return {
        "nodes": [
            {
                "id": "bridge",
                "device_type": "ridged_multifractal",
                "params": {"seed": 11, "device": "cpu"},
            },
            {
                "id": "noise",
                "device_type": "ridged_multifractal",
                "params": {"seed": 7, "device": "cpu"},
            },
            {
                "id": "thermal",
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
                "source_node": "noise",
                "source_port": "height",
                "target_node": "thermal",
                "target_port": "height",
            }
        ],
    }


def test_devices_entries_gain_specs_additively(client):
    resp = client.get(f"{BASE}/devices")
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 25 == len(body["devices"])
    by_type = {d["device_type"]: d for d in body["devices"]}
    # Old fields preserved for existing UI consumers.
    assert by_type["hydraulic_erosion"]["primary_port"] == "height"
    assert "pipe_erosion" in by_type
    for entry in body["devices"]:
        assert "device_type" in entry and "primary_port" in entry
        assert "ports_in" in entry and "ports_out" in entry and "params" in entry
        assert entry["ports_out"]
        for port in entry["ports_in"] + entry["ports_out"]:
            assert {"name", "type", "required"} <= set(port)
        for param in entry["params"]:
            assert {"name", "type", "default", "description"} <= set(param)
    thermal = {p["name"]: p for p in by_type["thermal_erosion"]["params"]}
    assert thermal["talus_height"]["default"] == 0.03
    assert thermal["device"]["enum_values"] == ["auto", "cpu", "cuda"]
    assert by_type["poisson_scatter"]["ports_out"] == [
        {"name": "positions", "type": "instances", "required": False}
    ]
    assert by_type["snow_accumulation"]["primary_port"] == "snow"


def test_dag_run_output_node_preview_differs_from_final(client):
    node_resp = client.post(
        f"{BASE}/dag/run",
        json={"dag": _dag(), "width": 48, "height": 48, "output_node": "noise"},
    )
    assert node_resp.status_code == 200
    node_body = node_resp.json()
    assert node_body["preview_kind"] == "raster"
    assert node_body["output_node"] == "noise"
    assert node_body["output_port"] == "height"
    assert node_body["node_stats"] == {
        "node_id": "noise",
        "device_type": "ridged_multifractal",
        "cache_hit": False,
    }
    assert len(node_body["preview"]) == 48 * 48

    final_resp = client.post(
        f"{BASE}/dag/run", json={"dag": _dag(), "width": 48, "height": 48}
    )
    assert final_resp.status_code == 200
    final_body = final_resp.json()
    assert final_body["preview_kind"] == "raster"
    assert final_body["output_node"] is None
    assert final_body["node_stats"] is None
    assert node_body["preview"] != final_body["preview"]


def test_dag_run_output_node_deterministic(client):
    payload = {"dag": _dag(), "width": 32, "height": 32, "output_node": "noise"}
    a = client.post(f"{BASE}/dag/run", json=payload)
    b = client.post(f"{BASE}/dag/run", json=payload)
    assert a.status_code == b.status_code == 200
    assert a.json()["preview"] == b.json()["preview"]
    assert a.json()["stats"] == b.json()["stats"]


def test_dag_run_unknown_output_node_400_typed(client):
    resp = client.post(
        f"{BASE}/dag/run",
        json={"dag": _dag(), "width": 32, "height": 32, "output_node": "nope"},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "output_node"
    assert detail["details"]["node_id"] == "nope"


def test_dag_run_positions_output_node_stats_kind(client):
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
    resp = client.post(
        f"{BASE}/dag/run",
        json={"dag": dag, "width": 32, "height": 32, "output_node": "scatter"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["preview_kind"] == "stats"
    assert body["preview"] == []
    assert body["preview_width"] == 0 and body["preview_height"] == 0
    assert body["output_port"] == "positions"
    assert body["node_stats"]["device_type"] == "poisson_scatter"
    assert body["stats"] is not None


def test_dag_run_old_payload_without_output_node_still_200(client):
    resp = client.post(
        f"{BASE}/dag/run", json={"dag": _dag(), "width": 32, "height": 32}
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["order"] == ["bridge", "noise", "thermal"]
    assert len(body["preview"]) == 32 * 32
