"""FU-50: SAM3 interactive predictor API regression tests.

Boundary faked (LABELLED): the vendored ``Sam3Image.predict_inst`` method
(the real adapter that maps a ``Sam3Processor`` state dict onto
``SAM3InteractiveImagePredictor`` internals) and ``Sam3Processor.set_image``.
``SAM3InteractiveImagePredictor`` itself has NO ``set_state`` (verified by
introspection, FU-50 result doc) and its ``predict`` returns a tuple, so the
fake predictor deliberately exposes neither ``set_state`` nor a usable
``predict`` -- calling the old ``predictor.set_state(state)`` /
``result["masks"]`` pattern fails here exactly as it did live (FU-49).
Everything else is real: ``tensor_to_pil``, the ``Segment`` dataclasses,
bbox computation, and the segmentation_product / features.core functions
under test. No model weights are loaded.
"""

from __future__ import annotations

import numpy as np
import pytest
import torch

from common_lib.modules.image_processing.functions.sam3.features.core.click_to_segment import (
    seg_click_to_segment as core_click_to_segment,
)
from common_lib.modules.image_processing.functions.sam3.features.core.multi_object_selection import (
    seg_multi_object_selection as core_multi_object_selection,
)
from common_lib.modules.image_processing.functions.sam3.segmentation_product import (
    Segment,
    seg_click_to_segment,
    seg_multi_object_selection,
    seg_object_tracking,
    seg_smart_refinement,
)

_H, _W = 8, 10


class FakePredictor:
    """Stand-in for SAM3InteractiveImagePredictor: no set_state, no predict."""

    def __init__(self) -> None:
        self.predict_calls: list = []

    def predict(self, *args, **kwargs):  # pragma: no cover - must not be called
        self.predict_calls.append((args, kwargs))
        raise AssertionError(
            "callers must use model.predict_inst, not predictor.predict"
        )


class FakeProcessor:
    """Returns a fresh state dict per set_image call (identity-checked)."""

    def __init__(self) -> None:
        self.states: list[dict] = []

    def set_image(self, pil_img) -> dict:
        state = {
            "original_width": pil_img.size[0],
            "original_height": pil_img.size[1],
            "backbone_out": {"sam2_backbone_out": {"backbone_fpn": []}},
        }
        self.states.append(state)
        return state


class FakeModel:
    """Stand-in for vendored Sam3Image: records predict_inst(state, **kwargs)."""

    def __init__(self, predictor=None, n_masks: int = 2) -> None:
        self.inst_interactive_predictor = (
            predictor if predictor is not None else FakePredictor()
        )
        self.n_masks = n_masks
        self.calls: list[tuple] = []

    def predict_inst(self, state, **kwargs):
        self.calls.append((state, kwargs))
        masks = np.zeros((self.n_masks, _H, _W), dtype=bool)
        masks[:, 2:5, 3:7] = True
        scores = np.array([0.3, 0.9][: self.n_masks], dtype=np.float32)
        low_res = np.zeros((self.n_masks, 4, 4), dtype=np.float32)
        return masks, scores, low_res


def _model_obj(predictor=None, n_masks: int = 2):
    processor = FakeProcessor()
    model = FakeModel(predictor=predictor, n_masks=n_masks)
    model_obj = {
        "processor": processor,
        "model": model,
        "device": torch.device("cpu"),
        "dtype": torch.float32,
    }
    return model_obj, processor, model


def _image() -> torch.Tensor:
    return torch.zeros(1, _H, _W, 3)


class TestClickToSegment:
    def test_product_click_uses_predict_inst_with_point_and_label(self):
        model_obj, processor, model = _model_obj()
        seg = seg_click_to_segment(model_obj, _image(), point=(3, 4), label=1)
        assert len(model.calls) == 1
        state, kwargs = model.calls[0]
        assert state is processor.states[0]
        assert kwargs["point_coords"].tolist() == [[3.0, 4.0]]
        assert kwargs["point_labels"].tolist() == [1]
        assert kwargs["box"] is None
        assert kwargs["multimask_output"] is True
        assert seg.confidence == pytest.approx(0.9)  # best of [0.3, 0.9]
        assert seg.mask.shape == (_H, _W)
        assert seg.category == "object"

    def test_core_click_uses_predict_inst_with_point_and_label(self):
        model_obj, processor, model = _model_obj()
        seg = core_click_to_segment(model_obj, _image(), point=(2, 2), label=0)
        assert len(model.calls) == 1
        state, kwargs = model.calls[0]
        assert state is processor.states[0]
        assert kwargs["point_coords"].tolist() == [[2.0, 2.0]]
        assert kwargs["point_labels"].tolist() == [0]
        assert seg.confidence == pytest.approx(0.9)

    def test_click_without_predictor_raises_value_error(self):
        model_obj, _, model = _model_obj(predictor=FakePredictor())
        model.inst_interactive_predictor = None
        with pytest.raises(ValueError, match="Interactive predictor not available"):
            seg_click_to_segment(model_obj, _image(), point=(1, 1))


class TestMultiObjectSelection:
    def test_product_multi_single_predict_inst_call_all_points(self):
        model_obj, processor, model = _model_obj()
        segs = seg_multi_object_selection(
            model_obj, _image(), points=[(1, 2), (5, 6)], labels=[1, 0]
        )
        assert len(model.calls) == 1  # existing one-call semantics preserved
        state, kwargs = model.calls[0]
        assert state is processor.states[0]
        assert kwargs["point_coords"].tolist() == [[1.0, 2.0], [5.0, 6.0]]
        assert kwargs["point_labels"].tolist() == [1, 0]
        assert kwargs["multimask_output"] is True
        assert len(segs) == 2
        assert segs[1].confidence == pytest.approx(0.9)

    def test_core_multi_single_predict_inst_call_all_points(self):
        model_obj, processor, model = _model_obj()
        segs = core_multi_object_selection(model_obj, _image(), points=[(4, 4)])
        assert len(model.calls) == 1
        state, kwargs = model.calls[0]
        assert state is processor.states[0]
        assert kwargs["point_coords"].tolist() == [[4.0, 4.0]]
        assert kwargs["point_labels"].tolist() == [1]  # default foreground
        assert len(segs) == 2


class TestSmartRefinement:
    def test_refinement_uses_predict_inst_box(self):
        model_obj, processor, model = _model_obj(n_masks=1)
        seg = Segment(
            id="s1",
            name="x",
            mask=torch.zeros(_H, _W),
            bbox=[1.0, 1.0, 5.0, 5.0],
            confidence=0.5,
        )
        out = seg_smart_refinement(model_obj, _image(), seg)
        assert len(model.calls) == 1
        state, kwargs = model.calls[0]
        assert state is processor.states[0]
        assert kwargs["point_coords"] is None
        assert kwargs["point_labels"] is None
        assert kwargs["box"].tolist() == [[1.0, 1.0, 5.0, 5.0]]
        assert kwargs["multimask_output"] is False
        assert out.mask.shape == (_H, _W)
        assert float(out.mask.sum()) == pytest.approx(3 * 4)

    def test_refinement_without_predictor_returns_segment_unchanged(self):
        model_obj, _, model = _model_obj()
        model.inst_interactive_predictor = None
        seg = Segment(
            id="s1",
            name="x",
            mask=torch.zeros(_H, _W),
            bbox=[0.0, 0.0, 1.0, 1.0],
            confidence=0.5,
        )
        assert seg_smart_refinement(model_obj, _image(), seg) is seg
        assert model.calls == []


class TestObjectTracking:
    def test_tracking_predict_inst_per_frame(self):
        model_obj, processor, model = _model_obj(n_masks=1)
        initial = Segment(
            id="t1",
            name="tracked",
            mask=torch.zeros(_H, _W),
            bbox=[0.0, 0.0, 2.0, 2.0],
            confidence=0.5,
        )
        results = seg_object_tracking(model_obj, [_image(), _image()], initial)
        assert [r["frame"] for r in results] == [0, 1]
        assert len(model.calls) == 2
        for i, (state, kwargs) in enumerate(model.calls):
            assert state is processor.states[i]
            assert kwargs["point_coords"] is None
            assert kwargs["multimask_output"] is False
            assert kwargs["box"] is not None
        assert all(r["mask_base64"] for r in results)
