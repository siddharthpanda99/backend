"""Tile-stream facade route tests (TF-21p): coverage / sample-height / list.

HTTP transport over ``TileStreamMechanicsService`` (TF-21d facade in
common_lib; no common_lib code is exercised beyond its public dict
contract). Uses the shared conftest ``client`` (terraforge router mounted
at ``/api/v1/game-engine/terraforge``); flag-on comes from the conftest
autouse fixture (staging defaults chain GAME_ENGINE_ENABLED ->
GAME_MECHANICS_TILE_STREAM_ENABLED).

Fixture bake follows the TF-21g sibling pattern: ``manifest.json`` at the
bake root and ``.r16`` payloads under ``tiles/``, written under a tmp
``GENERATED_CONTENT`` root injected by monkeypatching the
terraforge_router module global. The inline manifest dict is also sent
in the POST body (the facade is stateless dict-in/dict-out); for
sample-height, ``base_dir`` is the bake's ``tiles/`` directory because
real manifest tile paths are basenames resolved under ``base_dir`` by
the service-side traversal guard.

Routing decision pinned here: the TF-21g param routes
(``GET /tiles/{bake_id}/manifest``, ``GET /tiles/{bake_id}/{filename}``)
are 3-segment GET-only, while these POST actions are 2-segment
(``/tiles/coverage`` etc.) -- arity and method both differ, so a literal
action is never captured as a ``bake_id`` (see
``test_tiles_action_routes_not_captured_as_bake_id``).
"""

from __future__ import annotations

import json
import struct
from pathlib import Path

BASE = "/api/v1/game-engine/terraforge"
BAKE_ID = "seed42_points800"

DECODE = {
    "height_min": -100.0,
    "height_scale": 200.0,
    "elevation_scale_m_per_unit": 10.0,
}

# Global 8x8 u16 field (TF-21d service-fixture style): extent 8x8 m at
# 1 m/px, tile_resolution 4 -> 2x2 tiles of 4x4 px.
U16_GRID = [[gy * 8 * 1000 + gx * 1000 for gx in range(8)] for gy in range(8)]
U16_GRID[7][7] = 65535
U16_GRID[0][0] = 0


def _tile_bytes(tx: int, ty: int) -> bytes:
    vals = [U16_GRID[ty * 4 + ly][tx * 4 + lx] for ly in range(4) for lx in range(4)]
    return struct.pack("<16H", *vals)


def _manifest(states: dict | None = None, path_overrides: dict | None = None) -> dict:
    states = states or {}
    path_overrides = path_overrides or {}
    tiles = []
    for ty in range(2):
        for tx in range(2):
            tiles.append(
                {
                    "index": ty * 2 + tx,
                    "tx": tx,
                    "ty": ty,
                    "x": tx * 4,
                    "y": ty * 4,
                    "width": 4,
                    "height": 4,
                    "path": path_overrides.get((tx, ty), f"tile_{tx:03d}_{ty:03d}.r16"),
                    "state": states.get((tx, ty), "complete"),
                }
            )
    return {
        "schema": "terraforge.tiled-bake/v1",
        "status": "complete",
        "world_hash": "world-x",
        "extent": {
            "x_min_m": 0.0,
            "y_min_m": 0.0,
            "x_max_m": 8.0,
            "y_max_m": 8.0,
            "meters_per_pixel": 1.0,
            "tile_resolution": 4,
            "halo_pixels": 2,
        },
        "width_px": 8,
        "height_px": 8,
        "tile_resolution": 4,
        "tiles": tiles,
    }


def _make_bake(
    tmp_path, monkeypatch, manifest: dict | None = None
) -> tuple[Path, Path, dict]:
    """Write a TF-21g-layout bake under a tmp GENERATED_CONTENT root.

    Returns ``(bake_dir, tiles_dir, manifest)``; payloads are written
    for every tile entry whose ``path`` is a bare ``.r16`` basename.
    """
    from app.modules.game_engine.routes import terraforge_router as tf_router

    manifest = _manifest() if manifest is None else manifest
    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)
    bake_dir = generated / "terraforge_bakes" / BAKE_ID
    tiles_dir = bake_dir / "tiles"
    tiles_dir.mkdir(parents=True)
    (bake_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    for entry in manifest["tiles"]:
        name = entry["path"]
        if "/" not in name and name.endswith(".r16"):
            (tiles_dir / name).write_bytes(_tile_bytes(entry["tx"], entry["ty"]))
    return bake_dir, tiles_dir, manifest


def test_tile_coverage_200(client):
    resp = client.post(
        f"{BASE}/tiles/coverage",
        json={
            "manifest": _manifest(states={(0, 1): "pending"}),
            "viewport": {"x0": 0, "y0": 0, "x1": 8, "y1": 8},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["tiles_needed"] == 4
    assert body["tiles_present"] == 3
    assert body["missing"] == [[0, 1]]
    assert body["viewport"] == [0.0, 0.0, 8.0, 8.0]
    assert body["tile_px"] == 4
    assert body["extent"] == [0.0, 0.0, 8.0, 8.0]


def test_tile_sample_height_200_tmp_r16(client, tmp_path, monkeypatch):
    _bake_dir, tiles_dir, manifest = _make_bake(tmp_path, monkeypatch)
    resp = client.post(
        f"{BASE}/tiles/sample-height",
        json={
            "manifest": manifest,
            "base_dir": str(tiles_dir),
            "x_m": 0.5,
            "y_m": 0.5,
            "height_params": DECODE,
        },
    )
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "height_m": -1000.0,
        "tile": [0, 0],
        "reason": "ok",
    }
    resp = client.post(
        f"{BASE}/tiles/sample-height",
        json={
            "manifest": manifest,
            "base_dir": str(tiles_dir),
            "x_m": 7.5,
            "y_m": 7.5,
            "height_params": DECODE,
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["height_m"] == 1000.0
    assert body["tile"] == [1, 1]
    assert body["reason"] == "ok"


def test_tile_list_200(client):
    resp = client.post(
        f"{BASE}/tiles/list",
        json={"manifest": _manifest(states={(0, 1): "pending"})},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["tile_px"] == 4
    assert body["extent"] == [0.0, 0.0, 8.0, 8.0]
    assert body["tiles"] == [
        {"tx": 0, "ty": 0, "state": "complete", "present": True},
        {"tx": 1, "ty": 0, "state": "complete", "present": True},
        {"tx": 0, "ty": 1, "state": "pending", "present": False},
        {"tx": 1, "ty": 1, "state": "complete", "present": True},
    ]


def test_tile_stream_routes_flag_off_503_details_flag(client, monkeypatch):
    monkeypatch.setenv("GAME_MECHANICS_TILE_STREAM_ENABLED", "0")
    manifest = _manifest()
    calls = [
        (
            f"{BASE}/tiles/coverage",
            {"manifest": manifest, "viewport": {"x0": 0, "y0": 0, "x1": 8, "y1": 8}},
        ),
        (
            f"{BASE}/tiles/sample-height",
            {
                "manifest": manifest,
                "base_dir": "/tmp",
                "x_m": 0.5,
                "y_m": 0.5,
                "height_params": DECODE,
            },
        ),
        (f"{BASE}/tiles/list", {"manifest": manifest}),
    ]
    for url, payload in calls:
        resp = client.post(url, json=payload)
        assert resp.status_code == 503, url
        detail = resp.json()["detail"]
        assert "disabled" in detail["error"].lower()
        assert detail["details"]["flag"] == "GAME_MECHANICS_TILE_STREAM_ENABLED"


def test_tile_sample_height_traversal_base_dir_400_field(client, tmp_path, monkeypatch):
    # The owning tile's manifest path escapes base_dir ("../..."): the
    # service-side guard must refuse BEFORE reading, even though a
    # perfectly valid payload sits at the escaped location.
    manifest = _manifest(path_overrides={(0, 0): "../tile_000_000.r16"})
    _bake_dir, tiles_dir, _ = _make_bake(tmp_path, monkeypatch, manifest=manifest)
    (tmp_path / "tile_000_000.r16").write_bytes(_tile_bytes(0, 0))
    resp = client.post(
        f"{BASE}/tiles/sample-height",
        json={
            "manifest": manifest,
            "base_dir": str(tiles_dir),
            "x_m": 0.5,
            "y_m": 0.5,
            "height_params": DECODE,
        },
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "base_dir"
    assert detail["details"]["path"] == "../tile_000_000.r16"


def test_tiles_action_routes_not_captured_as_bake_id(client, tmp_path, monkeypatch):
    """Literal POST actions are never captured as ``bake_id`` (TF-21p).

    The TF-21g param routes are 3-segment GET-only
    (``/tiles/{bake_id}/manifest``); the facade actions are 2-segment
    POST. If ``coverage`` were captured as a bake_id, the POSTs below
    could not return facade dicts -- and the 3-segment GET form must
    still resolve ``bake_id`` through the TF-21g handler.
    """
    _bake_dir, tiles_dir, manifest = _make_bake(tmp_path, monkeypatch)

    resp = client.post(
        f"{BASE}/tiles/coverage",
        json={"manifest": manifest, "viewport": {"x0": 0, "y0": 0, "x1": 8, "y1": 8}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["tiles_needed"] == 4
    assert "schema" not in body  # facade dict, not a served bake manifest

    resp = client.post(f"{BASE}/tiles/list", json={"manifest": manifest})
    assert resp.status_code == 200
    assert resp.json()["tiles"]

    resp = client.post(
        f"{BASE}/tiles/sample-height",
        json={
            "manifest": manifest,
            "base_dir": str(tiles_dir),
            "x_m": 0.5,
            "y_m": 0.5,
            "height_params": DECODE,
        },
    )
    assert resp.status_code == 200
    assert resp.json()["reason"] == "ok"

    # The 3-segment GET form still owns bake_id resolution: there is no
    # bake named "coverage" under the tmp bakes root, so TF-21g answers
    # its typed 404 naming bake_id="coverage" (not the facade routes).
    resp = client.get(f"{BASE}/tiles/coverage/manifest")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "bake_id"
    assert detail["details"]["bake_id"] == "coverage"

    # And a real bake id still serves its manifest via TF-21g.
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/manifest")
    assert resp.status_code == 200
    assert resp.json()["schema"] == "terraforge.tiled-bake/v1"


def test_tile_stream_routes_registered_exactly_once(app):
    from fastapi.routing import APIRoute

    found = [
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"})
        if route.path
        in {
            "/api/v1/game-engine/terraforge/tiles/coverage",
            "/api/v1/game-engine/terraforge/tiles/sample-height",
            "/api/v1/game-engine/terraforge/tiles/list",
        }
    ]
    assert sorted(found) == [
        ("POST", "/api/v1/game-engine/terraforge/tiles/coverage"),
        ("POST", "/api/v1/game-engine/terraforge/tiles/list"),
        ("POST", "/api/v1/game-engine/terraforge/tiles/sample-height"),
    ]
