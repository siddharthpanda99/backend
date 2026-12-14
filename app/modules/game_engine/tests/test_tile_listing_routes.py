"""Bake-listing route tests (TF-21i): ``GET /tiles`` manifest summaries.

Uses the shared conftest ``client`` (terraforge router mounted at
``/api/v1/game-engine/terraforge``). Fixture bakes are written under a
tmp ``GENERATED_CONTENT`` root injected by monkeypatching the
terraforge_router module global (the TF-21g seam). Flag-on comes from
the conftest autouse fixture (staging defaults chain
GAME_ENGINE_ENABLED -> TERRAFORGE_ENABLED -> TERRAFORGE_TILED_BAKE).
"""

from __future__ import annotations

import json
from pathlib import Path

BASE = "/api/v1/game-engine/terraforge"


def _bakes_root(tmp_path, monkeypatch) -> Path:
    from app.modules.game_engine.routes import terraforge_router as tf_router

    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)
    return generated / "terraforge_bakes"


def _write_manifest(bake_dir: Path, manifest: dict) -> None:
    bake_dir.mkdir(parents=True, exist_ok=True)
    (bake_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")


def test_tile_listing_three_bakes_exact_shape(client, tmp_path, monkeypatch):
    root = _bakes_root(tmp_path, monkeypatch)
    # Created out of order on purpose: the listing is sorted by bake_id.
    # c_missing: directory with no manifest.json at all.
    (root / "c_missing").mkdir(parents=True)
    # b_corrupt: manifest.json present but invalid JSON. One corrupt
    # bake must never 500 the whole listing.
    corrupt_dir = root / "b_corrupt"
    corrupt_dir.mkdir(parents=True)
    (corrupt_dir / "manifest.json").write_text("{not json", encoding="utf-8")
    # a_complete: ok manifest, every tile complete/resume-skipped.
    # Top-level counters deliberately disagree with the tiles list:
    # counts are derived from tiles[] AS-READ, not the scalars.
    _write_manifest(
        root / "a_complete",
        {
            "world_hash": "wh-complete",
            "tile_count": 99,
            "completed_count": 99,
            "tiles": [
                {"tx": 0, "ty": 0, "path": "tile_000_000.npy", "state": "complete"},
                {
                    "tx": 1,
                    "ty": 0,
                    "path": "tile_001_000.npy",
                    "state": "resume-skipped",
                },
            ],
        },
    )
    # A stray file in the bakes root is not a bake and is ignored.
    (root / "stray.txt").write_text("not a bake", encoding="utf-8")

    resp = client.get(f"{BASE}/tiles")
    assert resp.status_code == 200
    assert resp.json() == {
        "bakes": [
            {
                "bake_id": "a_complete",
                "complete": True,
                "tile_count": 2,
                "present_count": 2,
                "world_hash": "wh-complete",
                "manifest_ok": True,
                "error": None,
            },
            {
                "bake_id": "b_corrupt",
                "complete": False,
                "tile_count": 0,
                "present_count": 0,
                "world_hash": None,
                "manifest_ok": False,
                "error": "JSONDecodeError",
            },
            {
                "bake_id": "c_missing",
                "complete": False,
                "tile_count": 0,
                "present_count": 0,
                "world_hash": None,
                "manifest_ok": False,
                "error": "missing",
            },
        ]
    }


def test_tile_listing_incomplete_bake_not_complete(client, tmp_path, monkeypatch):
    root = _bakes_root(tmp_path, monkeypatch)
    _write_manifest(
        root / "partial_bake",
        {
            "world_hash": "wh-partial",
            "tiles": [
                {"tx": 0, "ty": 0, "path": "tile_000_000.npy", "state": "complete"},
                {"tx": 1, "ty": 0, "path": "tile_001_000.npy", "state": "pending"},
            ],
        },
    )
    resp = client.get(f"{BASE}/tiles")
    assert resp.status_code == 200
    assert resp.json() == {
        "bakes": [
            {
                "bake_id": "partial_bake",
                "complete": False,
                "tile_count": 2,
                "present_count": 1,
                "world_hash": "wh-partial",
                "manifest_ok": True,
                "error": None,
            }
        ]
    }


def test_tile_listing_missing_and_empty_root(client, tmp_path, monkeypatch):
    root = _bakes_root(tmp_path, monkeypatch)
    # Bakes root does not exist at all: documented 200 empty listing.
    assert not root.exists()
    resp = client.get(f"{BASE}/tiles")
    assert resp.status_code == 200
    assert resp.json() == {"bakes": []}
    # Existing but empty root: same empty listing.
    root.mkdir(parents=True)
    resp = client.get(f"{BASE}/tiles")
    assert resp.status_code == 200
    assert resp.json() == {"bakes": []}


def test_tile_listing_flag_off_503(client, tmp_path, monkeypatch):
    _bakes_root(tmp_path, monkeypatch)
    monkeypatch.setenv("TERRAFORGE_TILED_BAKE", "0")
    resp = client.get(f"{BASE}/tiles")
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


def test_tile_listing_route_registered_exactly_once(app):
    from fastapi.routing import APIRoute

    found = [
        (method, route.path)
        for route in app.routes
        if isinstance(route, APIRoute)
        for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"})
        if route.path == "/api/v1/game-engine/terraforge/tiles"
    ]
    assert found == [("GET", "/api/v1/game-engine/terraforge/tiles")]
