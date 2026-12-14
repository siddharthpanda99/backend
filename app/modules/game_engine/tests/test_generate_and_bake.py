"""TF-3D-02 generate-and-bake composite route tests.

Covers ``POST /generate/world-and-bake`` (router-local additive section
at the END of ``terraforge_router.py``): stubbed-bake forwarding/flag/
cap units plus ONE real small bake (points=900, tile res 64), all bake
output confined to a pytest ``tmp_path`` ``GENERATED_CONTENT`` root via
the existing monkeypatch seams (the ``/dag/bake`` + TF-21g pattern —
never the real ``GENERATED_CONTENT``; disk is ~100% full). Flag-on
comes from the shared conftest autouse fixture (staging chain
GAME_ENGINE_ENABLED -> TERRAFORGE_ENABLED -> TERRAFORGE_TILED_BAKE).
"""

from __future__ import annotations

import json
from pathlib import Path

BASE = "/api/v1/game-engine/terraforge"

_SMALL_EXTENT = {
    "x_min_m": 0.0,
    "y_min_m": 0.0,
    "x_max_m": 256.0,
    "y_max_m": 256.0,
    "meters_per_pixel": 1.0,
    "tile_resolution": 64,
    "halo_pixels": 8,
}


def _fake_world():
    from common_lib.modules.game_engine.terraforge.schemas import (
        Burg,
        SemanticWorld,
        StateSpec,
        VoronoiCell,
    )

    return SemanticWorld(
        seed="7",
        cells=[
            VoronoiCell(id=1, x=0.5, y=0.5, elevation=0.5),
            VoronoiCell(id=2, x=0.25, y=0.25, elevation=0.2),
        ],
        states=[StateSpec(id=1, name="Fake State")],
        burgs=[Burg(id=1, name="Fake Burg", cell_id=1)],
    )


class _FakeReport:
    status = "complete"
    tile_count = 16
    completed_count = 16
    world_hash = "fake-world-hash"
    seams_ok = True

    def to_dict(self):
        return {
            "status": self.status,
            "tiles": [],
            "seams": [],
            "seams_ok": self.seams_ok,
            "seam_max_delta": 0.0,
            "world_hash": self.world_hash,
            "manifest_path": "",
            "dag_hash": "fake-dag",
            "head_hash": "fake-head",
            "width_px": 256,
            "height_px": 256,
            "tile_count": self.tile_count,
            "completed_count": self.completed_count,
            "output_node": None,
            "output_port": None,
            "heightmap": None,
        }


def _install_stubs(monkeypatch, *, bake_status="complete"):
    """Monkeypatch the ``_service`` / ``_bake_service`` factories; record calls."""
    from app.modules.game_engine.routes import terraforge_router as tf_router

    calls: dict = {}

    class _FakeGenerateService:
        def generate_semantic_world(self, **kwargs):
            calls["generate_kwargs"] = kwargs
            return _fake_world()

    class _FakeBakeService:
        def bake(self, dag, **kwargs):
            calls["bake_dag"] = dag
            calls["bake_kwargs"] = kwargs
            report = _FakeReport()
            report.status = bake_status
            return report

    monkeypatch.setattr(tf_router, "_service", lambda: _FakeGenerateService())
    monkeypatch.setattr(tf_router, "_bake_service", lambda: _FakeBakeService())
    return calls


def test_world_and_bake_stubbed_forwards_and_metadata(client, tmp_path, monkeypatch):
    from app.modules.game_engine.routes import terraforge_router as tf_router

    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)
    calls = _install_stubs(monkeypatch)

    resp = client.post(
        f"{BASE}/generate/world-and-bake",
        json={
            "seed": 7,
            "points": 900,
            "sea_level_m": 0.25,
            "world_size_m": [256.0, 256.0],
            "extent": _SMALL_EXTENT,
            "tile_res": 64,
            "halo": 8,
            "bake_id": "composite-stub-900",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()

    # Generate step: existing service path, knobs forwarded (sea_level_m rename).
    gen_kwargs = calls["generate_kwargs"]
    assert gen_kwargs["seed"] == 7
    assert gen_kwargs["points"] == 900
    assert gen_kwargs["sea_level"] == 0.25
    assert gen_kwargs["world_size_m"] == (256.0, 256.0)

    # Bake step: existing machinery entry, default azgaar_bridge DAG,
    # generated world, effective extent + tile_res/halo overrides,
    # out_dir derived exactly as the bake route (bake_id under tmp root).
    bake_kwargs = calls["bake_kwargs"]
    assert calls["bake_dag"].nodes[0].device_type == "azgaar_bridge"
    assert bake_kwargs["world"].seed == "7"
    assert bake_kwargs["tile_res"] == 64
    assert bake_kwargs["halo"] == 8
    assert bake_kwargs["extent"].tile_resolution == 64
    assert bake_kwargs["out_dir"] == (
        generated / "terraforge_bakes" / "composite-stub-900"
    )

    # Response metadata for the walkthrough handoff.
    assert body["status"] == "ok"
    assert body["seed"] == "7"
    assert body["points"] == 2  # actual cells of the fake world
    assert body["states_count"] == 1
    assert body["burgs_count"] == 1
    assert body["bake_id"] == "composite-stub-900"
    assert (
        body["manifest_relpath"] == "terraforge_bakes/composite-stub-900/manifest.json"
    )
    assert body["tile_count"] == 16
    assert body["world_hash"] == "fake-world-hash"
    assert body["bake_ms"] >= 0.0


def test_world_and_bake_world_form_stubbed(client, tmp_path, monkeypatch):
    from app.modules.game_engine.routes import terraforge_router as tf_router

    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)
    calls = _install_stubs(monkeypatch)

    resp = client.post(
        f"{BASE}/generate/world-and-bake",
        json={
            "world": _fake_world().model_dump(mode="json"),
            "extent": _SMALL_EXTENT,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert "generate_kwargs" not in calls  # world supplied: no generation
    assert calls["bake_kwargs"]["world"].seed == "7"
    # Default derivation from the world itself (seed / actual cell count).
    assert body["bake_id"] == "seed7_points2"
    assert body["manifest_relpath"] == "terraforge_bakes/seed7_points2/manifest.json"


def test_world_and_bake_flag_off_503(client, monkeypatch):
    _install_stubs(monkeypatch)
    monkeypatch.setenv("TERRAFORGE_TILED_BAKE", "0")
    resp = client.post(
        f"{BASE}/generate/world-and-bake",
        json={"seed": 7, "points": 300, "extent": _SMALL_EXTENT},
    )
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


def test_world_and_bake_points_cap_400_typed(client, monkeypatch):
    calls = _install_stubs(monkeypatch)
    resp = client.post(
        f"{BASE}/generate/world-and-bake",
        json={"seed": 1, "points": 10001, "extent": _SMALL_EXTENT},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "points"
    assert detail["details"]["requested"] == 10001
    assert detail["details"]["maximum"] == 10000
    assert "generate_kwargs" not in calls  # refused before generation


def test_world_and_bake_incomplete_bake_503_no_partial_success(
    client, tmp_path, monkeypatch
):
    from app.modules.game_engine.routes import terraforge_router as tf_router

    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)
    _install_stubs(monkeypatch, bake_status="cancelled")

    resp = client.post(
        f"{BASE}/generate/world-and-bake",
        json={"seed": 7, "points": 300, "extent": _SMALL_EXTENT},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "bake"
    assert detail["details"]["reason"] == "cancelled"


def test_world_and_bake_real_small_bake(client, tmp_path, monkeypatch, capsys):
    """ONE real bake: points=900, tile res 64, tmp bake root only."""
    from app.modules.game_engine.routes import terraforge_router as tf_router

    generated = tmp_path / "generated_content"
    monkeypatch.setattr(tf_router, "GENERATED_CONTENT", generated)

    resp = client.post(
        f"{BASE}/generate/world-and-bake",
        json={
            "seed": 7,
            "points": 900,
            "world_size_m": [256.0, 256.0],
            "extent": _SMALL_EXTENT,
            "tile_res": 64,
            "halo": 8,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    print(f"TF-3D-02 real bake_ms={body['bake_ms']:.1f} tiles={body['tile_count']}")

    # Default bake-route derivation: seed<seed>_points<points>.
    assert body["bake_id"] == "seed7_points900"
    assert body["manifest_relpath"] == "terraforge_bakes/seed7_points900/manifest.json"
    assert body["points"] > 0
    assert body["bake_ms"] > 0.0

    out_dir = generated / "terraforge_bakes" / "seed7_points900"
    assert out_dir.name == body["bake_id"]
    manifest_path = out_dir / "manifest.json"
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert isinstance(manifest.get("tiles"), list) and manifest["tiles"]
    assert body["tile_count"] == len(manifest["tiles"])
    for tile in manifest["tiles"]:
        tile_name = tile.get("path") or ""
        assert tile_name, tile
        assert (out_dir / "tiles" / Path(tile_name).name).is_file(), tile_name

    # The existing TF-21g serving route finds the bake unchanged.
    served = client.get(f"{BASE}/tiles/{body['bake_id']}/manifest")
    assert served.status_code == 200, served.text
    assert len(served.json()["tiles"]) == body["tile_count"]
    print(f"TF-3D-02 real bake captured: {capsys.readouterr().out.strip()}")
