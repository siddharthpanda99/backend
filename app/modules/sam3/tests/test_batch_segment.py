"""FU-39A: batch auto-layer segmentation (preset "Auto Layer Segmentation").

Covers the pure orchestration (``sam3.batch.run_batch_segmentation``),
the jobs executor (``sam3.auto_layer_segmentation`` kind, lifecycle
through a real ``JobService``), and the thin router submit
(``POST /sam3/batch-segment`` queued + sync).

Segmentation boundary is FAKED AT THE SERVICE BOUNDARY (labelled):
``segment_image`` is replaced on a real ``Sam3SessionService``
instance; real SAM3 inference needs a GPU/model build and is not run
in this unit lane (same discipline as test_segment_route.py). The
fake raises the real FU-28 ``InvalidImageError`` for non-PNG payloads
and otherwise returns the FU-27 contract shape (FU-33 cropped layer
fields, background, FU-34 ontology stub, FU-36 validation stub) so
per-item contract preservation is asserted, not assumed. Good items
are tiny PIL-synthesized PNGs; the corrupt item is PNG-labelled
garbage bytes.
"""

from __future__ import annotations

import asyncio
import base64
import io
import importlib
import json
import shutil
import time
import uuid

import pytest
from PIL import Image

from common_lib.modules.image_processing.sam3.batch import run_batch_segmentation
from common_lib.modules.image_processing.sam3.service import (
    InvalidImageError,
    Sam3SessionService,
)

sam3_router_module = importlib.import_module("app.modules.sam3.routes.router")
service_module = importlib.import_module(
    "common_lib.modules.image_processing.sam3.service"
)
job_executors = importlib.import_module("app.modules.sam3.runtime.job_executors")

_PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _png_data_url(color=(200, 30, 30), size=(8, 8)) -> str:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, format="PNG")
    return "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()


_CORRUPT_DATA_URL = (
    "data:image/png;base64," + base64.b64encode(b"not a png at all").decode()
)


def _fake_contract(width=8, height=8, mode="auto") -> dict:
    """FU-27/FU-33 contract-shaped stub result (service-boundary fake)."""
    return {
        "layers": [
            {
                "id": "scene_1",
                "name": "Object 1",
                "label": "Object 1",
                "kind": "image_object",
                "type": "image_object",
                "bbox": [1.0, 1.0, 5.0, 5.0],
                "bounds": {"x": 1.0, "y": 1.0, "width": 4.0, "height": 4.0},
                "category": "object",
                "role": "object",
                "tags": ["object"],
                "confidence": 0.87,
                "image_base64": "data:image/png;base64,AAA",
                "rgba_base64": "data:image/png;base64,AAA",
                "width": 4,
                "height": 4,
                "original_width": width,
                "original_height": height,
                "mask_base64": "data:image/png;base64,BBB",
                "mask_ref": "data:image/png;base64,BBB",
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
            "bbox": [0.0, 0.0, float(width), float(height)],
            "bounds": {
                "x": 0.0,
                "y": 0.0,
                "width": float(width),
                "height": float(height),
            },
            "category": "background",
            "role": "background",
            "tags": [],
            "image_base64": "data:image/png;base64,CCC",
            "rgba_base64": "data:image/png;base64,CCC",
            "mask_base64": "data:image/png;base64,DDD",
            "is_background": True,
            "provenance": {"method": "inpaint_telea"},
        },
        "count": 1,
        "original_width": width,
        "original_height": height,
        "mode": mode,
        "session_id": "sess_batch_fake",
        "input_normalization": {"source_format": "png", "width": width},
        "ocr": {"status": "unavailable", "note": "ocr_unavailable: fake"},
        "ontology": {"elements": [], "groups": []},
        "validation": {
            "reconstruction_error_pct": 1.5,
            "per_element": [{"id": "scene_1", "kind": "image_object"}],
            "method": "fake",
        },
    }


def _fake_segment_image(calls: list | None = None, **kwargs):
    """Service-boundary fake for segment_image (see module docstring)."""
    if calls is not None:
        calls.append(kwargs)
    image = kwargs.get("image_base64") or ""
    payload = image.split(",", 1)[-1] if "," in image else image
    try:
        raw = base64.b64decode(payload, validate=True)
    except Exception as exc:
        raise InvalidImageError("image_base64 is not valid base64 data") from exc
    if not raw.startswith(_PNG_MAGIC):
        raise InvalidImageError("image_base64 is not a decodable PNG/JPEG image")
    return _fake_contract(mode=kwargs.get("mode") or "auto")


def _service_with_fake_segment(calls: list | None = None) -> Sam3SessionService:
    """Real service (real batch_segment_images) with faked segment step."""
    svc = Sam3SessionService()
    svc.segment_image = lambda **kw: _fake_segment_image(calls, **kw)  # type: ignore[method-assign]
    return svc


def _three_items() -> list[dict]:
    return [
        {"id": "a", "filename": "good1.png", "image_data": _png_data_url()},
        {"id": "b", "filename": "corrupt.png", "image_data": _CORRUPT_DATA_URL},
        {
            "id": "c",
            "filename": "good2.png",
            "image_base64": _png_data_url(color=(30, 30, 200)),
        },
    ]


# ---------------------------------------------------------------------------
# Pure orchestration (sam3.batch)
# ---------------------------------------------------------------------------


def test_batch_partial_isolation_fu27_fields_preserved():
    progress: list[tuple[int, int]] = []
    result = run_batch_segmentation(
        _three_items(),
        _fake_segment_image,
        on_item=lambda done, total, _r: progress.append((done, total)),
    )
    assert result["status"] == "partial"
    assert result["total"] == 3
    assert result["succeeded"] == 2
    assert result["failed"] == 1
    assert result["skipped"] == 0
    assert progress == [(1, 3), (2, 3), (3, 3)]

    by_id = {item["item_id"]: item for item in result["items"]}
    assert by_id["a"]["status"] == "succeeded"
    assert by_id["c"]["status"] == "succeeded"
    # FU-27/FU-33 contract fields preserved per succeeded item.
    for item_id in ("a", "c"):
        item = by_id[item_id]
        layer = item["layers"][0]
        assert layer["kind"] == "image_object"
        assert layer["bbox"] == [1.0, 1.0, 5.0, 5.0]
        assert layer["width"] == 4 and layer["height"] == 4  # bbox-cropped dims
        assert layer["confidence"] == 0.87
        assert layer["provenance"]["method"] == "sam3_auto_scene_split"
        assert layer["mask_ref"] == layer["mask_base64"]
        assert item["background"]["kind"] == "background"
        assert item["background"]["is_background"] is True
        assert item["count"] == 1
        assert item["session_id"] == "sess_batch_fake"
        # FU-36 validation + FU-34 ontology ride along additively.
        assert item["validation"]["reconstruction_error_pct"] == 1.5
        assert item["ontology"] == {"elements": [], "groups": []}

    failed_item = by_id["b"]
    assert failed_item["status"] == "failed"
    assert failed_item["error"]["type"] == "invalid_image"
    assert "decodable" in failed_item["error"]["message"]
    assert "layers" not in failed_item


def test_batch_all_fail_completes_with_per_item_errors():
    items = [
        {"id": "x", "image_data": _CORRUPT_DATA_URL},
        {"id": "y", "filename": "no-image.png"},  # missing image ref
    ]
    result = run_batch_segmentation(items, _fake_segment_image)
    assert result["status"] == "failed"
    assert result["succeeded"] == 0
    assert result["failed"] == 2
    by_id = {item["item_id"]: item for item in result["items"]}
    assert by_id["x"]["error"]["type"] == "invalid_image"
    assert by_id["y"]["error"]["type"] == "missing_image"


def test_batch_empty_items_raises_value_error():
    with pytest.raises(ValueError):
        run_batch_segmentation([], _fake_segment_image)
    with pytest.raises(ValueError):
        run_batch_segmentation(None, _fake_segment_image)


def test_batch_magic_layers_mode_alias_maps_to_auto():
    calls: list = []
    result = run_batch_segmentation(
        [{"id": "a", "image_data": _png_data_url()}],
        lambda **kw: _fake_segment_image(calls, **kw),
        mode="magic_layers",
        threshold=0.5,
    )
    assert result["status"] == "completed"
    assert result["mode"] == "auto"
    assert calls[0]["mode"] == "auto"
    assert calls[0]["threshold"] == 0.5


def test_batch_unknown_mode_raises_value_error():
    with pytest.raises(ValueError):
        run_batch_segmentation(
            [{"id": "a", "image_data": _png_data_url()}],
            _fake_segment_image,
            mode="bogus",
        )


def test_batch_cancel_between_items_skips_remainder():
    state = {"cancel": False}

    def _on_item(done, _total, _r):
        if done >= 1:
            state["cancel"] = True

    result = run_batch_segmentation(
        _three_items(),
        _fake_segment_image,
        on_item=_on_item,
        should_cancel=lambda: state["cancel"],
    )
    assert result["status"] == "cancelled"
    assert result["succeeded"] == 1
    assert result["skipped"] == 2
    statuses = {item["item_id"]: item["status"] for item in result["items"]}
    assert statuses == {"a": "succeeded", "b": "skipped", "c": "skipped"}


# ---------------------------------------------------------------------------
# Jobs executor (kind registration + lifecycle through a real JobService)
# ---------------------------------------------------------------------------


class _FakeRecord:
    def __init__(self, params: dict):
        self.id = f"job_fu39a{uuid.uuid4().hex[:8]}"
        self._params = params

    def get_params(self):
        return self._params


def _cleanup_job_artifacts(job_id: str):
    from common_lib.modules.core_infrastructure.jobs.artifacts import job_dir

    shutil.rmtree(job_dir(job_id), ignore_errors=True)


def test_batch_executor_direct_writes_result_json(monkeypatch):
    monkeypatch.setattr(
        service_module, "get_sam3_service", lambda: _service_with_fake_segment()
    )
    record = _FakeRecord(
        {"items": _three_items(), "mode": "magic_layers", "threshold": 0.5}
    )
    progresses: list[float] = []
    try:
        out = job_executors.batch_segmentation_executor(
            record,
            check_cancel=lambda: False,
            report_progress=lambda p: progresses.append(p),
        )
        assert out["status"] == "success"
        refs = out["result_refs"]
        result_ref = next(r for r in refs if r.endswith("result.json"))
        with open(result_ref, encoding="utf-8") as fh:
            payload = json.load(fh)
        assert payload["status"] == "success"
        data = payload["data"]
        assert data["kind"] == "sam3.auto_layer_segmentation"
        assert data["status"] == "partial"
        assert data["succeeded"] == 2 and data["failed"] == 1
        assert data["items"][1]["error"]["type"] == "invalid_image"
        # Progress: monotonic, spans item completions, ends near-full.
        assert progresses[0] == 10.0
        assert progresses == sorted(progresses)
        assert progresses[-1] == 97.0
    finally:
        _cleanup_job_artifacts(record.id)


def test_batch_executor_missing_items_is_error_result(monkeypatch):
    monkeypatch.setattr(
        service_module, "get_sam3_service", lambda: _service_with_fake_segment()
    )
    record = _FakeRecord({})
    try:
        out = job_executors.batch_segmentation_executor(
            record,
            check_cancel=lambda: False,
            report_progress=lambda _p: None,
        )
        assert out["status"] == "error"
    finally:
        _cleanup_job_artifacts(record.id)


def test_batch_job_lifecycle_through_job_service(monkeypatch):
    """Registered kind runs end-to-end: queued -> completed at 100%."""
    from common_lib.modules.core_infrastructure.jobs.service import JobService

    monkeypatch.setattr(
        service_module, "get_sam3_service", lambda: _service_with_fake_segment()
    )
    svc = JobService()
    svc.register_executor(
        job_executors.BATCH_SEGMENTATION_KIND,
        job_executors.batch_segmentation_executor,
        device="cpu",  # test registration; production is gpu (see executor spec)
        timeout=120.0,
    )
    record = svc.submit(
        job_executors.BATCH_SEGMENTATION_KIND,
        params={"items": _three_items(), "mode": "magic_layers", "threshold": 0.5},
    )
    job_id = str(record.id)
    try:
        deadline = time.time() + 30.0
        final = None
        while time.time() < deadline:
            final = svc.get(job_id)
            if final is not None and str(final.status) in (
                "completed",
                "failed",
                "cancelled",
            ):
                break
            time.sleep(0.1)
        assert final is not None
        assert str(final.status) == "completed"
        assert float(final.progress) == 100.0
        refs = [str(r) for r in (final.get_result_refs() or [])]
        result_ref = next(r for r in refs if r.endswith("result.json"))
        with open(result_ref, encoding="utf-8") as fh:
            payload = json.load(fh)
        data = payload["data"]
        assert data["kind"] == "sam3.auto_layer_segmentation"
        assert data["status"] == "partial"
        assert [i["status"] for i in data["items"]] == [
            "succeeded",
            "failed",
            "succeeded",
        ]
    finally:
        _cleanup_job_artifacts(job_id)


def test_batch_kind_registered_by_ensure_function():
    assert job_executors.BATCH_SEGMENTATION_KIND == "sam3.auto_layer_segmentation"
    assert job_executors.ensure_sam3_executors_registered() is True


# ---------------------------------------------------------------------------
# Router (queued submit + sync inline + empty-items 400)
# ---------------------------------------------------------------------------


class _FakeJobRecord:
    id = "job_routerfake1"
    status = "queued"
    kind = job_executors.BATCH_SEGMENTATION_KIND
    progress = 0.0
    error = None

    def get_result_refs(self):
        return []


def test_batch_route_queued_submits_batch_kind(monkeypatch):
    captured: dict = {}

    class _FakeJobs:
        def submit(self, kind, params=None, timeout=None):
            captured["kind"] = kind
            captured["params"] = params
            captured["timeout"] = timeout
            return _FakeJobRecord()

    monkeypatch.setattr(sam3_router_module, "_ensure_sam3_jobs", lambda: _FakeJobs())
    req = sam3_router_module.BatchSegmentRequest(
        items=[
            sam3_router_module.BatchSegmentItem(id="a", image_data=_png_data_url()),
            sam3_router_module.BatchSegmentItem(id="b", image_data=_CORRUPT_DATA_URL),
            sam3_router_module.BatchSegmentItem(id="c", image_data=_png_data_url()),
        ],
        mode="magic_layers",
        threshold=0.5,
        model="sam3",
    )
    response = asyncio.run(sam3_router_module.batch_segment(req))
    assert response.status == "queued"
    assert response.data["job_id"] == "job_routerfake1"
    assert captured["kind"] == "sam3.auto_layer_segmentation"
    assert captured["timeout"] == 300.0 * 3 + 120.0
    assert len(captured["params"]["items"]) == 3
    assert captured["params"]["items"][0]["image_data"].startswith("data:image/png")
    assert captured["params"]["mode"] == "magic_layers"


def test_batch_route_sync_runs_inline_partial(monkeypatch):
    monkeypatch.setattr(
        sam3_router_module,
        "get_sam3_service",
        lambda: _service_with_fake_segment(),
    )
    req = sam3_router_module.BatchSegmentRequest(
        items=[
            sam3_router_module.BatchSegmentItem(
                id="a", filename="good1.png", image_data=_png_data_url()
            ),
            sam3_router_module.BatchSegmentItem(
                id="b", filename="corrupt.png", image_data=_CORRUPT_DATA_URL
            ),
            sam3_router_module.BatchSegmentItem(
                id="c", filename="good2.png", image_data=_png_data_url()
            ),
        ],
        mode="magic_layers",
        threshold=0.5,
    )
    response = asyncio.run(sam3_router_module.batch_segment(req, sync=True))
    assert response.status == "partial"
    data = response.data
    assert data["status"] == "partial"
    assert data["succeeded"] == 2 and data["failed"] == 1
    assert data["items"][0]["layers"][0]["kind"] == "image_object"
    assert data["items"][1]["error"]["type"] == "invalid_image"


def test_batch_route_empty_items_is_400():
    from fastapi import HTTPException

    req = sam3_router_module.BatchSegmentRequest(items=[])
    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(sam3_router_module.batch_segment(req))
    assert excinfo.value.status_code == 400
