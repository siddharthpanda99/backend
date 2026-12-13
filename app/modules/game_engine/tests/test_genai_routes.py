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


@pytest.fixture()
def capturing_genai_service(tmp_path, monkeypatch, genai_png):
    """Fake engine capturing kwargs (mode/image/mask/strength asserts)."""
    import app.modules.game_engine.routes.terraforge_router as router_mod
    from common_lib.modules.game_engine.terraforge.genai_layout import (
        GenAILayoutService,
    )

    captured: dict = {}

    def fake_image_gen(**kwargs):
        captured.update(kwargs)
        return {
            "ok": True,
            "output": genai_png,
            "engine": "fake",
            "model": "fake-1",
            "mode": kwargs.get("mode"),
        }

    svc = GenAILayoutService(image_generation_fn=fake_image_gen, path_root=tmp_path)
    monkeypatch.setattr(router_mod, "_genai_service", lambda: svc)
    return captured


def test_layout_i2i_200_captured_kwargs(client, capturing_genai_service, genai_png):
    resp = client.post(
        f"{BASE}/genai/layout",
        json={
            "prompt": "x",
            "mode": "i2i",
            "reference_image_path": genai_png,
            "strength": 0.4,
            "width": 64,
            "height": 64,
        },
    )
    assert resp.status_code == 200
    assert capturing_genai_service["mode"] == "i2i"
    assert capturing_genai_service["image"] == genai_png
    assert capturing_genai_service["strength"] == pytest.approx(0.4)
    body = resp.json()
    assert body["mode_used"] == "i2i"
    assert body["reference_image_path"] == genai_png
    assert body["mask_path"] is None


def test_layout_i2i_missing_reference_400(client, capturing_genai_service):
    resp = client.post(
        f"{BASE}/genai/layout",
        json={"prompt": "x", "mode": "i2i", "width": 64, "height": 64},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "reference_image_path"
    assert capturing_genai_service == {}


def test_layout_i2i_traversal_400(client, capturing_genai_service):
    resp = client.post(
        f"{BASE}/genai/layout",
        json={
            "prompt": "x",
            "mode": "i2i",
            "reference_image_path": "../outside.png",
            "width": 64,
            "height": 64,
        },
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "image_path"


def test_layout_inpaint_200_captured_kwargs(
    client, capturing_genai_service, genai_png, tmp_path
):
    mask_png = _write_png(tmp_path / "mask.png")
    resp = client.post(
        f"{BASE}/genai/layout",
        json={
            "prompt": "x",
            "mode": "inpaint",
            "reference_image_path": genai_png,
            "mask_path": mask_png,
            "width": 64,
            "height": 64,
        },
    )
    assert resp.status_code == 200
    assert capturing_genai_service["mode"] == "inpaint"
    assert capturing_genai_service["image"] == genai_png
    assert capturing_genai_service["mask"] == mask_png
    body = resp.json()
    assert body["mode_used"] == "inpaint"
    assert body["mask_path"] == mask_png


def test_layout_inpaint_missing_mask_400(client, capturing_genai_service, genai_png):
    resp = client.post(
        f"{BASE}/genai/layout",
        json={
            "prompt": "x",
            "mode": "inpaint",
            "reference_image_path": genai_png,
            "width": 64,
            "height": 64,
        },
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "mask_path"
    assert capturing_genai_service == {}


def test_layout_inpaint_traversal_mask_400(client, capturing_genai_service, genai_png):
    resp = client.post(
        f"{BASE}/genai/layout",
        json={
            "prompt": "x",
            "mode": "inpaint",
            "reference_image_path": genai_png,
            "mask_path": "../outside.png",
            "width": 64,
            "height": 64,
        },
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "image_path"


def test_layout_unknown_mode_400(client, capturing_genai_service):
    resp = client.post(
        f"{BASE}/genai/layout",
        json={"prompt": "x", "mode": "outpaint", "width": 64, "height": 64},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "mode"
    assert capturing_genai_service == {}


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


# ----------------------------------------------------------------------
# Engine failure mapping (live-500 fix): raw ImportError/RuntimeError from
# the image engine must map to typed 503, not leak as an untyped 500.
# GenAIBackendUnavailableError (raised by GenAILayoutService) is already
# mapped to 503 by _http_error; no router change needed.
# ----------------------------------------------------------------------


def _install_failing_service(tmp_path, monkeypatch, exc):
    import app.modules.game_engine.routes.terraforge_router as router_mod
    from common_lib.modules.game_engine.terraforge.genai_layout import (
        GenAILayoutService,
    )

    def failing_image_gen(**kwargs):
        raise exc

    svc = GenAILayoutService(image_generation_fn=failing_image_gen, path_root=tmp_path)
    monkeypatch.setattr(router_mod, "_genai_service", lambda: svc)
    return svc


def test_layout_engine_import_error_503(client, tmp_path, monkeypatch):
    _install_failing_service(
        tmp_path,
        monkeypatch,
        ImportError("cannot import name 'ZImagePipeline' from 'diffusers'"),
    )
    resp = client.post(
        f"{BASE}/genai/layout",
        json={"prompt": "test continent", "strict": False},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "unavailable" in detail["error"].lower()
    assert detail["details"]["engine"] == "zimage"
    assert detail["details"]["error_type"] == "ImportError"
    assert "ZImagePipeline" in detail["details"]["cause"]


def test_layout_engine_runtime_error_503(client, tmp_path, monkeypatch):
    _install_failing_service(tmp_path, monkeypatch, RuntimeError("CUDA out of memory"))
    resp = client.post(
        f"{BASE}/genai/layout",
        json={"prompt": "test continent", "strict": False},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "unavailable" in detail["error"].lower()
    assert detail["details"]["engine"] == "zimage"
    assert detail["details"]["error_type"] == "RuntimeError"
    assert "CUDA out of memory" in detail["details"]["cause"]
