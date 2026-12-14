"""Tile-serving route tests (TF-21g): bake manifest + tile bytes.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Fixture bakes are written under a
tmp ``GENERATED_CONTENT`` root injected by monkeypatching the
terraforge_router module global (the ``/dag/bake`` seam), in the real
TF-21c layout: ``<bake_id>/manifest.json`` at the bake root and tile
payloads under ``<bake_id>/tiles/<basename>``. Flag-on comes from the
conftest autouse fixture (staging defaults chain GAME_ENGINE_ENABLED
-> TERRAFORGE_ENABLED -> TERRAFORGE_TILED_BAKE).
"""

from __future__ import annotations

import json
from pathlib import Path

BASE = "/api/v1/game-engine/terraforge"
BAKE_ID = "seed42_points800"
R16_NAME = "tile_000_000.r16"
R16_BYTES = b"\x00\x00\xff\xff\x01\x02\x03\x04"
NPY_NAME = "tile_000_000.npy"
NPY_BYTES = b"\x93NUMPY\x01\x00<fake-npy-payload>"


def _manifest() -> dict:
    return {
        "schema": "terraforge/tiled-bake/v1",
        "status": "complete",
        "extent": {
            "x_min_m": 0.0,
            "y_min_m": 0.0,
            "x_max_m": 512.0,
            "y_max_m": 512.0,
            "meters_per_pixel": 1.0,
            "tile_resolution": 256,
            "halo_pixels": 16,
        },
        "width_px": 512,
        "height_px": 512,
        "tile_resolution": 256,
        "halo_pixels": 16,
        "tile_count": 1,
        "completed_count": 1,
        "tiles": [
            {
                "index": 0,
                "tx": 0,
                "ty": 0,
                "x": 0,
                "y": 0,
                "width": 2,
                "height": 2,
                "path": NPY_NAME,
                "r16": {"path": R16_NAME, "width": 2, "height": 2},
                "state": "complete",
            }
        ],
    }


def _make_bake(
    tmp_path, monkeypatch, bake_id: str = BAKE_ID, manifest: dict | None = None
) -> Path:
    from app.modules.game_engine.routes import terraforge_router as tf_router

    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)
    bake_dir = generated / "terraforge_bakes" / bake_id
    tiles_dir = bake_dir / "tiles"
    tiles_dir.mkdir(parents=True)
    (bake_dir / "manifest.json").write_text(
        json.dumps(_manifest() if manifest is None else manifest), encoding="utf-8"
    )
    (tiles_dir / R16_NAME).write_bytes(R16_BYTES)
    (tiles_dir / NPY_NAME).write_bytes(NPY_BYTES)
    return bake_dir


def test_tile_manifest_200_known_bake_id(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/manifest")
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema"] == "terraforge/tiled-bake/v1"
    assert body["status"] == "complete"
    assert body["tiles"][0]["r16"]["path"] == R16_NAME


def test_tile_manifest_geometry_none_tolerated(client, tmp_path, monkeypatch):
    # BakeReport-shaped manifest: no extent/metre geometry. Per TF-21b
    # TileManifestIndex construction tolerates world_extent_m=None.
    manifest = {"status": "complete", "tiles": [{"tx": 0, "ty": 0, "path": NPY_NAME}]}
    _make_bake(tmp_path, monkeypatch, manifest=manifest)
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/manifest")
    assert resp.status_code == 200
    assert resp.json() == manifest


def test_tile_bytes_200_exact_content(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/{R16_NAME}")
    assert resp.status_code == 200
    assert resp.content == R16_BYTES
    assert resp.headers["content-type"] == "application/octet-stream"


def test_tile_npy_bytes_200_octet_stream(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/{NPY_NAME}")
    assert resp.status_code == 200
    assert resp.content == NPY_BYTES
    assert resp.headers["content-type"] == "application/octet-stream"


def test_tile_bake_id_traversal_400(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    # Traversal forms that reach the handler as ONE path segment and hit
    # the router guard: backslash traversal ("..\\secret") and
    # percent-encoded dots ("%2E%2E"). The forward-slash form ("../x")
    # never reaches the guard -- the transport decodes %2F before
    # routing, so it splits into extra segments and framework-404s,
    # serving nothing (verified by probe, TF-21g tracker entry).
    resp = client.get(f"{BASE}/tiles/..%5Csecret/manifest")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "bake_id"
    resp = client.get(f"{BASE}/tiles/%2E%2E/manifest")
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "bake_id"


def test_tile_filename_traversal_400(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    # Same segment-surviving traversal form as the bake_id test above.
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/..%5Csecret.r16")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "filename"


def test_tile_missing_bake_404(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    resp = client.get(f"{BASE}/tiles/seed999_points1/manifest")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "bake_id"
    assert detail["details"]["bake_id"] == "seed999_points1"


def test_tile_missing_manifest_404(client, tmp_path, monkeypatch):
    bake_dir = _make_bake(tmp_path, monkeypatch)
    (bake_dir / "manifest.json").unlink()
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/manifest")
    assert resp.status_code == 404
    assert resp.json()["detail"]["details"]["field"] == "manifest"


def test_tile_missing_tile_404(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/tile_999_999.r16")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "filename"
    assert detail["details"]["filename"] == "tile_999_999.r16"


def test_tile_manifest_invalid_json_500(client, tmp_path, monkeypatch):
    bake_dir = _make_bake(tmp_path, monkeypatch)
    (bake_dir / "manifest.json").write_text("{not json", encoding="utf-8")
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/manifest")
    assert resp.status_code == 500
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "manifest"
    assert detail["details"]["error"] == "JSONDecodeError"


def test_tile_manifest_structurally_invalid_400(client, tmp_path, monkeypatch):
    # Parses as JSON but TileManifestIndex rejects tiles-not-a-list:
    # foundation InvalidArgumentError preserved -> 400 via _http_error.
    _make_bake(tmp_path, monkeypatch, manifest={"tiles": "oops"})
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/manifest")
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "tiles"


def test_tile_routes_flag_off_503(client, tmp_path, monkeypatch):
    _make_bake(tmp_path, monkeypatch)
    monkeypatch.setenv("TERRAFORGE_TILED_BAKE", "0")
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/manifest")
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()
    resp = client.get(f"{BASE}/tiles/{BAKE_ID}/{R16_NAME}")
    assert resp.status_code == 503


def test_tile_routes_registered_exactly_once(app):
    from fastapi.routing import APIRoute

    found = [
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"})
        if "/tiles/{bake_id}/" in route.path
    ]
    assert sorted(found) == [
        ("GET", "/api/v1/game-engine/terraforge/tiles/{bake_id}/manifest"),
        ("GET", "/api/v1/game-engine/terraforge/tiles/{bake_id}/{filename}"),
    ]
