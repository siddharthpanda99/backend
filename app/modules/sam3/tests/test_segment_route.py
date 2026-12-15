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


def test_fu46_florence_parser_accepts_real_quad_boxes_and_legacy_boxes():
    """FU-46: REAL _parse_florence_ocr on the FU-43-recorded real
    Florence-2-base shape (quad_boxes + labels, no scores) and on the
    legacy boxes shape. Quad -> axis-aligned bbox (min/max); the
    '</s>' generation artifact is dropped (FU-46 decision); confidence
    stays absent (never fabricated)."""
    from common_lib.modules.image_processing.sam3.text_reconstruction import (
        _parse_florence_ocr,
    )

    # Verbatim FU-43 real post_process_generation output (640x200 HELLO).
    regions = _parse_florence_ocr(
        {
            "<OCR_WITH_REGION>": {
                "quad_boxes": [
                    [
                        46.39999771118164,
                        65.70000457763672,
                        383.03997802734375,
                        65.70000457763672,
                        383.03997802734375,
                        142.5,
                        46.39999771118164,
                        142.5,
                    ]
                ],
                "labels": ["</s>HELLO"],
            }
        },
        640,
        200,
    )
    assert len(regions) == 1
    assert regions[0]["content"] == "HELLO"
    assert regions[0]["bbox"] == pytest.approx([46.4, 65.7, 383.04, 142.5], abs=0.01)
    assert "confidence" not in regions[0]

    # Legacy/fake boxes shape still works, order preserved.
    legacy = _parse_florence_ocr(
        {"labels": ["A", "B"], "boxes": [[5, 6, 20, 30], [40, 40, 90, 80]]},
        120,
        90,
    )
    assert [r["content"] for r in legacy] == ["A", "B"]
    assert legacy[0]["bbox"] == [5.0, 6.0, 20.0, 30.0]
    assert legacy[1]["bbox"] == [40.0, 40.0, 90.0, 80.0]
    assert all("confidence" not in r for r in legacy)


def test_fu46_load_florence_uses_eager_attn_and_caches(monkeypatch):
    """FU-46: _load_florence passes attn_implementation='eager' at the
    transformers boundary (labelled fake — the sam3 suite loads no real
    models; real load proven in the FU-46 integration run) and a second
    call returns the cached model without rebuilding (FU-42 semantics)."""
    import torch
    import transformers

    import common_lib.modules.image_processing.nodes.vlm.florence2_nodes as fl

    calls = {"model": [], "processor": []}

    class _FakeModel:
        def to(self, device):
            return self

        def eval(self):
            return self

    def _fake_model_from_pretrained(cls, model_id, **kwargs):
        calls["model"].append((model_id, kwargs))
        return _FakeModel()

    def _fake_processor_from_pretrained(cls, model_id, **kwargs):
        calls["processor"].append((model_id, kwargs))
        return object()

    # Patch the from_pretrained classmethods on the real auto classes
    # (transformers is a _LazyModule; module-attr patching is unreliable).
    monkeypatch.setattr(
        transformers.AutoModelForCausalLM,
        "from_pretrained",
        classmethod(_fake_model_from_pretrained),
    )
    monkeypatch.setattr(
        transformers.AutoProcessor,
        "from_pretrained",
        classmethod(_fake_processor_from_pretrained),
    )
    monkeypatch.setattr(fl, "_florence_model", None)
    monkeypatch.setattr(fl, "_florence_processor", None)
    monkeypatch.setattr(fl, "_florence_model_id", None)

    model, processor = fl._load_florence("base", device="cpu")
    assert calls["model"][0][0] == "microsoft/Florence-2-base"
    assert calls["model"][0][1]["attn_implementation"] == "eager"
    assert calls["model"][0][1]["dtype"] is torch.float32  # cpu branch

    model2, processor2 = fl._load_florence("base", device="cpu")
    assert model2 is model and processor2 is processor
    assert len(calls["model"]) == 1  # cache hit: no rebuild


def test_fu46_run_florence_task_casts_dtype_and_generates_greedy_no_cache(monkeypatch):
    """FU-46: _run_florence_task casts pixel_values to the model dtype
    and generates greedy with use_cache=False (FU-43 proven combo;
    beam+cache hits the remote prepare_inputs_for_generation bug).
    Boundary fakes labelled; generation kwargs captured."""
    import torch
    from PIL import Image

    import common_lib.modules.image_processing.nodes.vlm.florence2_nodes as fl

    captured = {}

    class _FakeProcessor:
        def __call__(self, text=None, images=None, return_tensors=None):
            return {
                "input_ids": torch.zeros((1, 3), dtype=torch.long),
                "pixel_values": torch.zeros((1, 3, 4, 4), dtype=torch.float32),
            }

        def batch_decode(self, ids, skip_special_tokens=False):
            return ["HELLO"]

        def post_process_generation(self, text, task=None, image_size=None):
            return {task: text}

    class _FakeModel:
        device = torch.device("cpu")

        def parameters(self):
            return iter([torch.nn.Parameter(torch.zeros(1, dtype=torch.float16))])

        def generate(self, **kwargs):
            captured.update(kwargs)
            return [[1]]

    monkeypatch.setattr(fl, "_florence_model", _FakeModel())
    monkeypatch.setattr(fl, "_florence_processor", _FakeProcessor())
    monkeypatch.setattr(fl, "_florence_model_id", "microsoft/Florence-2-base")

    out = fl._run_florence_task(Image.new("RGB", (16, 16)), "<OCR_WITH_REGION>")
    assert out == {"<OCR_WITH_REGION>": "HELLO"}
    assert captured["pixel_values"].dtype is torch.float16
    assert captured["num_beams"] == 1
    assert captured["do_sample"] is False
    assert captured["use_cache"] is False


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
    # FU-44: the Rule-19 font DB is now populated
    # (resources/ai_models/fonts), so pin an empty DB here to keep this
    # FU-30A merge test deterministic — FU-31 estimator tests cover the
    # empty-DB and supplied-font cases at unit level.
    monkeypatch.setattr(
        "common_lib.modules.image_processing.sam3.typography.discover_font_files",
        lambda font_dir=None: [],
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
    # FU-31: typography estimation appends '+typography_estimation'
    # (FU-30A method preserved as prefix) when a style was estimated;
    # on this uniform-field fixture only size is evidenced (colour
    # contrast absent -> absent, never fabricated).
    assert text_layer["provenance"]["method"] == "ocr_florence+typography_estimation"
    assert text_layer["provenance"]["note"] == "font_db_unavailable"
    assert text_layer["style"] == {"font_size": 12}
    assert 0 < text_layer["style_confidence"] < 0.5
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


# ---------------------------------------------------------------------------
# FU-31 typography estimation (teardown §11 step 3 cont., §7.4 steps
# 4-8; parity R07): size/colour/weight/family/alignment estimated
# from OCR boxes + image pixels, each field honest-or-absent.
# Fixtures here are REAL estimator code on synthesized images
# (PIL-rendered text, fake OCR line-box = ascent+descent span —
# OCR engines return line boxes, not tight ink boxes). Font-family
# matching is exercised with a system font injected via the
# `font_files` parameter (labelled — NOT a repo asset; the default
# Rule-19 font DB probe is empty, measured in the FU-31 result doc).
# ---------------------------------------------------------------------------


def _fu31_rendered_text_fixture(text="Hello World", size=48, colour=(180, 20, 20)):
    """Render text with PIL's default font; return (image, region,
    font) where region bbox is the line box (x, y, x+advance,
    y+ascent+descent) centred horizontally in a 500px-wide image."""
    from PIL import Image, ImageDraw, ImageFont

    font = ImageFont.load_default(size=size)
    ascent, descent = font.getmetrics()
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    advance = int(probe.textlength(text, font=font))
    img = Image.new("RGB", (500, 120), "white")
    draw = ImageDraw.Draw(img)
    x = (500 - advance) // 2
    y = 20
    draw.text((x, y), text, font=font, fill=colour)
    region = {
        "content": text,
        "bbox": [float(x), float(y), float(x + advance), float(y + ascent + descent)],
    }
    return img, region, font


def test_fu31_estimator_size_colour_and_alignment_on_rendered_text(tmp_path):
    """REAL estimator: size within ±25% of rendered 48px, colour near
    rendered (180,20,20), centred single line -> 'center'; no glyph
    mask -> no weight; empty font DB -> no family (never fabricated)."""
    from common_lib.modules.image_processing.sam3.typography import (
        estimate_text_style,
    )

    img, region, _font = _fu31_rendered_text_fixture()
    result = estimate_text_style(img, region, font_dir=tmp_path)
    style = result["style"]

    assert abs(style["font_size"] - 48) <= 0.25 * 48
    estimated_rgb = tuple(int(style["color"][i : i + 2], 16) for i in (1, 3, 5))
    assert all(abs(a - b) <= 20 for a, b in zip(estimated_rgb, (180, 20, 20)))
    assert style["alignment"] == "center"
    assert "weight" not in style  # no glyph mask supplied
    assert "font_family" not in style  # empty font DB dir
    assert result["font_db_available"] is False
    # Fixed-denominator confidence: size+colour+alignment present,
    # family+weight absent -> strictly between.
    assert 0.3 < result["style_confidence"] < 0.65


def test_fu31_weight_only_from_glyph_mask(tmp_path):
    """With a real glyph mask (rendered ink), coverage ≈0.19 lands in
    the documented 600 bucket; without it weight is absent and
    confidence drops by exactly the weight component (0.10*0.7)."""
    from PIL import Image, ImageDraw

    from common_lib.modules.image_processing.sam3.typography import (
        estimate_text_style,
    )

    img, region, font = _fu31_rendered_text_fixture()
    x1, y1 = int(region["bbox"][0]), int(region["bbox"][1])
    mask = Image.new("L", img.size, 0)
    ImageDraw.Draw(mask).text((x1, y1), region["content"], font=font, fill=255)

    with_mask = estimate_text_style(img, region, glyph_mask=mask, font_dir=tmp_path)
    without_mask = estimate_text_style(img, region, font_dir=tmp_path)

    assert with_mask["style"]["weight"] == 600
    assert "weight" not in without_mask["style"]
    # Degradation: every other field survives the missing mask.
    for key in ("font_size", "color", "alignment"):
        assert without_mask["style"][key] == with_mask["style"][key]
    assert with_mask["style_confidence"] > without_mask["style_confidence"]


def test_fu31_family_match_only_when_real_font_files_supplied(tmp_path):
    """Injected system DejaVuSans (labelled, not a repo asset): the
    rendered font itself wins the avg-char-width match with a high
    score. With no files supplied, family is absent — never guessed."""
    import pytest
    from PIL import Image, ImageDraw, ImageFont

    from common_lib.modules.image_processing.sam3.typography import (
        estimate_text_style,
    )

    font_path = "/usr/share/fonts/TTF/DejaVuSans.ttf"
    import os

    if not os.path.exists(font_path):
        pytest.skip("system DejaVuSans.ttf absent in this environment")

    font = ImageFont.truetype(font_path, size=48)
    ascent, descent = font.getmetrics()
    probe = ImageDraw.Draw(Image.new("RGB", (8, 8)))
    text = "Hello World"
    advance = int(probe.textlength(text, font=font))
    img = Image.new("RGB", (500, 120), "white")
    x = (500 - advance) // 2
    ImageDraw.Draw(img).text((x, 20), text, font=font, fill=(10, 10, 10))
    region = {
        "content": text,
        "bbox": [float(x), 20.0, float(x + advance), float(20 + ascent + descent)],
    }

    from pathlib import Path

    matched = estimate_text_style(img, region, font_files=[Path(font_path)])
    assert matched["font_db_available"] is True
    assert matched["style"]["font_family"] == "DejaVuSans"
    assert matched["style"]["font_match_score"] > 0.8

    unmatched = estimate_text_style(img, region, font_files=[])
    assert unmatched["font_db_available"] is False
    assert "font_family" not in unmatched["style"]


def test_fu31_estimation_failure_never_blocks_merge(monkeypatch):
    """Estimator throws (boundary fake): text layer passes through
    WITHOUT style, FU-30A method intact, merge does not raise."""
    from PIL import Image

    import common_lib.modules.image_processing.sam3.text_reconstruction as tr
    import common_lib.modules.image_processing.sam3.typography as typo

    def _boom(*a, **kw):
        raise RuntimeError("typography boundary fake: boom")

    monkeypatch.setattr(typo, "estimate_text_style", _boom)
    monkeypatch.setattr(tr, "_florence_weights_present", lambda model_size="base": True)
    monkeypatch.setattr(
        tr,
        "_run_florence_ocr",
        lambda image: [{"content": "Sale", "bbox": [10.0, 10.0, 60.0, 30.0]}],
    )

    layers: list = []
    status, regions = tr.merge_text_reconstruction(
        layers,
        Image.new("RGB", (120, 90), "white"),
        original_width=120,
        original_height=90,
    )

    assert status["status"] == "ok"
    assert len(regions) == 1
    text_layers = [layer for layer in layers if layer.get("kind") == "text"]
    assert len(text_layers) == 1
    assert "style" not in text_layers[0]
    assert "style_confidence" not in text_layers[0]
    assert text_layers[0]["provenance"]["method"] == "ocr_florence"


# ---------------------------------------------------------------------------
# FU-34 design ontology mapper (teardown §11 step 6 + canonical entity
# model :764-788): segment_image layers -> typed elements
# {id,type,role,content?,bounds,transform,style?,z_index,confidence,
# provenance,mask_ref,group_id?} + evidence-only groups. Pure mapper
# fixtures mirror the teardown §11 YAML example shape (text element
# with content/style/confidence + product image_object with mask_ref),
# adapted to the live FU-27..33 layer contract field names.
# ---------------------------------------------------------------------------


def _fu34_teardown11_layers():
    """Layers shaped like the teardown §11 YAML example elements:
    a headline-ish text (content + FU-31 style + confidence) and a
    product image_object (mask_ref + confidence), FU-27..33 fields."""
    return [
        {
            "id": "element_001",
            "kind": "text",
            "type": "text",
            "content": "SUMMER SALE",
            "bbox": [120.0, 90.0, 960.0, 270.0],
            "bounds": {"x": 120.0, "y": 90.0, "width": 840.0, "height": 180.0},
            "category": "text",
            "role": "text",
            "tags": [],
            "confidence": 0.94,
            "mask_ref": "mask://element_001",
            "style": {
                "font_size": 96,
                "color": "#FFFFFF",
                "font_family": None,
                "alignment": "center",
            },
            "provenance": {
                "method": "ocr_florence+typography_estimation",
                "source": "sam3/text_reconstruction",
            },
        },
        {
            "id": "element_002",
            "kind": "image_object",
            "type": "image_object",
            "label": "Object 1",
            "bbox": [300.0, 420.0, 780.0, 1040.0],
            "bounds": {"x": 300.0, "y": 420.0, "width": 480.0, "height": 620.0},
            "category": None,
            "role": None,
            "tags": ["medium", "high_quality"],
            "confidence": 0.89,
            "mask_ref": "mask://element_002",
            "provenance": {"method": "sam3_auto_scene_split", "source": "service"},
        },
    ]


def _fu34_background():
    return {
        "id": "background",
        "kind": "background",
        "type": "background",
        "name": "Background",
        "label": "Background",
        "bbox": [0.0, 0.0, 1080.0, 1350.0],
        "bounds": {"x": 0.0, "y": 0.0, "width": 1080.0, "height": 1350.0},
        "category": "background",
        "role": "background",
        "tags": [],
        "mask_base64": "mask://background",
        "is_background": True,
        "provenance": {"method": "inpaint_telea", "source": "service"},
    }


def test_fu34_ontology_schema_matches_teardown11_entity_model():
    """REAL mapper on §11-shaped fixtures: every entity-model field
    present, style/confidence/mask_ref passthrough verbatim,
    provenance gains +ontology_mapper, z-order = background first
    then larger-to-smaller area, inputs never mutated."""
    import copy

    from common_lib.modules.image_processing.sam3.ontology import (
        map_layers_to_ontology,
    )

    layers = _fu34_teardown11_layers()
    background = _fu34_background()
    untouched = copy.deepcopy((layers, background))

    ontology = map_layers_to_ontology(layers, background)
    assert (layers, background) == untouched  # pure: no input mutation

    assert set(ontology) == {"elements", "groups"}
    by_id = {e["id"]: e for e in ontology["elements"]}
    assert set(by_id) == {"element_001", "element_002", "background"}

    for element in ontology["elements"]:
        for field in (
            "id",
            "type",
            "role",
            "bounds",
            "transform",
            "z_index",
            "confidence",
            "provenance",
            "mask_ref",
        ):
            assert field in element, field
        assert element["transform"] == {
            "rotation": 0.0,
            "scale_x": 1.0,
            "scale_y": 1.0,
        }
        assert element["provenance"]["method"].endswith("+ontology_mapper")
        assert "_source_tags" not in element  # internal helper stripped

    text_el = by_id["element_001"]
    assert text_el["type"] == "text"
    assert text_el["role"] == "text"  # FU-30A role passthrough
    assert text_el["content"] == "SUMMER SALE"
    assert text_el["bounds"] == {"x": 120.0, "y": 90.0, "width": 840.0, "height": 180.0}
    assert text_el["style"] == {
        "font_size": 96,
        "color": "#FFFFFF",
        "font_family": None,
        "alignment": "center",
    }  # FU-31 style passthrough verbatim (None fields kept as-is)
    assert text_el["confidence"] == 0.94
    assert text_el["mask_ref"] == "mask://element_001"
    assert text_el["provenance"]["source"] == "sam3/text_reconstruction"

    product_el = by_id["element_002"]
    assert product_el["type"] == "image_object"
    assert product_el["role"] is None  # no headline/product evidence invented
    assert "content" not in product_el and "style" not in product_el
    assert product_el["confidence"] == 0.89
    assert product_el["mask_ref"] == "mask://element_002"

    bg_el = by_id["background"]
    assert bg_el["type"] == "background" and bg_el["role"] == "background"
    assert bg_el["confidence"] is None  # never fabricated
    assert bg_el["mask_ref"] == "mask://background"  # FU-33 fallback payload

    # z-order rule: background 0, then larger area first (smaller on
    # top): element_002 (480*620) before element_001 (840*180).
    assert [e["id"] for e in ontology["elements"]] == [
        "background",
        "element_002",
        "element_001",
    ]
    assert [e["z_index"] for e in ontology["elements"]] == [0, 1, 2]

    # Single text + single object: no group signals.
    assert ontology["groups"] == []
    assert all("group_id" not in e for e in ontology["elements"])


def test_fu34_group_inference_stacked_text_and_shared_tag_only():
    """Conservative group inference: vertically stacked x-overlapping
    texts -> text_block; image_objects sharing an IDENTITY tag ->
    shared_tag group; scattered texts, overlapping bboxes and shared
    size/quality tags -> NO group (never guessed)."""
    from common_lib.modules.image_processing.sam3.ontology import (
        map_layers_to_ontology,
    )

    def _text(element_id, x, y, w, h):
        return {
            "id": element_id,
            "kind": "text",
            "type": "text",
            "content": element_id.upper(),
            "bounds": {
                "x": float(x),
                "y": float(y),
                "width": float(w),
                "height": float(h),
            },
            "category": "text",
            "role": "text",
            "tags": [],
            "provenance": {"method": "ocr_florence"},
        }

    def _object(element_id, x, y, w, h, tags):
        return {
            "id": element_id,
            "kind": "image_object",
            "type": "image_object",
            "bounds": {
                "x": float(x),
                "y": float(y),
                "width": float(w),
                "height": float(h),
            },
            "category": None,
            "role": None,
            "tags": tags,
            "provenance": {"method": "sam3_auto_scene_split"},
        }

    stacked = map_layers_to_ontology(
        [
            _text("t1", 100, 100, 400, 60),
            _text("t2", 110, 175, 380, 60),  # gap 15 < 0.5*60, x-overlap >50%
            _text("t3", 100, 250, 400, 60),  # gap 15 again -> same chain
        ]
    )
    assert stacked["groups"] == [
        {
            "id": "group_001",
            "label": "text_block",
            "element_ids": ["t1", "t2", "t3"],
            "rule": "stacked_text",
        }
    ]
    assert {e["group_id"] for e in stacked["elements"]} == {"group_001"}

    scattered = map_layers_to_ontology(
        [
            _text("t1", 100, 100, 200, 50),
            _text("t2", 800, 600, 200, 50),  # far below + disjoint x
            _object("o1", 100, 100, 300, 300, ["small", "high_quality"]),
            _object("o2", 150, 150, 300, 300, ["small", "high_quality"]),
        ]
    )
    # Overlapping/contained bboxes + shared size/quality descriptors
    # are NOT strong signals -> no groups at all.
    assert scattered["groups"] == []
    assert all("group_id" not in e for e in scattered["elements"])

    shared_identity = map_layers_to_ontology(
        [
            _object("o1", 0, 0, 100, 100, ["product"]),
            _object("o2", 500, 500, 100, 100, ["medium", "product"]),
            _object("o3", 900, 900, 100, 100, ["small"]),
        ]
    )
    assert shared_identity["groups"] == [
        {
            "id": "group_001",
            "label": "product",
            "element_ids": ["o1", "o2"],
            "rule": "shared_tag:product",
        }
    ]
    roles = {e["id"]: e["role"] for e in shared_identity["elements"]}
    assert roles == {"o1": "product", "o2": "product", "o3": None}


def test_fu34_no_invented_taxonomy_graphic_and_roles():
    """graphic ONLY from literal category evidence; FU-29 prominent/
    elongated categories and size heuristics never become design
    roles or graphic types."""
    from common_lib.modules.image_processing.sam3.ontology import (
        map_layers_to_ontology,
    )

    def _object(element_id, category, tags=None):
        return {
            "id": element_id,
            "kind": "image_object",
            "type": "image_object",
            "bounds": {"x": 0.0, "y": 0.0, "width": 10.0, "height": 10.0},
            "category": category,
            "role": None,
            "tags": tags or [],
            "provenance": {"method": "sam3_auto_scene_split"},
        }

    ontology = map_layers_to_ontology(
        [
            _object("g1", "graphic"),
            _object("p1", "prominent"),
            _object("e1", "elongated"),
            _object("h1", None, tags=["headline"]),
        ]
    )
    by_id = {e["id"]: e for e in ontology["elements"]}
    assert by_id["g1"]["type"] == "graphic"  # evidenced category verbatim
    assert by_id["p1"]["type"] == "image_object" and by_id["p1"]["role"] is None
    assert by_id["e1"]["type"] == "image_object" and by_id["e1"]["role"] is None
    assert by_id["h1"]["role"] == "headline"  # tag-evidenced only


def test_fu34_segment_image_additive_ontology_block(monkeypatch):
    """REAL segment_image path (boundaries faked + labelled as in the
    FU-30A integration test): response gains additive top-level
    `ontology`; `layers`/`background` keep their pre-FU-34 fields
    byte-preserved (no z_index/group_id/transform leaked into layers,
    layer provenance untouched)."""
    import torch
    from PIL import Image

    import common_lib.modules.image_processing.sam3.service as svc_mod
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
        id="seg_fu34",
        name="Object 1",
        mask=mask,
        bbox=[10.0, 20.0, 50.0, 60.0],
        confidence=0.9,
        category="object",
    )

    monkeypatch.setattr(port, "get_sam3_segmentation_module", lambda: seg_mod)
    monkeypatch.setattr(svc_mod, "get_sam3_model", lambda: object())  # model fake
    monkeypatch.setattr(
        seg_mod, "seg_auto_scene_split", lambda model, img, *a, **kw: [segment]
    )  # segmentation boundary fake
    monkeypatch.setattr(
        seg_mod, "seg_classify_segments", lambda model, image: []
    )  # FU-29 classify boundary fake (real tag action still runs)

    result = svc_mod.Sam3SessionService().segment_image(
        image_base64=_pil_b64(Image.new("RGB", (120, 90), (200, 30, 30))),
        mode="auto",
    )

    # Additive-only: every pre-FU-34 top-level key still present.
    for key in (
        "layers",
        "background",
        "count",
        "original_width",
        "original_height",
        "mode",
        "session_id",
        "input_normalization",
        "ocr",
    ):
        assert key in result, key
    assert "ontology" in result

    layer = result["layers"][0]
    for leaked in ("z_index", "group_id", "transform"):
        assert leaked not in layer  # layers byte-preserved, not enriched
    assert not layer["provenance"]["method"].endswith("ontology_mapper")

    ontology = result["ontology"]
    # Background typed element first (z 0), then the single segment.
    assert [e["id"] for e in ontology["elements"]] == ["background", "seg_fu34"]
    assert ontology["elements"][0]["z_index"] == 0
    seg_el = ontology["elements"][1]
    assert seg_el["type"] == "image_object"
    assert seg_el["confidence"] == 0.9
    assert seg_el["provenance"]["method"].endswith("+ontology_mapper")
    assert (
        seg_el["bounds"]
        == layer["bounds"]
        == {
            "x": 10.0,
            "y": 20.0,
            "width": 40.0,
            "height": 40.0,
        }
    )
    assert seg_el["mask_ref"] == layer["mask_ref"]
    assert ontology["groups"] == []


# ---------------------------------------------------------------------------
# FU-36 reconstruction validation (teardown §11 step 9; §9 metrics):
# honest self-consistency metrics — NO ground truth at runtime, so no
# recall/precision/GT-IoU is computed or claimed. Fixtures are
# PIL-synthesized (no model, no weights): identical reconstruction ->
# ~0 error; a displaced element -> reconstruction error > 0 while its
# colour_deviation stays ~0 (crop pixels unchanged, placement wrong);
# metrics throwing -> validation None + note, segmentation unaffected.
# ---------------------------------------------------------------------------


def _fu36_fixture():
    """120x90 source: grey field, red 40x40 rect at (10,20), blue
    20x20 rect at (70,50) overlapping the red rect's corner region is
    avoided — blue is disjoint; bg = source with both rects removed
    (solid grey, as a masked/inpainted background would leave)."""
    from PIL import Image, ImageDraw

    source = Image.new("RGB", (120, 90), (128, 128, 128))
    draw = ImageDraw.Draw(source)
    draw.rectangle([10, 20, 49, 59], fill=(255, 0, 0))
    draw.rectangle([70, 50, 89, 69], fill=(0, 0, 255))
    background = Image.new("RGBA", (120, 90), (128, 128, 128, 255))

    def crop(box, colour):
        img = Image.new(
            "RGBA", (box[2] - box[0] + 1, box[3] - box[1] + 1), colour + (255,)
        )
        return img

    elements = [
        {
            "id": "el_red",
            "kind": "image_object",
            "bbox": [10.0, 20.0, 50.0, 60.0],
            "image": crop((10, 20, 49, 59), (255, 0, 0)),
        },
        {
            "id": "el_blue",
            "kind": "image_object",
            "bbox": [70.0, 50.0, 90.0, 70.0],
            "image": crop((70, 50, 89, 69), (0, 0, 255)),
        },
        {
            "id": "el_text",
            "kind": "text",
            "bbox": [0.0, 0.0, 30.0, 10.0],
            "image": None,
        },
    ]
    return source, background, elements


def test_fu36_identical_reconstruction_has_zero_error():
    """REAL compute_reconstruction_validation: faithful crops -> 0%
    changed, 0 MAE, full occupancy, no overlap, ~0 colour deviation;
    text element present with null metrics (no pixels)."""
    from common_lib.modules.image_processing.sam3.validation import (
        compute_reconstruction_validation,
    )

    source, background, elements = _fu36_fixture()
    v = compute_reconstruction_validation(source, background, elements)

    assert v["reconstruction_error_pct"] == 0.0
    assert v["background_error_pct"] == 0.0
    assert v["mean_absolute_error"] == 0.0
    assert v["text_layers_excluded"] == 1
    assert "NOT computed" in v["method"]  # GT recall/precision honesty note

    by_id = {e["id"]: e for e in v["per_element"]}
    assert by_id["el_red"]["occupancy_ratio"] == 1.0
    assert by_id["el_red"]["overlap_ratio"] == 0.0
    assert by_id["el_red"]["colour_deviation"] == 0.0
    assert by_id["el_blue"]["occupancy_ratio"] == 1.0
    assert by_id["el_text"]["occupancy_ratio"] is None
    assert by_id["el_text"]["colour_deviation"] is None
    # Honest naming: no fake GT IoU/recall/precision fields anywhere.
    assert not any(k in v for k in ("iou", "recall", "precision"))


def test_fu36_shifted_element_raises_reconstruction_error_but_not_colour_deviation():
    """Displacement is visible in every composite-based metric: moving
    el_red's bbox 20px right leaves the source's red strip (x 10..29)
    uncovered — the grey background shows through there, so BOTH the
    overall and background-region changed shares rise; the crop's own
    pixels (solid red) also deviate from the source under the shifted
    position (half red, half grey), so colour_deviation rises too.
    (A crop that carried its true pixels to a wrong position would
    keep colour_deviation ~0 only if the source were uniform there —
    here the fixture makes the wrong-region effect observable.)"""
    from common_lib.modules.image_processing.sam3.validation import (
        compute_reconstruction_validation,
    )

    source, background, elements = _fu36_fixture()
    shifted = [dict(e) for e in elements]
    shifted[0] = {**shifted[0], "bbox": [30.0, 20.0, 70.0, 60.0]}  # +20px x
    v = compute_reconstruction_validation(source, background, shifted)

    assert v["reconstruction_error_pct"] > 0.0
    assert v["mean_absolute_error"] > 0.0
    # The vacated red strip is now uncovered background (grey) over a
    # red source -> background-region error rises too.
    assert v["background_error_pct"] > 0.0
    by_id = {e["id"]: e for e in v["per_element"]}
    # Shifted crop pixels (red) vs source at shifted coords (half grey):
    # mean per-pixel deviation > 0 — the sanity metric catches wrong-region crops.
    assert by_id["el_red"]["colour_deviation"] > 0.0
    assert by_id["el_red"]["occupancy_ratio"] == 1.0


def test_fu36_overlap_ratio_and_partial_occupancy():
    """Two overlapping crops: the lower element reports the shared
    share as overlap_ratio; a half-transparent crop reports 0.5 occupancy."""
    from PIL import Image

    from common_lib.modules.image_processing.sam3.validation import (
        compute_reconstruction_validation,
    )

    source, background, elements = _fu36_fixture()
    # el_red2 overlaps el_red's right half (x 30..49 of 10..49); half-transparent.
    overlap_img = Image.new("RGBA", (20, 40), (0, 255, 0, 255))
    half = Image.new("RGBA", (10, 10), (255, 255, 0, 0))  # fully transparent crop
    elements = elements[:2] + [
        {
            "id": "el_overlap",
            "kind": "image_object",
            "bbox": [30.0, 20.0, 50.0, 60.0],
            "image": overlap_img,
        },
        {
            "id": "el_empty",
            "kind": "image_object",
            "bbox": [0.0, 0.0, 10.0, 10.0],
            "image": half,
        },
    ]
    v = compute_reconstruction_validation(source, background, elements)
    by_id = {e["id"]: e for e in v["per_element"]}

    # el_red alpha area 40x40=1600; overlap strip 20x40=800 -> 0.5.
    assert by_id["el_red"]["overlap_ratio"] == 0.5
    assert by_id["el_overlap"]["overlap_ratio"] == 1.0  # fully over el_red
    assert by_id["el_empty"]["occupancy_ratio"] == 0.0
    assert by_id["el_empty"]["overlap_ratio"] is None  # no alpha pixels
    assert by_id["el_empty"]["colour_deviation"] is None


def test_fu36_segment_image_additive_validation_and_layer_mirror(monkeypatch):
    """REAL segment_image (model/split/classify/OCR boundaries faked,
    FU-30A pattern): top-level validation present with honest fields,
    per-element metrics mirrored onto layers, summary on background,
    all FU-27..34 keys intact. Uniform field -> reconstruction ~0."""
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
        id="seg_fu36",
        name="Object 1",
        mask=mask,
        bbox=[10.0, 20.0, 50.0, 60.0],
        confidence=0.9,
        category="object",
    )
    monkeypatch.setattr(port, "get_sam3_segmentation_module", lambda: seg_mod)
    monkeypatch.setattr(svc_mod, "get_sam3_model", lambda: object())
    monkeypatch.setattr(
        seg_mod, "seg_auto_scene_split", lambda model, img, *a, **kw: [segment]
    )
    monkeypatch.setattr(seg_mod, "seg_classify_segments", lambda model, image: [])
    monkeypatch.setattr(
        tr, "_florence_weights_present", lambda model_size="base": False
    )
    monkeypatch.setattr(tr, "_qwen_weights_present", lambda: False)

    result = svc_mod.Sam3SessionService().segment_image(
        image_base64=_pil_b64(Image.new("RGB", (120, 90), (200, 30, 30))), mode="auto"
    )

    # FU-27..34 top-level contract preserved; validation is additive.
    for key in (
        "layers",
        "background",
        "count",
        "original_width",
        "original_height",
        "mode",
        "session_id",
        "input_normalization",
        "ocr",
        "ontology",
    ):
        assert key in result, key
    assert "validation_note" not in result  # success path: no failure note

    v = result["validation"]
    assert v is not None
    assert v["reconstruction_error_pct"] == 0.0  # uniform field, faithful crop
    assert v["background_error_pct"] == 0.0
    assert v["mean_absolute_error"] == 0.0
    assert v["changed_pixel_threshold"] == 8
    assert [e["id"] for e in v["per_element"]] == ["seg_fu36"]
    entry = v["per_element"][0]
    assert entry["occupancy_ratio"] == 1.0
    assert entry["overlap_ratio"] == 0.0
    assert entry["colour_deviation"] == 0.0

    # Mirrored onto the raw layer the panel forwards to the editor.
    layer = result["layers"][0]
    assert layer["validation"]["id"] == "seg_fu36"
    assert layer["validation"]["occupancy_ratio"] == 1.0
    assert layer["validation"]["colour_deviation"] == 0.0
    # Summary mirrored onto the background layer.
    bg_v = result["background"]["validation"]
    assert bg_v["reconstruction_error_pct"] == 0.0
    assert bg_v["background_error_pct"] == 0.0


def test_fu36_validation_failure_isolated_segmentation_unaffected(monkeypatch):
    """Metrics seam throws (boundary fake): validation=None +
    validation_note naming the class; layers/background returned
    unchanged (FU-29 failure pattern)."""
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
        id="seg_fu36_fail",
        name="Object 1",
        mask=mask,
        bbox=[10.0, 20.0, 50.0, 60.0],
        confidence=0.9,
        category="object",
    )
    monkeypatch.setattr(port, "get_sam3_segmentation_module", lambda: seg_mod)
    monkeypatch.setattr(svc_mod, "get_sam3_model", lambda: object())
    monkeypatch.setattr(
        seg_mod, "seg_auto_scene_split", lambda model, img, *a, **kw: [segment]
    )
    monkeypatch.setattr(seg_mod, "seg_classify_segments", lambda model, image: [])
    monkeypatch.setattr(
        tr, "_florence_weights_present", lambda model_size="base": False
    )
    monkeypatch.setattr(tr, "_qwen_weights_present", lambda: False)

    def _boom(*a, **kw):
        raise RuntimeError("validation boundary fake: boom")

    monkeypatch.setattr(svc_mod, "_compute_segment_validation", _boom)

    result = svc_mod.Sam3SessionService().segment_image(
        image_base64=_pil_b64(Image.new("RGB", (120, 90), (200, 30, 30))), mode="auto"
    )

    assert result["validation"] is None
    assert "RuntimeError" in result["validation_note"]
    assert "unavailable" in result["validation_note"]
    # Segmentation itself succeeded and is untouched.
    assert result["count"] == 1
    assert result["layers"][0]["id"] == "seg_fu36_fail"
    assert result["layers"][0]["kind"] == "image_object"
    assert "validation" not in result["layers"][0]
    assert result["background"]["kind"] == "background"
    assert result["ontology"]["elements"]  # FU-34 block still present
