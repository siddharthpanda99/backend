"""TF-GENQ-02a: backend full-world points defaults chain (10000).

Covers the three owned defaults/cap:
- ``GenerateWorldFullRequest.points`` default 800 -> 10000 (schemas.py)
- ``TerraForgeService.generate_semantic_world`` default 800 -> 10000
  (service.py; literal, matching surrounding service defaults)
- ``POST /generate/world`` HTTP cap 2500 -> 10000
  (``GENERATE_WORLD_HTTP_POINTS_MAX`` in schemas.py, enforced in
  ``terraforge_router.py``)

``WORLD_POINTS_HTTP_MAX`` (2500) is deliberately unchanged: it remains
the service-level cap for the @node export / SSOT fresh-world
surfaces, which are out of scope for this slice.

The 10000-point router tests stub the service seam (the established
``_service`` monkeypatch pattern) so the suite stays fast: a real
10000-cell pipeline run measured ~24 s (see tracker TF-GENQ-02a) and
is proven at pipeline level by TF-GENQ-01. These tests prove the
router validation accepts/forwards 10000 (and back-compat 900) and
rejects 10001 with the typed cap error before any service call.
"""

from __future__ import annotations

import inspect

import pytest

from app.modules.game_engine.routes import terraforge_router

from common_lib.modules.game_engine.terraforge.schemas import (
    GENERATE_WORLD_HTTP_POINTS_MAX,
    WORLD_POINTS_HTTP_MAX,
    GenerateWorldFullRequest,
)
from common_lib.modules.game_engine.terraforge.service import TerraForgeService
from common_lib.modules.game_engine.terraforge.two_d.pipeline import (
    build_semantic_world,
)

BASE = "/api/v1/game-engine/terraforge"


def test_schema_default_points_is_10000() -> None:
    assert GenerateWorldFullRequest().points == 10000
    assert GenerateWorldFullRequest.model_fields["points"].default == 10000


def test_service_default_points_is_10000() -> None:
    params = inspect.signature(TerraForgeService.generate_semantic_world).parameters
    assert params["points"].default == 10000


def test_pipeline_default_points_is_10000() -> None:
    # Read-only alignment check: TF-GENQ-01 raised the pipeline default;
    # this slice must not need (or make) a pipeline edit.
    params = inspect.signature(build_semantic_world).parameters
    assert params["points"].default == 10000


def test_generate_world_cap_10000_export_cap_unchanged() -> None:
    assert GENERATE_WORLD_HTTP_POINTS_MAX == 10000
    # Deliberate non-spill: export/SSOT service cap stays 2500.
    assert WORLD_POINTS_HTTP_MAX == 2500


@pytest.mark.parametrize("points", [900, 10000])
def test_request_model_accepts_900_and_10000(points: int) -> None:
    # 900 is the pre-raise UI default (back-compat); 10000 is the new cap.
    assert GenerateWorldFullRequest(points=points).points == points


@pytest.fixture()
def _tiny_world():
    return build_semantic_world(seed=42, points=300)


@pytest.mark.parametrize("points", [900, 10000])
def test_router_accepts_and_forwards_points(client, monkeypatch, _tiny_world, points):
    captured: dict[str, object] = {}

    class _StubService:
        def generate_semantic_world(self, **kwargs):
            captured.update(kwargs)
            return _tiny_world

    monkeypatch.setattr(terraforge_router, "_service", lambda: _StubService())

    resp = client.post(f"{BASE}/generate/world", json={"seed": 42, "points": points})

    assert resp.status_code == 200
    assert captured["points"] == points
    assert len(resp.json()["cells"]) == 300


def test_router_rejects_points_10001_typed(client) -> None:
    resp = client.post(f"{BASE}/generate/world", json={"seed": 1, "points": 10001})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "points"
    assert detail["details"]["requested"] == 10001
    assert detail["details"]["maximum"] == 10000


def test_preview_path_unchanged(client) -> None:
    # Preview (POST /generate, <=256px raster) is untouched by this slice.
    resp = client.post(
        f"{BASE}/generate",
        json={"seed": 1, "num_cells": 100, "preview_res": 32},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["width"] == 32 and body["height"] == 32
    assert len(body["preview"]) == 32 * 32
    assert body["cell_count"] == 100

    resp = client.post(f"{BASE}/generate", json={"seed": 1, "preview_res": 257})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "preview_res"
    assert detail["details"]["maximum"] == 256
