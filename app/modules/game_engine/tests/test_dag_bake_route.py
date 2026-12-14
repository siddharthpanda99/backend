"""Tiled DAG bake route tests (INT-3c): minimal app, real bake path.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). The bake writes under a tmp
``GENERATED_CONTENT`` root injected by monkeypatching the
terraforge_router module global (the bake service itself takes an
explicit ``out_dir``; the route only confines caller paths under
``GENERATED_CONTENT/terraforge_bakes``). Flag-on comes from the
conftest autouse fixture (staging defaults chain
GAME_ENGINE_ENABLED -> TERRAFORGE_ENABLED -> TERRAFORGE_TILED_BAKE).
"""

from __future__ import annotations

from pathlib import Path

BASE = "/api/v1/game-engine/terraforge"


def _bridge_dag() -> dict:
    return {
        "nodes": [
            {"id": "src", "device_type": "azgaar_bridge", "params": {"seed": 42}}
        ],
        "edges": [],
    }


def _bake_payload(out_dir: Path | None = None) -> dict:
    payload: dict = {
        "seed": 7,
        "points": 300,
        "dag": _bridge_dag(),
        "extent": {
            "x_min_m": 0.0,
            "y_min_m": 0.0,
            "x_max_m": 512.0,
            "y_max_m": 512.0,
            "meters_per_pixel": 1.0,
            "tile_resolution": 256,
            "halo_pixels": 16,
        },
    }
    if out_dir is not None:
        payload["out_dir"] = str(out_dir)
    return payload


def test_dag_bake_200_report_and_manifest(client, tmp_path, monkeypatch):
    from app.modules.game_engine.routes import terraforge_router as tf_router

    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)
    out_dir = generated / "terraforge_bakes" / "route-test"

    resp = client.post(f"{BASE}/dag/bake", json=_bake_payload(out_dir))
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "complete"
    assert body["width_px"] == 512 and body["height_px"] == 512
    assert body["tile_count"] == 4 and body["completed_count"] == 4
    assert body["world_hash"] and body["head_hash"]
    assert (out_dir / "manifest.json").is_file()
    assert Path(body["manifest_path"]) == out_dir / "manifest.json"


def test_dag_bake_extent_pixels_cap_400(client):
    payload = _bake_payload()
    payload["extent"] = {
        "x_min_m": 0.0,
        "y_min_m": 0.0,
        "x_max_m": 5000.0,
        "y_max_m": 5000.0,
        "meters_per_pixel": 1.0,
        "tile_resolution": 1024,
        "halo_pixels": 16,
    }
    resp = client.post(f"{BASE}/dag/bake", json=payload)
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "extent"
    assert detail["details"]["maximum"] == 4_000_000
    assert detail["details"]["requested"] == 25_000_000


def test_dag_bake_tiles_cap_400(client):
    payload = _bake_payload()
    payload["extent"]["x_max_m"] = 1024.0
    payload["extent"]["y_max_m"] = 1024.0
    payload["extent"]["tile_resolution"] = 64  # 16x16 = 256 tiles > 64
    resp = client.post(f"{BASE}/dag/bake", json=payload)
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "tile_resolution"
    assert detail["details"]["maximum"] == 64
    assert detail["details"]["requested"] == 256


def test_dag_bake_out_dir_traversal_400(client, tmp_path):
    outside = tmp_path / "elsewhere" / "bake"
    resp = client.post(f"{BASE}/dag/bake", json=_bake_payload(outside))
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "out_dir"
    assert not outside.exists()  # refused before any bake work


def test_dag_bake_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_TILED_BAKE", "0")
    resp = client.post(f"{BASE}/dag/bake", json=_bake_payload())
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()
