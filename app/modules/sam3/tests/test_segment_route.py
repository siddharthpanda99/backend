"""FU-27: /sam3/segment route -> Sam3SessionService wiring tests.

Proves the former Wave B1 501 HOLD alias now delegates to the common_lib
service and returns the contract shape (layers + background). The service
is mocked at the service boundary (labelled): SAM3 weights ARE present on
disk (resources/ai_models/vision/sam3/checkpoints/
sam3.1_multiplex_fp16.safetensors, 1.7 GB), but real inference needs a
GPU/model build and is not run in this unit test. The validation paths
(text without prompt / interactive without points / missing image) are
exercised against the REAL Sam3SessionService, which raises before any
model load.
"""

from __future__ import annotations

import asyncio

import pytest
from fastapi import HTTPException

import importlib

# `app.modules.sam3.routes` re-exports the APIRouter as `router`, shadowing
# the submodule attribute; import_module returns the actual module.
sam3_router_module = importlib.import_module("app.modules.sam3.routes.router")


def _fake_contract() -> dict:
    return {
        "layers": [
            {
                "id": "scene_1",
                "name": "Object 1",
                "label": "Object 1",
                "kind": "image_object",
                "type": "image_object",
                "bbox": [10.0, 20.0, 110.0, 220.0],
                "bounds": {"x": 10.0, "y": 20.0, "width": 100.0, "height": 200.0},
                "category": "object",
                "confidence": 0.87,
                "image_base64": "data:image/png;base64,AAA",
                "rgba_base64": "data:image/png;base64,AAA",
                "mask_base64": "data:image/png;base64,BBB",
                "is_background": False,
                "provenance": {
                    "method": "sam3_auto_scene_split",
                    "source": "Sam3SessionService.segment_image",
                },
            }
        ],
        "background": {
            "id": "background",
            "name": "Background",
            "label": "Background",
            "kind": "background",
            "type": "background",
            "bbox": [0.0, 0.0, 64.0, 64.0],
            "bounds": {"x": 0.0, "y": 0.0, "width": 64.0, "height": 64.0},
            "category": "background",
            "image_base64": "data:image/png;base64,CCC",
            "rgba_base64": "data:image/png;base64,CCC",
            "mask_base64": "data:image/png;base64,DDD",
            "is_background": True,
            "provenance": {"method": "masked_out_original"},
        },
        "count": 1,
        "original_width": 64,
        "original_height": 64,
        "mode": "auto",
        "session_id": "sess_test123",
    }


class _FakeSam3Service:
    """Service-boundary stub (see module docstring for why)."""

    def segment_image(self, **kwargs):
        return _fake_contract()


def test_segment_route_no_longer_501_and_returns_contract(monkeypatch):
    monkeypatch.setattr(
        sam3_router_module, "get_sam3_service", lambda: _FakeSam3Service()
    )
    req = sam3_router_module.SegmentImageRequest(
        image_base64="data:image/png;base64,AAA", mode="auto", threshold=0.4
    )
    response = asyncio.run(sam3_router_module.sam3_segment(req))
    assert response.status == "success"
    data = response.data
    assert data["count"] == 1
    assert data["original_width"] == 64
    layer = data["layers"][0]
    assert layer["kind"] == "image_object"
    assert layer["label"] == "Object 1"
    assert layer["bbox"] == [10.0, 20.0, 110.0, 220.0]
    assert layer["confidence"] == 0.87
    assert layer["provenance"]["method"] == "sam3_auto_scene_split"
    background = data["background"]
    assert background["kind"] == "background"
    assert background["is_background"] is True
    # No fabricated confidence on the synthesized background.
    assert "confidence" not in background


def test_segment_route_missing_image_is_400(monkeypatch):
    monkeypatch.setattr(
        sam3_router_module, "get_sam3_service", lambda: _FakeSam3Service()
    )
    req = sam3_router_module.SegmentImageRequest(mode="auto")
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(sam3_router_module.sam3_segment(req))
    assert excinfo.value.status_code == 400


def test_segment_route_value_error_maps_to_400(monkeypatch):
    class _RaisingService:
        def segment_image(self, **kwargs):
            raise ValueError(
                "Interactive segmentation mode requires at least one point"
            )

    monkeypatch.setattr(
        sam3_router_module, "get_sam3_service", lambda: _RaisingService()
    )
    req = sam3_router_module.SegmentImageRequest(
        image_base64="data:image/png;base64,AAA", mode="interactive"
    )
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(sam3_router_module.sam3_segment(req))
    assert excinfo.value.status_code == 400


def test_normalize_segment_points_coords_and_labels():
    assert sam3_router_module._normalize_segment_points(
        [[10, 20], [30, 40]], [1, 0]
    ) == [
        {"x": 10, "y": 20, "label": 1},
        {"x": 30, "y": 40, "label": 0},
    ]
    assert sam3_router_module._normalize_segment_points(
        [{"x": 5, "y": 6, "label": 1}]
    ) == [{"x": 5, "y": 6, "label": 1}]
    assert sam3_router_module._normalize_segment_points(None) is None


def test_real_service_validation_raises_before_model_load():
    """Real Sam3SessionService.segment_image input validation (no mocks)."""
    from common_lib.modules.image_processing.sam3.service import Sam3SessionService

    svc = Sam3SessionService()
    with pytest.raises(ValueError, match="image_base64 is required"):
        svc.segment_image(image_base64="")
    with pytest.raises(ValueError, match="requires a non-empty prompt"):
        svc.segment_image(image_base64="data:image/png;base64,AAA", mode="text")
    with pytest.raises(ValueError, match="requires at least one point"):
        svc.segment_image(
            image_base64="data:image/png;base64,AAA", mode="interactive", points=[]
        )


# ---------------------------------------------------------------------------
# FU-28 input normalizer (teardown §11 step 1 + §8): magic-byte PNG/JPEG
# gate, single-frame, <=5000px longest edge, EXIF orientation, RGBA space.
# Fixtures are PIL-synthesized in-test (no files, no weights, no model load:
# the normalizer runs before any segmentation work).
# ---------------------------------------------------------------------------


def _pil_b64(img, fmt="PNG", **save_kwargs) -> str:
    import base64 as _b64mod
    import io as _io

    buf = _io.BytesIO()
    img.save(buf, format=fmt, **save_kwargs)
    mime = "jpeg" if fmt == "JPEG" else "png"
    return f"data:image/{mime};base64,{_b64mod.b64encode(buf.getvalue()).decode()}"


def _raw_b64(raw: bytes, mime: str = "application/octet-stream") -> str:
    import base64 as _b64mod

    return f"data:{mime};base64,{_b64mod.b64encode(raw).decode()}"


def test_normalizer_rejects_non_image_and_unsupported_formats():
    from PIL import Image

    from common_lib.modules.image_processing.sam3.service import (
        UnsupportedImageFormatError,
        normalize_segment_image_input,
    )

    # Non-image payload despite a png-looking data-URL header (magic bytes win).
    with pytest.raises(UnsupportedImageFormatError) as excinfo:
        normalize_segment_image_input(_raw_b64(b"hello, not an image", "image/png"))
    assert excinfo.value.code == "unsupported_image_format"
    assert "PNG or JPEG" in excinfo.value.message

    # GIF: rejected by the PNG/JPEG magic-byte gate (teardown §8).
    gif = _pil_b64(Image.new("RGB", (4, 4), (1, 2, 3)), fmt="GIF")
    with pytest.raises(UnsupportedImageFormatError):
        normalize_segment_image_input(gif)

    # PDF (incl. multi-page): rejected with convert-to-PNG/JPEG guidance.
    with pytest.raises(UnsupportedImageFormatError) as excinfo:
        normalize_segment_image_input(
            _raw_b64(b"%PDF-1.4\n% multi-page fixture\n", "application/pdf")
        )
    assert "PDF" in excinfo.value.message


def test_normalizer_rejects_animated_png_as_multi_frame():
    from PIL import Image

    from common_lib.modules.image_processing.sam3.service import (
        MultiFrameImageError,
        normalize_segment_image_input,
    )

    frame1 = Image.new("RGB", (4, 4), (255, 0, 0))
    frame2 = Image.new("RGB", (4, 4), (0, 255, 0))
    animated = _pil_b64(
        frame1, fmt="PNG", save_all=True, append_images=[frame2], duration=100, loop=0
    )
    with pytest.raises(MultiFrameImageError) as excinfo:
        normalize_segment_image_input(animated)
    assert excinfo.value.code == "multi_frame_image"


def test_normalizer_rejects_oversize_with_typed_limit():
    from PIL import Image

    from common_lib.modules.image_processing.sam3.service import (
        MAX_LONGEST_EDGE_PX,
        ImageTooLargeError,
        normalize_segment_image_input,
    )

    assert MAX_LONGEST_EDGE_PX == 5000  # teardown §8 longest-edge limit
    oversize = _pil_b64(Image.new("RGB", (5001, 2), (0, 0, 0)))
    with pytest.raises(ImageTooLargeError) as excinfo:
        normalize_segment_image_input(oversize)
    assert excinfo.value.code == "image_too_large"
    assert excinfo.value.limit == 5000
    assert "5000" in excinfo.value.message
    assert excinfo.value.to_detail() == {
        "code": "image_too_large",
        "message": excinfo.value.message,
        "limit": 5000,
    }


def test_normalizer_valid_png_and_jpeg_colour_modes_to_rgba():
    from PIL import Image

    from common_lib.modules.image_processing.sam3.service import (
        normalize_segment_image_input,
    )

    # Plain RGB PNG -> RGBA working space, dims/filter metadata recorded.
    normalized, meta = normalize_segment_image_input(
        _pil_b64(Image.new("RGB", (8, 6), (10, 20, 30)))
    )
    assert normalized.startswith("data:image/png;base64,")
    assert meta["source_format"] == "png"
    assert (meta["width"], meta["height"]) == (8, 6)
    assert meta["normalized_mode"] == "RGBA"
    assert meta["orientation_applied"] is False

    # CMYK JPEG -> RGBA (PIL CMYK->RGBA conversion path).
    cmyk_jpeg = _pil_b64(Image.new("CMYK", (5, 5), (0, 128, 255, 0)), fmt="JPEG")
    normalized, meta = normalize_segment_image_input(cmyk_jpeg)
    assert meta["source_format"] == "jpeg"
    assert meta["source_mode"] == "CMYK"
    assert meta["normalized_mode"] == "RGBA"

    # Palette (P) PNG and grey-alpha (LA) PNG -> RGBA.
    for img in (Image.new("P", (3, 3)), Image.new("LA", (3, 3))):
        _, meta = normalize_segment_image_input(_pil_b64(img))
        assert meta["normalized_mode"] == "RGBA"
        assert (meta["width"], meta["height"]) == (3, 3)


def test_normalizer_applies_exif_orientation():
    from PIL import Image

    from common_lib.modules.image_processing.sam3.service import (
        normalize_segment_image_input,
    )

    img = Image.new("RGB", (4, 2), (10, 20, 30))
    exif = Image.Exif()
    exif[274] = 6  # Orientation: rotate 90° CW -> width/height swap
    oriented = _pil_b64(img, fmt="JPEG", exif=exif.tobytes())

    _, meta = normalize_segment_image_input(oriented)
    assert meta["exif_orientation"] == 6
    assert meta["orientation_applied"] is True
    assert (meta["source_width"], meta["source_height"]) == (4, 2)
    assert (meta["width"], meta["height"]) == (2, 4)


def test_real_service_normalizer_rejects_before_model_load():
    """Real segment_image raises the typed FU-28 errors itself (no mocks)."""
    from PIL import Image

    from common_lib.modules.image_processing.sam3.service import (
        ImageTooLargeError,
        Sam3SessionService,
        UnsupportedImageFormatError,
    )

    svc = Sam3SessionService()
    with pytest.raises(UnsupportedImageFormatError):
        svc.segment_image(image_base64=_raw_b64(b"not an image"))
    with pytest.raises(ImageTooLargeError):
        svc.segment_image(image_base64=_pil_b64(Image.new("RGB", (2, 5001))))


def test_segment_route_maps_typed_input_errors_to_structured_400(monkeypatch):
    from common_lib.modules.image_processing.sam3.service import ImageTooLargeError

    class _RaisingService:
        def segment_image(self, **kwargs):
            raise ImageTooLargeError(
                "Image is 5001x2px (longest edge 5001px), which exceeds the "
                "5000px longest-edge limit.",
                limit=5000,
            )

    monkeypatch.setattr(
        sam3_router_module, "get_sam3_service", lambda: _RaisingService()
    )
    req = sam3_router_module.SegmentImageRequest(
        image_base64="data:image/png;base64,AAA", mode="auto"
    )
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(sam3_router_module.sam3_segment(req))
    assert excinfo.value.status_code == 400
    detail = excinfo.value.detail
    assert detail["code"] == "image_too_large"
    assert detail["limit"] == 5000
    assert "5000" in detail["message"]


# ---------------------------------------------------------------------------
# FU-29 visual-understanding enrichment (teardown §11 step 2; R05/R08):
# per-layer category/role/tags from the existing classify/tag actions.
# Boundary honesty: seg_tag_segments is the REAL segmentation_product
# action; seg_classify_segments is faked at the action boundary
# (labelled) because the real one re-runs auto scene split on the SAM3
# model (weights present, but no GPU model build in this unit lane —
# same discipline as FU-27). The IoU matching, sentinel gating, role
# mapping and failure degradation under test are the real service code.
# ---------------------------------------------------------------------------


def _fu29_segments_and_layers():
    import torch

    from common_lib.modules.image_processing.functions.sam3.features.models import (
        Segment,
    )

    def rect(y0, y1, x0, x1):
        mask = torch.zeros(100, 100)
        mask[y0:y1, x0:x1] = 1.0
        return mask

    segments = [
        Segment(
            id="seg_prominent",
            name="Object 1",
            mask=rect(10, 30, 10, 30),
            bbox=[10, 10, 30, 30],
            confidence=0.9,
            category="object",
        ),
        Segment(
            id="seg_unmatched",
            name="Object 2",
            mask=rect(60, 80, 60, 80),
            bbox=[60, 60, 80, 80],
            confidence=0.5,
            category="object",
        ),
        Segment(
            id="seg_backgroundish",
            name="Object 3",
            mask=rect(0, 60, 0, 100),
            bbox=[0, 0, 100, 60],
            confidence=0.9,
            category="object",
        ),
    ]
    layers = [
        {
            "id": s.id,
            "name": s.name,
            "label": s.name,
            "kind": "image_object",
            "type": "image_object",
            "bbox": list(s.bbox),
            "category": "object",
            "confidence": s.confidence,
            "provenance": {"method": "sam3_auto_scene_split", "source": "t"},
        }
        for s in segments
    ]
    return segments, layers


class _FakeSegModClassifyBoundary:
    """Action-boundary fake for seg_classify_segments (see header)."""

    def __init__(self, classified):
        self._classified = classified
        self.calls = 0

    def seg_classify_segments(self, model, image):  # seg_prod signature
        self.calls += 1
        return self._classified


def _fu29_classified_copies():
    from common_lib.modules.image_processing.functions.sam3.features.models import (
        Segment,
    )
    import torch

    def rect(y0, y1, x0, x1):
        mask = torch.zeros(100, 100)
        mask[y0:y1, x0:x1] = 1.0
        return mask

    # Fresh ids (as a re-split produces) with the same masks:
    # prominent (conf>0.8 heuristic), dominant-area background, and a
    # bare-sentinel "object" for the unmatched region's neighbourhood.
    return [
        Segment(
            id="new_1",
            name="Object 1",
            mask=rect(10, 30, 10, 30),
            bbox=[10, 10, 30, 30],
            confidence=0.9,
            category="prominent",
            tags=["high_confidence"],
        ),
        Segment(
            id="new_2",
            name="Object 2",
            mask=rect(0, 60, 0, 100),
            bbox=[0, 0, 100, 60],
            confidence=0.9,
            category="background",
            tags=["large"],
        ),
        Segment(
            id="new_3",
            name="Object 3",
            mask=rect(85, 95, 85, 95),
            bbox=[85, 85, 95, 95],
            confidence=0.4,
            category="object",
        ),
    ]


def test_understanding_enrichment_maps_category_role_tags():
    from types import SimpleNamespace

    from common_lib.modules.image_processing.functions.sam3.segmentation_product import (
        seg_tag_segments as real_seg_tag_segments,
    )
    from common_lib.modules.image_processing.sam3.service import (
        _enrich_layers_with_understanding,
    )

    segments, layers = _fu29_segments_and_layers()
    fake_classify = _FakeSegModClassifyBoundary(_fu29_classified_copies())
    seg_mod = SimpleNamespace(
        seg_classify_segments=fake_classify.seg_classify_segments,
        seg_tag_segments=real_seg_tag_segments,  # REAL action
    )

    _enrich_layers_with_understanding(
        layers, segments, model=None, img_4d=None, seg_mod=seg_mod
    )

    assert fake_classify.calls == 1  # one batched classify call, not per-segment
    by_id = {layer["id"]: layer for layer in layers}

    prominent = by_id["seg_prominent"]
    assert prominent["category"] == "prominent"  # action vocab verbatim
    assert prominent["role"] is None
    assert "prominent" in prominent["tags"]  # real tag action saw the category
    assert "high_quality" in prominent["tags"]

    unmatched = by_id["seg_unmatched"]
    assert unmatched["category"] is None  # no IoU>=0.5 match -> unevidenced
    assert unmatched["role"] is None
    assert "object" not in (unmatched["category"] or "")

    backgroundish = by_id["seg_backgroundish"]
    assert backgroundish["category"] == "background"  # verbatim action vocab
    assert backgroundish["kind"] == "image_object"  # FU-27 kind unchanged
    assert backgroundish["role"] is None  # role follows kind, not category

    # FU-27 fields preserved exactly through enrichment.
    for layer in layers:
        assert layer["kind"] == "image_object"
        assert layer["label"].startswith("Object")
        assert layer["bbox"]
        assert layer["provenance"]["method"] == "sam3_auto_scene_split"
        assert "note" not in layer["provenance"]


def test_understanding_failure_degrades_to_null_with_provenance_note():
    from types import SimpleNamespace

    from common_lib.modules.image_processing.sam3.service import (
        _enrich_layers_with_understanding,
    )

    segments, layers = _fu29_segments_and_layers()

    def _boom(model, image):
        raise RuntimeError("SAM3 model unavailable (boundary fake)")

    seg_mod = SimpleNamespace(
        seg_classify_segments=_boom,
        seg_tag_segments=lambda segs: segs,
    )

    # Must not raise: enrichment is additive, segmentation still succeeds.
    _enrich_layers_with_understanding(
        layers, segments, model=None, img_4d=None, seg_mod=seg_mod
    )

    for layer in layers:
        assert layer["category"] is None
        assert layer["tags"] == []
        assert layer["role"] is None
        assert "enrichment unavailable" in layer["provenance"]["note"]
        assert "RuntimeError" in layer["provenance"]["note"]
        # FU-27 contract untouched by the failure.
        assert layer["kind"] == "image_object"
        assert layer["label"].startswith("Object")
        assert isinstance(layer["confidence"], float)


# ---------------------------------------------------------------------------
# FU-32 background inpainting (teardown §11 step 5; R29): segment_image's
# background is apply_inpainting(original, union_fg_mask) instead of the
# masked-out original. Boundary honesty (labelled per test):
# - SD test: the SD pipeline boundary is FAKED at the service seam
#   (_get_background_inpaint_helpers monkeypatched) — no pipeline load,
#   no download, and NO assertion about SD pixel quality; only that the
#   fake's filled pixels are used, alpha is opaque, and the method is
#   honestly "inpaint_sd".
# - TELEA test: REAL apply_inpainting + REAL cv2 TELEA fallback through
#   the real helpers module; only the SD pipeline *load*
#   (_get_inpaint_pipeline) is faked to raise, which is exactly the
#   helper's own fallback trigger. No weights/download involved.
# - Failure test: the inpainting call itself raises -> masked holes +
#   provenance note, helper never raises (segmentation never blocked).
# In this environment the DreamShaper SD checkpoint is absent, so
# production wiring resolves to the telea path (pipeline_available
# probe returns False without loading/downloading anything).
# ---------------------------------------------------------------------------


def _fu32_textured_fixture():
    import torch

    # 16x16 checkerboard "texture" with a solid-red foreground rect.
    original = torch.zeros(16, 16, 3)
    checker = (torch.arange(16).view(16, 1) + torch.arange(16).view(1, 16)) % 2
    original[..., 0] = checker.float() * 0.9
    original[..., 1] = checker.float() * 0.9
    original[..., 2] = checker.float() * 0.9
    original[4:12, 4:12] = torch.tensor([1.0, 0.0, 0.0])  # foreground rect
    union = torch.zeros(16, 16)
    union[4:12, 4:12] = 1.0
    return original, union


def _fu32_ns(monkeypatch, apply_inpainting, cv2_fallback, pipeline_available):
    from types import SimpleNamespace

    import common_lib.modules.image_processing.sam3.service as svc_mod

    ns = SimpleNamespace(
        apply_inpainting=apply_inpainting,
        cv2_fallback=cv2_fallback,
        has_cv2=lambda: True,
        pipeline_available=pipeline_available,
    )
    monkeypatch.setattr(svc_mod, "_get_background_inpaint_helpers", lambda: ns)
    return ns


def test_background_inpaint_sd_boundary_fake_fills_holes_opaque(monkeypatch):
    """SD boundary FAKED (see header): fake fills mask with green."""
    import torch

    from common_lib.modules.image_processing.sam3.service import (
        _synthesize_background_rgba,
    )

    original, union = _fu32_textured_fixture()
    calls = {}

    def _fake_apply(image, mask, prompt="", negative_prompt="", device=None, **kw):
        calls["prompt"] = prompt
        calls["device"] = device
        out = image.clone()
        out[mask > 0.5] = torch.tensor([0.0, 0.8, 0.0])  # fake SD fill
        return out

    def _fake_fallback(image, mask):
        return image.clone()  # differs from fake SD result -> sd path

    _fu32_ns(monkeypatch, _fake_apply, _fake_fallback, lambda device: True)

    bg_rgba, bg_mask, method, note = _synthesize_background_rgba(
        original, union, seg_mod=object()
    )

    assert method == "inpaint_sd"
    assert "StableDiffusionInpaintPipeline" in note
    assert calls["prompt"]  # helper called with our background prompt
    assert bg_rgba.shape == (1, 16, 16, 4)
    # No transparent holes anywhere; filled region took the fake's pixels.
    assert float(bg_rgba[..., 3].min()) == 1.0
    filled = bg_rgba[0, 4:12, 4:12, :3]
    assert torch.allclose(filled, torch.tensor([0.0, 0.8, 0.0]).expand_as(filled))
    # Outside the mask the original is preserved exactly.
    assert torch.equal(bg_rgba[0, 0, 0, :3], original[0, 0])
    # mask_base64 source (inverse-union bg_mask) preserved unchanged.
    assert float(bg_mask[0, 0]) == 1.0 and float(bg_mask[8, 8]) == 0.0


def test_background_inpaint_telea_real_cv2_path(monkeypatch):
    """REAL cv2 TELEA through REAL apply_inpainting (SD load faked)."""
    import torch

    from common_lib.modules.image_processing.functions.sam3.features.utils import (
        helpers,
    )
    from common_lib.modules.image_processing.sam3.service import (
        _synthesize_background_rgba,
        _get_background_inpaint_helpers as _real_ns_factory,
    )

    original, union = _fu32_textured_fixture()

    def _no_sd_pipeline(device="cuda"):
        raise RuntimeError("SD boundary fake: pipeline unavailable")

    monkeypatch.setattr(helpers, "_get_inpaint_pipeline", _no_sd_pipeline)
    real_ns = _real_ns_factory()
    _fu32_ns(
        monkeypatch,
        apply_inpainting=real_ns.apply_inpainting,
        cv2_fallback=real_ns.cv2_fallback,
        pipeline_available=lambda device: True,
    )

    bg_rgba, bg_mask, method, note = _synthesize_background_rgba(
        original, union, seg_mod=object()
    )

    assert method == "inpaint_telea"
    assert "cv2 TELEA" in note
    assert bg_rgba.shape == (1, 16, 16, 4)
    assert float(bg_rgba[..., 3].min()) == 1.0  # alpha==255 everywhere
    region = bg_rgba[0, 4:12, 4:12, :3]
    # Telea filled from surrounding texture: not the solid-red foreground.
    assert not torch.allclose(region, torch.tensor([1.0, 0.0, 0.0]).expand_as(region))
    # Outside the mask the original is preserved exactly.
    assert torch.equal(bg_rgba[0, 0, 0, :3], original[0, 0])
    assert float(bg_mask[8, 8]) == 0.0


def test_background_inpaint_failure_falls_back_to_masked_holes(monkeypatch):
    """Inpainting raises -> masked holes + note; helper never raises."""
    import torch

    from common_lib.modules.image_processing.functions.sam3.features.utils.helpers import (
        mask_to_rgba as real_mask_to_rgba,
    )
    from types import SimpleNamespace

    from common_lib.modules.image_processing.sam3.service import (
        _synthesize_background_rgba,
    )

    original, union = _fu32_textured_fixture()

    def _boom(image, mask, **kw):
        raise RuntimeError("OOM (boundary fake)")

    _fu32_ns(
        monkeypatch,
        apply_inpainting=_boom,
        cv2_fallback=lambda image, mask: image.clone(),
        pipeline_available=lambda device: True,
    )
    seg_mod = SimpleNamespace(_mask_to_rgba=real_mask_to_rgba)

    bg_rgba, bg_mask, method, note = _synthesize_background_rgba(
        original, union, seg_mod=seg_mod
    )

    assert method == "masked_holes_fallback"
    assert "RuntimeError" in note
    assert "inpaint" not in method  # never claims inpainted on fallback
    # Masked-out original: transparent where foreground was, opaque outside.
    assert float(bg_rgba[0, 8, 8, 3]) == 0.0
    assert float(bg_rgba[0, 0, 0, 3]) == 1.0
    assert torch.equal(bg_rgba[0, 0, 0, :3], original[0, 0])


def test_background_no_foreground_is_opaque_unchanged_original():
    """No segments/empty union: no holes exist; original kept opaque."""
    import torch

    from common_lib.modules.image_processing.sam3.service import (
        _synthesize_background_rgba,
    )

    original, _union = _fu32_textured_fixture()

    bg_rgba, bg_mask, method, note = _synthesize_background_rgba(
        original, None, seg_mod=object()
    )

    assert method == "inpaint_telea"  # fully opaque, not masked holes
    assert "No foreground" in note
    assert float(bg_rgba[..., 3].min()) == 1.0
    assert torch.equal(bg_rgba[0, :, :, :3], original)
    assert float(bg_mask.min()) == 1.0


# ---------------------------------------------------------------------------
# FU-33 segmentation contract hardening: canonical server-side crop.
# REAL seg_segment_to_layers / sam3_to_lumina_format on synthesized mask
# fixtures — no model load, no weights (same discipline as FU-27/29).
# Contract: layer image pixel dims == bbox dims (exclusive convention:
# width = ceil(x2)-floor(x1)), mask_ref == full-canvas mask payload.
# ---------------------------------------------------------------------------


def _fu33_decode_png(data_url: str):
    import base64
    import io

    from PIL import Image

    raw = data_url.split(",", 1)[1] if data_url.startswith("data:") else data_url
    return Image.open(io.BytesIO(base64.b64decode(raw)))


def _fu33_fixture():
    import torch

    height, width = 90, 120
    mask = torch.zeros(height, width)
    mask[20:60, 10:50] = 1.0  # bbox [10, 20, 50, 60] -> 40x40
    mask[20, 10] = 0.0  # transparent corner inside the crop
    original = torch.zeros(height, width, 3)
    original[..., 0] = 1.0  # solid red source
    return mask, original


def test_fu33_segment_to_layers_image_dims_equal_bbox_dims():
    import torch  # noqa: F401  (fixture builder import parity)

    from common_lib.modules.image_processing.functions.sam3.segmentation_product import (
        Segment as ProductSegment,
    )
    from common_lib.modules.image_processing.functions.sam3.segmentation_product import (
        seg_segment_to_layers as product_to_layers,
    )

    mask, original = _fu33_fixture()
    seg = ProductSegment(
        id="seg_fu33",
        name="Object 1",
        mask=mask,
        bbox=[10.0, 20.0, 50.0, 60.0],
        confidence=0.9,
        category="object",
    )
    layers = product_to_layers([seg], original)
    assert len(layers) == 1
    layer = layers[0]

    img = _fu33_decode_png(layer["image_base64"])
    assert img.size == (40, 40)  # == bbox dims (50-10, 60-20)
    assert layer["width"] == 40 and layer["height"] == 40
    assert layer["original_width"] == 120 and layer["original_height"] == 90
    # Mask applied within the crop: holed corner transparent, body opaque.
    assert img.convert("RGBA").getpixel((0, 0))[3] == 0
    assert img.convert("RGBA").getpixel((5, 5))[3] == 255

    # Full-canvas mask retained as mask_ref (== legacy mask_base64 payload).
    assert layer["mask_ref"] == layer["mask_base64"]
    mask_img = _fu33_decode_png(layer["mask_ref"])
    assert mask_img.size == (120, 90)

    # FU-27 fields preserved.
    assert layer["bbox"] == [10.0, 20.0, 50.0, 60.0]
    assert layer["confidence"] == 0.9
    assert layer["category"] == "object"


def test_fu33_features_core_segment_to_layers_matches_product():
    from common_lib.modules.image_processing.functions.sam3.features.core.segment_to_layers import (
        seg_segment_to_layers as core_to_layers,
    )
    from common_lib.modules.image_processing.functions.sam3.features.models import (
        Segment as CoreSegment,
    )

    mask, original = _fu33_fixture()
    seg = CoreSegment(
        id="seg_fu33_core",
        name="Object 1",
        mask=mask,
        bbox=[10.0, 20.0, 50.0, 60.0],
        confidence=0.9,
        category="object",
    )
    layers = core_to_layers([seg], original)
    layer = layers[0]
    img = _fu33_decode_png(layer["image_base64"])
    assert img.size == (40, 40)
    assert layer["width"] == 40 and layer["height"] == 40
    assert layer["original_width"] == 120 and layer["original_height"] == 90
    assert layer["mask_ref"] == layer["mask_base64"]
    assert _fu33_decode_png(layer["mask_ref"]).size == (120, 90)


def test_fu33_lumina_format_src_cropped_mask_ref_full_canvas():
    import torch

    from common_lib.modules.image_processing.functions.sam3.magic_layers import (
        sam3_bg_extract,
        sam3_extract_layers,
        sam3_to_lumina_format,
    )

    height, width = 90, 120
    images = torch.zeros(1, height, width, 3)
    images[..., 2] = 1.0
    masks = torch.zeros(1, height, width)
    masks[0, 20:60, 10:50] = 1.0
    layers = sam3_extract_layers(
        images=images,
        masks=[masks],
        scores=[torch.tensor([0.9])],
        boxes=[torch.tensor([[10.0, 20.0, 50.0, 60.0]])],
        mode="auto",
    )
    backgrounds = sam3_bg_extract(images=images, masks=[masks])
    lumina = sam3_to_lumina_format(layers=layers, background=backgrounds[0])

    obj = lumina["object_layers"][0]
    src_img = _fu33_decode_png(obj["src"])
    assert src_img.size == (40, 40)  # cropped src dims == bbox dims
    assert obj["width"] == 40 and obj["height"] == 40
    assert obj["data"]["mask_ref"] == obj["data"]["mask_base64"]
    assert _fu33_decode_png(obj["data"]["mask_ref"]).size == (120, 90)
    # Backend tensors stay full-canvas (composite/transform consumers).
    assert tuple(obj["data"]["mask_tensor"].shape) == (90, 120)
    # Background stays full-canvas with additive mask_ref.
    bg = lumina["background_layer"]
    assert _fu33_decode_png(bg["src"]).size == (120, 90)
    assert bg["data"]["mask_ref"] == bg["data"]["mask_base64"]
    assert bg["data"]["is_background"] is True


# ---------------------------------------------------------------------------
# FU-30A OCR text reconstruction (teardown §11 step 3; §4 text-vs-
# text-shaped; §7.4): OCR regions merged into segment_image as
# kind='text' layers (verbatim content, NO image pixels), text rects
# masked out of image layers + background inpaint union.
# Boundary honesty (labelled per test):
# - Florence/Qwen engine calls are FAKED at the text_reconstruction
#   seams (_florence_weights_present/_run_florence_ocr) because the
#   real weights are ABSENT on disk in this environment (measured:
#   no Florence-2-base registry dest or hub snapshot, no
#   Qwen2.5-VL hub snapshot under resources/ai_models — see FU-30A
#   result doc). No download is attempted anywhere in these tests.
# - Parser tests run the REAL _parse_florence_ocr/_parse_qwen_ocr_text
#   on synthetic engine-shaped payloads (the real post-process shape
#   cannot be captured without weights — labelled as such).
# - The segment_image integration test fakes only the SAM3 model
#   build + auto-split + classify boundaries (same discipline as
#   FU-27/29/32); seg_segment_to_layers, FU-29 tagging, exclusion,
#   merge, and the FU-32 TELEA background are the REAL code paths.
# ---------------------------------------------------------------------------


def test_fu30a_engine_parsers_preserve_verbatim_and_omit_fabricated_confidence():
    """REAL parsers on synthetic engine-shaped payloads (labelled)."""
    from common_lib.modules.image_processing.sam3.text_reconstruction import (
        _parse_florence_ocr,
        _parse_qwen_ocr_text,
    )

    # Florence OCR_WITH_REGION shape; scores list shorter than texts:
    # confidence must appear ONLY where the engine returned one.
    regions = _parse_florence_ocr(
        {
            "<OCR_WITH_REGION>": {
                "labels": ["Sale", "50% OFF"],
                "boxes": [[10, 10, 50, 20], [0.25, 0.5, 0.5, 1.0]],
                "scores": [0.42],
            }
        },
        120,
        90,
    )
    assert regions[0]["content"] == "Sale"
    assert regions[0]["bbox"] == [10.0, 10.0, 50.0, 20.0]
    assert regions[0]["confidence"] == 0.42
    # Normalized [0,1] box scaled to pixels; no fabricated confidence.
    assert regions[1]["bbox"] == [30.0, 45.0, 60.0, 90.0]
    assert "confidence" not in regions[1]

    # Qwen JSON-regions reply (fenced): grouping preserved verbatim.
    qwen_regions = _parse_qwen_ocr_text(
        '```json\n[{"text": "Hi", "bbox": [1, 2, 30, 40], '
        '"confidence": 0.5, "block": 0, "line": 1}]\n```',
        120,
        90,
    )
    assert qwen_regions == [
        {
            "content": "Hi",
            "bbox": [1.0, 2.0, 30.0, 40.0],
            "confidence": 0.5,
            "block": 0,
            "line": 1,
        }
    ]


def test_fu30a_ocr_unavailable_degrades_with_provenance_note(monkeypatch):
    """Probes forced False (deterministic regardless of env): no text
    layers, per-layer ocr_unavailable note, segmentation untouched."""
    from PIL import Image

    import common_lib.modules.image_processing.sam3.text_reconstruction as tr

    monkeypatch.setattr(
        tr, "_florence_weights_present", lambda model_size="base": False
    )
    monkeypatch.setattr(tr, "_qwen_weights_present", lambda: False)

    layers = [
        {
            "id": "seg_1",
            "kind": "image_object",
            "image_base64": "data:image/png;base64,UNCHANGED",
            "provenance": {"method": "sam3_auto_scene_split", "source": "t"},
        },
        {
            "id": "seg_2",
            "kind": "image_object",
            "image_base64": "data:image/png;base64,UNCHANGED2",
            "provenance": {
                "method": "sam3_auto_scene_split",
                "source": "t",
                "note": "Visual understanding enrichment unavailable (RuntimeError); x",
            },
        },
    ]
    status, regions = tr.merge_text_reconstruction(
        layers, Image.new("RGB", (120, 90)), original_width=120, original_height=90
    )

    assert regions == []
    assert status["status"] == "unavailable"
    assert status["method"] is None
    assert status["error_class"] == "OcrWeightsMissingError"
    assert status["note"] == "ocr_unavailable: OcrWeightsMissingError"
    assert status["text_count"] == 0
    assert len(layers) == 2  # no text layers appended
    assert layers[0]["provenance"]["note"] == "ocr_unavailable: OcrWeightsMissingError"
    # FU-29 note is appended to, never replaced.
    assert layers[1]["provenance"]["note"].startswith(
        "Visual understanding enrichment unavailable"
    )
    assert layers[1]["provenance"]["note"].endswith(
        "ocr_unavailable: OcrWeightsMissingError"
    )
    assert layers[0]["image_base64"] == "data:image/png;base64,UNCHANGED"


def test_fu30a_ocr_engine_throw_never_blocks_segmentation(monkeypatch):
    """Florence weights probe passes but the engine call throws
    (boundary fake): unavailable with the thrown class, no raise."""
    from PIL import Image

    import common_lib.modules.image_processing.sam3.text_reconstruction as tr

    def _boom(image):
        raise RuntimeError("Florence boundary fake: boom")

    monkeypatch.setattr(tr, "_florence_weights_present", lambda model_size="base": True)
    monkeypatch.setattr(tr, "_run_florence_ocr", _boom)
    monkeypatch.setattr(tr, "_qwen_weights_present", lambda: False)

    layers = [
        {
            "id": "seg_1",
            "kind": "image_object",
            "provenance": {"method": "sam3_auto_scene_split", "source": "t"},
        }
    ]
    status, regions = tr.merge_text_reconstruction(
        layers, Image.new("RGB", (120, 90)), original_width=120, original_height=90
    )

    assert regions == []
    assert status["status"] == "unavailable"
    assert status["error_class"] == "RuntimeError"
    assert layers[0]["provenance"]["note"] == "ocr_unavailable: RuntimeError"
    assert layers[0]["kind"] == "image_object"


def test_fu30a_segment_image_merges_text_layers_and_excludes_text_pixels(monkeypatch):
    """REAL Sam3SessionService.segment_image path (FU-28 normalize ->
    FU-27 layers -> FU-29 tag -> FU-30A merge -> FU-32 TELEA bg).
    Boundaries FAKED + labelled: SAM3 model build, auto-split action,
    classify action, Florence OCR seam (weights absent on disk)."""
    import torch
    from PIL import Image

    import common_lib.modules.image_processing.sam3.service as svc_mod
    import common_lib.modules.image_processing.sam3.text_reconstruction as tr
    from common_lib.modules.image_processing.functions.sam3 import (
        segmentation_product as seg_mod,
    )
    from common_lib.modules.image_processing.functions.sam3.segmentation_product import (
        Segment as ProductSegment,
    )
    from common_lib.modules.integration.ports.image_processing import (
        image_processing as port,
    )

    mask = torch.zeros(90, 120)
    mask[20:60, 10:50] = 1.0
    segment = ProductSegment(
        id="seg_fu30a",
        name="Object 1",
        mask=mask,
        bbox=[10.0, 20.0, 50.0, 60.0],
        confidence=0.9,
        category="object",
    )

    monkeypatch.setattr(port, "get_sam3_segmentation_module", lambda: seg_mod)
    monkeypatch.setattr(
        svc_mod, "get_sam3_model", lambda: object()
    )  # model boundary fake
    monkeypatch.setattr(
        seg_mod, "seg_auto_scene_split", lambda model, img, *a, **kw: [segment]
    )  # segmentation boundary fake
    monkeypatch.setattr(
        seg_mod, "seg_classify_segments", lambda model, image: []
    )  # FU-29 classify boundary fake (real tag action still runs)
    monkeypatch.setattr(tr, "_florence_weights_present", lambda model_size="base": True)
    monkeypatch.setattr(
        tr,
        "_run_florence_ocr",
        lambda image: [
            {"content": "Hello  World!", "bbox": [20.0, 30.0, 40.0, 45.0]}
        ],  # OCR boundary fake: verbatim double space, NO confidence
    )

    image_b64 = _pil_b64(Image.new("RGB", (120, 90), (200, 30, 30)))
    result = svc_mod.Sam3SessionService().segment_image(
        image_base64=image_b64, mode="auto"
    )

    # Additive OCR status + count includes the text layer.
    assert result["ocr"] == {"status": "ok", "method": "ocr_florence", "text_count": 1}
    assert result["count"] == 2
    assert [layer["kind"] for layer in result["layers"]] == ["image_object", "text"]

    image_layer, text_layer = result["layers"]

    # Text layer: verbatim content, no baked pixels, no fabricated
    # confidence, rectangle mask_ref full-canvas.
    assert text_layer["content"] == "Hello  World!"
    assert text_layer["label"] == "Hello  World!"
    assert text_layer["bbox"] == [20.0, 30.0, 40.0, 45.0]
    assert text_layer["bounds"] == {"x": 20.0, "y": 30.0, "width": 20.0, "height": 15.0}
    assert text_layer["provenance"]["method"] == "ocr_florence"
    assert "image_base64" not in text_layer and "rgba_base64" not in text_layer
    assert "confidence" not in text_layer
    assert text_layer["width"] == 20 and text_layer["height"] == 15
    text_mask = _fu33_decode_png(text_layer["mask_ref"])
    assert text_mask.size == (120, 90)
    assert text_mask.convert("L").getpixel((30, 35)) == 255  # inside text rect
    assert text_mask.convert("L").getpixel((5, 5)) == 0  # outside

    # Exclusion: text pixels cleared from the image layer's cropped
    # RGBA alpha AND its full-canvas mask; non-text pixels intact.
    cropped = _fu33_decode_png(image_layer["image_base64"]).convert("RGBA")
    assert cropped.size == (40, 40)  # FU-33 crop dims preserved
    assert cropped.getpixel((15, 15))[3] == 0  # local (25,35) inside text rect
    assert cropped.getpixel((5, 5))[3] == 255  # local (15,25) segment, outside text
    layer_mask = _fu33_decode_png(image_layer["mask_ref"]).convert("L")
    assert layer_mask.size == (120, 90)
    assert layer_mask.getpixel((30, 35)) == 0  # inside text rect -> cleared
    assert layer_mask.getpixel((15, 25)) == 255  # segment outside text -> kept
    assert image_layer["mask_ref"] == image_layer["mask_base64"]

    # Background: text rect joined the FU-32 inpaint union, so
    # bg_mask excludes it while the telea-filled bg stays opaque.
    bg_mask = _fu33_decode_png(result["background"]["mask_base64"]).convert("L")
    assert bg_mask.getpixel((30, 35)) == 0  # text rect inpainted over
    assert bg_mask.getpixel((100, 80)) == 255  # untouched background
    bg_img = _fu33_decode_png(result["background"]["image_base64"]).convert("RGBA")
    assert bg_img.getpixel((30, 35))[3] == 255
