"""TerraForge GenAI thin-route tests (ADR-0014 Stage 0, impl-1).

Minimal app + real service paths; the image-generation seam is faked
by injecting a callable into the service the router constructs
(monkeypatching the router's ``_genai_service`` factory). No GPU.
"""

from __future__ import annotations

import numpy as np
import pytest
from PIL import Image

BASE = "/api/v1/game-engine/terraforge"

FOREST = (62, 124, 58)  # #3E7C3A
WATER = (46, 111, 183)  # #2E6FB7
MOUNTAIN = (138, 141, 147)  # #8A8D93


def _fixture_array() -> np.ndarray:
    arr = np.zeros((64, 64, 3), dtype=np.uint8)
    arr[:, :32] = FOREST
    arr[:32, 32:] = WATER
    arr[32:, 32:] = MOUNTAIN
    return arr


def _write_png(path) -> str:
    Image.fromarray(_fixture_array()).save(str(path))
    return str(path)


@pytest.fixture()
def genai_png(tmp_path):
    return _write_png(tmp_path / "layout.png")


@pytest.fixture()
def fake_genai_service(tmp_path, monkeypatch, genai_png):
    import app.modules.game_engine.routes.terraforge_router as router_mod
    from common_lib.modules.game_engine.terraforge.genai_layout import (
        GenAILayoutService,
    )

    def fake_image_gen(**kwargs):
        return {"ok": True, "output": genai_png, "engine": "fake", "model": "fake-1"}

    svc = GenAILayoutService(image_generation_fn=fake_image_gen, path_root=tmp_path)
    monkeypatch.setattr(router_mod, "_genai_service", lambda: svc)
    return svc


@pytest.fixture()
def plain_genai_service(tmp_path, monkeypatch):
    import app.modules.game_engine.routes.terraforge_router as router_mod
    from common_lib.modules.game_engine.terraforge.genai_layout import (
        GenAILayoutService,
    )

    svc = GenAILayoutService(image_generation_fn=None, path_root=tmp_path)
    monkeypatch.setattr(router_mod, "_genai_service", lambda: svc)
    return svc


def test_segment_200(client, plain_genai_service, genai_png):
    resp = client.post(f"{BASE}/genai/segment", json={"image_path": genai_png})
    assert resp.status_code == 200
    body = resp.json()
    assert body["passed_gate"] is True
    assert body["coverage_pct"] == pytest.approx(100.0)
    kinds = {z["kind"] for z in body["zones"]}
    assert kinds == {"forest", "water", "mountain"}


def test_segment_traversal_400(client, plain_genai_service):
    resp = client.post(f"{BASE}/genai/segment", json={"image_path": "../outside.png"})
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "image_path"


def test_layout_200_with_fake_engine(client, fake_genai_service):
    resp = client.post(
        f"{BASE}/genai/layout",
        json={"prompt": "a lake by a forest", "seed": 3, "width": 64, "height": 64},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["schema_version"] == "ai-distribution/v1"
    assert body["passed_gate"] is True
    assert body["provenance"]["seed"] == 3
    assert "watchtower" in {lm["type"] for lm in body["landmarks"]}


def test_layout_size_cap_400(client, fake_genai_service):
    resp = client.post(
        f"{BASE}/genai/layout", json={"prompt": "x", "width": 2048, "height": 64}
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "width"
    assert detail["details"]["maximum"] == 1024


def test_layout_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_GENAI_ENABLED", "0")
    resp = client.post(
        f"{BASE}/genai/layout", json={"prompt": "x", "width": 64, "height": 64}
    )
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


def test_propose_landmarks_200(client, plain_genai_service):
    resp = client.post(
        f"{BASE}/genai/propose-landmarks",
        json={
            "zones": [
                {
                    "id": "zone-mountain",
                    "kind": "mountain",
                    "area_pct": 40.0,
                    "centroid": [0.8, 0.2],
                },
                {
                    "id": "zone-forest",
                    "kind": "forest",
                    "area_pct": 10.0,
                    "centroid": [0.2, 0.8],
                },
            ]
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] == 2
    assert body["landmarks"][0]["type"] == "watchtower"
    assert body["landmarks"][0]["zone_id"] == "zone-mountain"
