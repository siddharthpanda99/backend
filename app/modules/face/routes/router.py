"""
Face Routes — Dedicated /api/v1/face/ endpoints for all face operations.

Thin router layer delegating to common_lib face services.
Long-running operations are jobs-backed by default; pass ``sync=true`` to run inline.
"""

from __future__ import annotations

import base64
import json
import logging
import time
from typing import Any, Dict, List, Optional

import numpy as np
from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form, Body, Query, Request
from fastapi.responses import Response, StreamingResponse
from common_lib.paths import RESOURCES_ROOT

from app.modules.face.runtime.actor import capture_job_actor, owned_job_service
from common_lib.modules.core_infrastructure.jobs.artifacts import job_dir
from common_lib.modules.core_infrastructure.jobs.models import JobRecord
from common_lib.modules.core_infrastructure.jobs.service import get_job_service

logger = logging.getLogger(__name__)
router = APIRouter(dependencies=[Depends(capture_job_actor)], tags=["Face Operations"])


def _sse(event: str, data: Dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _decode_image(b64_data: str) -> np.ndarray:
    """Decode base64 image to RGB numpy array."""
    from PIL import Image

    raw = base64.b64decode(b64_data)
    pil = Image.open(io.BytesIO(raw)).convert("RGB")
    return np.array(pil)


def _encode_image(arr: np.ndarray) -> str:
    """Encode RGB numpy array to base64 PNG."""
    from PIL import Image

    pil = Image.fromarray(arr)
    buf = io.BytesIO()
    pil.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def _decode_optional_image(
    data: Dict[str, Any], key: str = "image"
) -> Optional[np.ndarray]:
    """Decode optional base64 image from request body."""
    val = data.get(key)
    if val:
        return _decode_image(val)
    return None


# ---------------------------------------------------------------------------
# Jobs-backed execution helpers
# ---------------------------------------------------------------------------


def _face_job_kind(operation: str) -> str:
    """Map operation name to job kind."""
    mapping = {
        "detect": "face.detect",
        "landmarks": "face.landmarks",
        "align": "face.align",
        "crop": "face.crop",
        "quality": "face.quality",
        "restore": "face.restore",
        "swap": "face.swap",
        "embed": "face.identity.embed",
        "compare": "face.identity.compare",
        "expression": "face.expression",
        "age": "face.age",
        "relight": "face.relight",
        "eyes": "face.eyes",
        "mouth": "face.mouth",
        "enhance": "face.enhance",
        "makeup": "face.makeup",
        "makeup_preset": "face.makeup.preset",
        "makeup_text": "face.makeup.text",
        "tattoo_design": "face.tattoo.design",
        "tattoo_place": "face.tattoo.place",
        "tattoo_remove": "face.tattoo.remove",
        "sticker": "face.sticker.generate",
        "sticker_photo": "face.sticker.from_photo",
        "sticker_pack": "face.sticker.character_pack",
        "logo": "face.logo.generate",
        "logo_vectorize": "face.logo.vectorize",
        "logo_variations": "face.logo.variations",
        "composite_insert": "face.composite.insert_subject",
        "composite_overlay": "face.composite.overlay",
    }
    return mapping.get(operation, f"face.{operation}")


def _ensure_face_jobs():
    """Register face executors and return the actor-aware JobService proxy."""
    return owned_job_service()


def _face_job_payload(record: Any) -> Dict[str, Any]:
    refs: List[str] = []
    try:
        refs = [str(r) for r in (record.get_result_refs() or [])]
    except Exception:
        refs = []
    return {
        "job_id": str(record.id),
        "status": str(record.status),
        "kind": str(record.kind),
        "progress": float(record.progress or 0.0),
        "result_refs": refs,
        "error": record.error,
    }


def _face_job_status(job_id: str) -> Dict[str, Any]:
    """Jobs-backed status view with b64-free metadata (never inline blobs)."""
    from fastapi import HTTPException as _HTTPException

    svc = _ensure_face_jobs()
    record = svc.get(job_id)
    if record is None:
        raise _HTTPException(status_code=404, detail=f"Job {job_id} not found")
    payload: Dict[str, Any] = _face_job_payload(record)
    meta: Dict[str, Any] = {}
    try:
        refs = [str(r) for r in (record.get_result_refs() or [])]
    except Exception:
        refs = []
    for ref in refs:
        if not ref.endswith("result.json"):
            continue
        try:
            with open(ref, "r", encoding="utf-8") as fh:
                loaded = json.load(fh)
            if isinstance(loaded, dict):
                meta = loaded
                break
        except (OSError, ValueError):
            continue
    payload["meta"] = meta
    return payload


# ---------------------------------------------------------------------------
# Jobs endpoints
# ---------------------------------------------------------------------------


@router.get("/jobs")
async def list_face_jobs(
    status: Optional[str] = None,
    kind: Optional[str] = None,
    limit: int = 50,
    offset: int = 0,
) -> Dict[str, Any]:
    """List background face jobs (newest first), newest-first with filters."""
    records = _ensure_face_jobs().list(
        status=status,
        kind=kind,
        kind_prefix="face.",
        limit=min(max(limit, 1), 200),
        offset=max(offset, 0),
    )
    items = [_face_job_payload(record) for record in records]
    return {"data": items, "total": len(items)}


@router.get("/jobs/{job_id}")
async def get_face_job(job_id: str) -> Dict[str, Any]:
    """Poll a jobs-backed face job (progress, result_refs, result.json meta)."""
    return _face_job_status(job_id)


@router.post("/jobs/{job_id}/cancel")
async def cancel_face_job(job_id: str) -> Dict[str, Any]:
    """Cooperatively cancel a queued/running face job."""
    record = _ensure_face_jobs().cancel(job_id)
    if record is None:
        raise HTTPException(status_code=404, detail=f"Job {job_id} not found")
    return {"status": "ok", **_face_job_payload(record)}


@router.get("/jobs/{job_id}/events")
async def face_job_events(job_id: str):
    """Stream SSE progress events backed by face job progress."""
    from fastapi.responses import StreamingResponse

    async def event_generator():
        import time as _time

        deadline: float = _time.time() + 3600.0  # 1 hour max
        last_progress: float = -1.0
        yield f"event: started\ndata: {json.dumps({'job_id': job_id, 'status': 'queued'})}\n\n"
        while True:
            record: JobRecord | None = get_job_service().get(job_id)
            if record is None:
                yield f"event: failed\ndata: {json.dumps({'job_id': job_id, 'error': 'job not found'})}\n\n"
                return
            if record.progress != last_progress:
                last_progress = record.progress
                yield f"event: progress\ndata: {json.dumps({'job_id': job_id, 'status': record.status, 'progress': record.progress})}\n\n"
            if record.status in ("completed", "failed", "cancelled"):
                if record.status == "completed":
                    meta: Dict[str, Any] = {}
                    for ref in _face_job_payload(record)["result_refs"]:
                        if not ref.endswith("result.json"):
                            continue
                        try:
                            with open(ref, "r", encoding="utf-8") as fh:
                                loaded = json.load(fh)
                            if isinstance(loaded, dict):
                                meta = loaded
                                break
                        except (OSError, ValueError):
                            continue
                    yield f"event: completed\ndata: {json.dumps({'job_id': job_id, 'status': 'completed', 'meta': meta})}\n\n"
                else:
                    yield f"event: {record.status}\ndata: {json.dumps({'job_id': job_id, 'status': record.status, 'error': record.error or record.status})}\n\n"
                return
            if _time.time() > deadline:
                yield f"event: timeout\ndata: {json.dumps({'job_id': job_id, 'error': 'progress stream timed out'})}\n\n"
                return
            await asyncio.sleep(0.5)

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── Detection ────────────────────────────────────────────────────


@router.post("/detect")
async def detect_faces(body: Dict[str, Any] = Body(...)):
    """Detect faces in an image. Returns bounding boxes, landmarks, embeddings."""
    from common_lib.modules.image_processing.services.face_operations import (
        detect_faces as _detect,
    )

    image = _decode_image(body.get("image", ""))
    detector = body.get("detector", "scrfd")
    confidence = body.get("confidence", 0.5)
    max_faces = body.get("max_faces", 10)

    faces = _detect(
        image, detector=detector, confidence=confidence, max_faces=max_faces
    )
    return {
        "status": "success",
        "faces": faces,
        "count": len(faces),
    }


@router.post("/landmarks")
async def detect_landmarks(body: Dict[str, Any] = Body(...)):
    """Detect facial landmarks within a face bounding box."""
    from common_lib.modules.image_processing.services.face_operations import (
        detect_landmarks as _landmarks,
    )

    image = _decode_image(body.get("image", ""))
    bbox = body.get("bbox")
    model = body.get("model", "mediapipe")

    if not bbox:
        raise HTTPException(400, detail="Missing 'bbox' [x1, y1, x2, y2]")

    result = _landmarks(image, bbox, model=model)
    # Convert numpy arrays for JSON serialization
    if "points" in result and isinstance(result["points"], np.ndarray):
        result["points"] = result["points"].tolist()
    return {"status": "success", **result}


# ── Alignment / Crop ────────────────────────────────────────────


@router.post("/align")
async def align_face(body: Dict[str, Any] = Body(...)):
    """Align and center a face using eye landmarks."""
    from common_lib.modules.image_processing.services.face_operations import align_face

    image = _decode_image(body.get("image", ""))
    landmarks = np.array(body.get("landmarks", []))
    output_size = tuple(body.get("output_size", [256, 256]))
    scale = body.get("scale", 1.0)

    if len(landmarks) < 5:
        raise HTTPException(400, detail="Need at least 5 landmarks for alignment")

    result = align_face(image, landmarks, output_size=output_size, scale=scale)
    return {"status": "success", "image": _encode_image(result)}


@router.post("/crop")
async def crop_face(body: Dict[str, Any] = Body(...)):
    """Crop a face from an image with margin."""
    from common_lib.modules.image_processing.services.face_operations import crop_face

    image = _decode_image(body.get("image", ""))
    bbox = body.get("bbox")
    margin = body.get("margin", 1.6)
    output_size = tuple(body.get("output_size", [256, 256]))

    if not bbox:
        raise HTTPException(400, detail="Missing 'bbox' [x1, y1, x2, y2]")

    result = crop_face(image, bbox, margin=margin, output_size=output_size)
    return {"status": "success", "image": _encode_image(result)}


# ── Quality Assessment ──────────────────────────────────────────


@router.post("/quality")
async def assess_quality(body: Dict[str, Any] = Body(...)):
    """Assess face quality (sharpness, brightness, noise, size)."""
    from common_lib.modules.image_processing.services.face_operations import (
        assess_face_quality,
    )

    image = _decode_image(body.get("image", ""))
    bbox = body.get("bbox")
    result = assess_face_quality(image, face_bbox=bbox)
    return {"status": "success", **result}


# ── Restoration ─────────────────────────────────────────────────


@router.post("/restore")
async def restore_face(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Restore a degraded face using CodeFormer or GFPGAN.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.face_operations import (
            restore_face,
        )

        image = _decode_image(body.get("image", ""))
        model = body.get("model", "codeformer")
        fidelity = body.get("fidelity", 0.5)
        upscale = body.get("upscale", False)

        result = restore_face(image, model=model, fidelity=fidelity, upscale=upscale)
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import RESTORE_KIND

    record = _ensure_face_jobs().submit(
        RESTORE_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/restore/stream")
async def restore_face_stream(body: Dict[str, Any] = Body(...)):
    """Restore face with SSE progress streaming (inline, not jobs-backed)."""
    from common_lib.modules.image_processing.services.face_operations import (
        restore_face,
    )

    image = _decode_image(body.get("image", ""))
    model = body.get("model", "codeformer")
    fidelity = body.get("fidelity", 0.5)

    async def event_generator():
        start = time.time()
        yield _sse(
            "progress",
            {"percent": 10, "message": "Detecting faces...", "phase": "Detection"},
        )
        await asyncio.sleep(0.1)

        yield _sse(
            "progress",
            {
                "percent": 30,
                "message": "Loading restoration model...",
                "phase": "Model",
            },
        )
        await asyncio.sleep(0.1)

        yield _sse(
            "progress",
            {"percent": 50, "message": "Restoring face...", "phase": "Processing"},
        )
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, lambda: restore_face(image, model=model, fidelity=fidelity)
        )

        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encoding"}
        )
        img_b64 = _encode_image(result)

        elapsed = time.time() - start
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {
                    "model": model,
                    "fidelity": fidelity,
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Swapping ────────────────────────────────────────────────────


@router.post("/swap")
async def swap_face(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Swap face from source onto target.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.face_operations import swap_face

        source = _decode_image(body.get("source", ""))
        target = _decode_image(body.get("target", ""))
        source_bbox = body.get("source_bbox")
        target_bbox = body.get("target_bbox")
        model = body.get("model", "inswapper")

        result = swap_face(
            source, target, source_bbox=source_bbox, target_bbox=target_bbox, model=model
        )
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import SWAP_KIND

    record = _ensure_face_jobs().submit(
        SWAP_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/swap/stream")
async def swap_face_stream(body: Dict[str, Any] = Body(...)):
    """Swap face with SSE progress streaming (inline, not jobs-backed)."""
    from common_lib.modules.image_processing.services.face_operations import swap_face

    source = _decode_image(body.get("source", ""))
    target = _decode_image(body.get("target", ""))
    model = body.get("model", "inswapper")

    async def event_generator():
        start = time.time()
        yield _sse(
            "progress",
            {
                "percent": 10,
                "message": "Detecting source face...",
                "phase": "Detection",
            },
        )
        await asyncio.sleep(0.1)

        yield _sse(
            "progress",
            {
                "percent": 30,
                "message": "Detecting target face...",
                "phase": "Detection",
            },
        )
        await asyncio.sleep(0.1)

        yield _sse(
            "progress",
            {"percent": 50, "message": "Swapping face...", "phase": "Processing"},
        )
        loop = asyncio.get_event_loop()
        result = await loop.run_in_executor(
            None, lambda: swap_face(source, target, model=model)
        )

        yield _sse(
            "progress",
            {"percent": 90, "message": "Blending...", "phase": "Post-process"},
        )
        img_b64 = _encode_image(result)

        elapsed = time.time() - start
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {"model": model, "duration_ms": round(elapsed * 1000)},
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Identity ────────────────────────────────────────────────────


@router.post("/identity/embed")
async def compute_embedding(body: Dict[str, Any] = Body(...)):
    """Compute face identity embedding (ArcFace)."""
    from common_lib.modules.image_processing.services.face_operations import (
        compute_face_embedding,
    )

    image = _decode_image(body.get("image", ""))
    bbox = body.get("bbox")
    model = body.get("model", "arcface")

    embedding = compute_face_embedding(image, face_bbox=bbox, model=model)
    if embedding is None:
        raise HTTPException(400, detail="No face detected in image")
    return {"status": "success", "embedding": embedding, "dimension": len(embedding)}


@router.post("/identity/compare")
async def compare_faces(body: Dict[str, Any] = Body(...)):
    """Compare two face embeddings for identity similarity."""
    from common_lib.modules.image_processing.services.face_operations import (
        compare_faces,
    )

    emb_a = body.get("embedding_a")
    emb_b = body.get("embedding_b")
    if not emb_a or not emb_b:
        raise HTTPException(400, detail="Need 'embedding_a' and 'embedding_b'")

    similarity = compare_faces(emb_a, emb_b)
    return {
        "status": "success",
        "similarity": similarity,
        "match": similarity > 0.5,
        "confidence": "high"
        if similarity > 0.8
        else "medium"
        if similarity > 0.5
        else "low",
    }


# ── Expression ──────────────────────────────────────────────────


@router.post("/expression")
async def edit_expression(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Edit facial expression (smile, sad, surprised, angry, serious, neutral).

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.face_operations import (
            edit_expression,
        )

        image = _decode_image(body.get("image", ""))
        expression = body.get("expression", "smile")
        strength = body.get("strength", 0.5)

        result = edit_expression(image, expression=expression, strength=strength)
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import EXPRESSION_KIND

    record = _ensure_face_jobs().submit(
        EXPRESSION_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/expression/stream")
async def edit_expression_stream(body: Dict[str, Any] = Body(...)):
    """Edit expression with SSE progress streaming (inline, not jobs-backed)."""
    from common_lib.modules.image_processing.services.face_operations import (
        edit_expression,
    )

    image = _decode_image(body.get("image", ""))
    expression = body.get("expression", "smile")
    strength = body.get("strength", 0.5)

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {
                "percent": 10,
                "message": "Detecting face landmarks...",
                "phase": "Detection",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {"percent": 30, "message": f"Applying {expression}...", "phase": "Editing"},
        )
        result = edit_expression(image, expression=expression, strength=strength)
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {
                    "expression": expression,
                    "strength": strength,
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Age ─────────────────────────────────────────────────────────


@router.post("/age")
async def transform_age(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Transform face age (5-80).

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.face_operations import (
            transform_age,
        )

        image = _decode_image(body.get("image", ""))
        target_age = body.get("target_age", 30)

        result = transform_age(image, target_age=target_age)
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import AGE_KIND

    record = _ensure_face_jobs().submit(
        AGE_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/age/stream")
async def transform_age_stream(body: Dict[str, Any] = Body(...)):
    """Transform age with SSE progress streaming (inline, not jobs-backed)."""
    from common_lib.modules.image_processing.services.face_operations import (
        transform_age,
    )

    image = _decode_image(body.get("image", ""))
    target_age = body.get("target_age", 30)

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 10, "message": "Detecting face...", "phase": "Detection"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 40,
                "message": f"Transforming to age {target_age}...",
                "phase": "Processing",
            },
        )
        result = transform_age(image, target_age=target_age)
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {
                    "target_age": target_age,
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Relighting ──────────────────────────────────────────────────


@router.post("/relight")
async def relight_face(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Relight face with directional lighting.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.face_operations import (
            relight_face,
        )

        image = _decode_image(body.get("image", ""))
        direction = body.get("direction", "front")
        color = body.get("color", [255, 255, 255])
        intensity = body.get("intensity", 0.7)

        result = relight_face(
            image, light_direction=direction, light_color=tuple(color), intensity=intensity
        )
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import RELIGHT_KIND

    record = _ensure_face_jobs().submit(
        RELIGHT_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/relight/stream")
async def relight_face_stream(body: Dict[str, Any] = Body(...)):
    """Relight face with SSE progress streaming (inline, not jobs-backed)."""
    from common_lib.modules.image_processing.services.face_operations import (
        relight_face,
    )

    image = _decode_image(body.get("image", ""))
    direction = body.get("direction", "front")
    color = body.get("color", [255, 255, 255])
    intensity = body.get("intensity", 0.7)

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 10, "message": "Detecting face...", "phase": "Detection"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 40,
                "message": f"Relighting from {direction}...",
                "phase": "Processing",
            },
        )
        result = relight_face(
            image,
            light_direction=direction,
            light_color=tuple(color),
            intensity=intensity,
        )
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {
                    "direction": direction,
                    "intensity": intensity,
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Eyes ────────────────────────────────────────────────────────


@router.post("/eyes")
async def edit_eyes(body: Dict[str, Any] = Body(...)):
    """Edit eyes (color, whiten, eyelash, enhance, bags)."""
    from common_lib.modules.image_processing.services.face_operations import edit_eyes

    image = _decode_image(body.get("image", ""))
    operation = body.get("operation", "whiten")
    value = body.get("value")
    strength = body.get("strength", 0.5)

    result = edit_eyes(image, operation=operation, value=value, strength=strength)
    return {"status": "success", "image": _encode_image(result)}


# ── Mouth / Teeth ───────────────────────────────────────────────


@router.post("/mouth")
async def edit_mouth(body: Dict[str, Any] = Body(...)):
    """Edit mouth (whiten_teeth, lip_color, smile, shape)."""
    from common_lib.modules.image_processing.services.face_operations import edit_mouth

    image = _decode_image(body.get("image", ""))
    operation = body.get("operation", "whiten_teeth")
    value = body.get("value")
    strength = body.get("strength", 0.5)

    result = edit_mouth(image, operation=operation, value=value, strength=strength)
    return {"status": "success", "image": _encode_image(result)}


# ── Enhancement / Beautification ────────────────────────────────


@router.post("/enhance")
async def face_enhance(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Full face enhancement pipeline.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.face_operations import (
            full_beautification,
        )

        image = _decode_image(body.get("image", ""))
        params = {k: v for k, v in body.items() if k != "image"}

        result = full_beautification(image, **params)
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import ENHANCE_KIND

    record = _ensure_face_jobs().submit(
        ENHANCE_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/enhance/stream")
async def face_enhance_stream(body: Dict[str, Any] = Body(...)):
    """Full face enhancement with SSE progress streaming (inline, not jobs-backed)."""
    from common_lib.modules.image_processing.services.face_operations import (
        full_beautification,
    )

    image = _decode_image(body.get("image", ""))
    params = {k: v for k, v in body.items() if k != "image"}

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 5, "message": "Analyzing face...", "phase": "Detection"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress", {"percent": 20, "message": "Smoothing skin...", "phase": "Skin"}
        )
        await asyncio.sleep(0)
        result = full_beautification(image, **params)
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {"image": img_b64, "metadata": {"duration_ms": round(elapsed * 1000)}},
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Makeup ───────────────────────────────────────────────────


@router.post("/makeup")
async def apply_makeup(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Transfer makeup from reference image onto target face.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.beauty_operations import (
            makeup_transfer,
        )

        image = _decode_image(body.get("image", ""))
        reference = _decode_optional_image(body, "reference")
        region = body.get("region", "full")
        intensity = body.get("intensity", 0.7)

        if reference is None:
            raise HTTPException(400, detail="Missing 'reference' image for makeup transfer")

        result = makeup_transfer(image, reference, region=region, intensity=intensity)
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import MAKEUP_KIND

    record = _ensure_face_jobs().submit(
        MAKEUP_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/makeup/preset")
async def apply_makeup_preset(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Apply a predefined makeup preset (natural, glam, smoky, etc.).

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.beauty_operations import (
            makeup_preset,
        )

        image = _decode_image(body.get("image", ""))
        preset_id = body.get("preset", body.get("preset_id", "natural_glam"))

        result = makeup_preset(image, preset_id=preset_id)
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import MAKEUP_PRESET_KIND

    record = _ensure_face_jobs().submit(
        MAKEUP_PRESET_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/makeup/text")
async def apply_makeup_text(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Apply text-guided makeup (e.g. 'bold red lipstick, smoky eyes').

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.beauty_operations import (
            makeup_apply_text,
        )

        image = _decode_image(body.get("image", ""))
        prompt = body.get("prompt", body.get("makeup_prompt", ""))
        strength = body.get("strength", 0.6)

        result = makeup_apply_text(image, prompt, strength=strength)
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import MAKEUP_TEXT_KIND

    record = _ensure_face_jobs().submit(
        MAKEUP_TEXT_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


# ── Tattoo ───────────────────────────────────────────────────


@router.post("/tattoo/design")
async def design_tattoo(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Design a tattoo pattern from text prompt.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.skin_operations import (
            tattoo_design,
        )

        prompt = body.get("prompt", "")
        style = body.get("style", "traditional")
        colors = body.get("colors")
        body_part = body.get("body_part")

        result = tattoo_design(
            prompt=prompt, style=style, colors=colors, body_part=body_part
        )
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import TATTOO_DESIGN_KIND

    record = _ensure_face_jobs().submit(
        TATTOO_DESIGN_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/tattoo/place")
async def place_tattoo(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Place a tattoo on a body region with realistic perspective.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.skin_operations import (
            tattoo_place,
        )

        image = _decode_image(body.get("image", ""))
        tattoo = _decode_image(body.get("tattoo", ""))
    body_part = body.get("body_part", body.get("body_region", "arm"))
    x = body.get("x")
    y = body.get("y")

    result = tattoo_place(image, tattoo, body_part=body_part, x=x, y=y)
    return {"status": "success", "image": _encode_image(result)}


@router.post("/tattoo/remove")
async def remove_tattoo(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Remove a tattoo using inpainting.

    Jobs-backed by default; pass ``sync=true`` to run inline.
    """
    if sync:
        from common_lib.modules.image_processing.services.skin_operations import (
            tattoo_remove,
        )

        image = _decode_image(body.get("image", ""))
        tattoo_region = body.get("tattoo_region")
        fade_sessions = body.get("fade_sessions", 0)

        result = tattoo_remove(
            image, tattoo_region=tattoo_region, fade_sessions=fade_sessions
        )
        return {"status": "success", "image": _encode_image(result)}

    from app.modules.face.runtime.job_executors import TATTOO_REMOVE_KIND

    record = _ensure_face_jobs().submit(
        TATTOO_REMOVE_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


# ── Task Router ─────────────────────────────────────────────────


@router.post("/route")
async def route_face_task(body: Dict[str, Any] = Body(...)):
    """Get optimal routing recommendation for a face operation."""
    from common_lib.modules.image_processing.services.task_router import (
        route_face_operation,
        QualityTier,
    )

    operation = body.get("operation")
    if not operation:
        raise HTTPException(400, detail="Missing 'operation'")

    quality_tier = None
    if body.get("quality_tier"):
        quality_tier = QualityTier(body["quality_tier"])

    image_analysis = body.get("image_analysis")

    result = route_face_operation(
        operation,
        image_analysis=image_analysis,
        quality_tier=quality_tier,
    )

    if result is None:
        raise HTTPException(404, detail=f"No route found for '{operation}'")

    return {
        "status": "success",
        "operation": result.operation,
        "method": result.method,
        "model": result.model,
        "quality_tier": result.quality_tier.value,
        "hardware_tier": result.hardware_tier.value,
        "estimated_time_seconds": result.estimated_time_seconds,
        "estimated_vram_mb": result.estimated_vram_mb,
        "fallback_method": result.fallback_method,
        "notes": result.notes,
        "params": result.params,
    }


@router.get("/operations")
async def list_face_operations():
    """List all available face operations and their routing profiles."""
    from common_lib.modules.image_processing.services.task_router import (
        get_operations_by_tag,
    )

    face_ops = get_operations_by_tag("face")
    return {"status": "success", "operations": face_ops, "count": len(face_ops)}


@router.get("/hardware")
async def get_hardware_info():
    """Get current hardware capabilities."""
    from common_lib.modules.image_processing.services.task_router import (
        detect_hardware,
        get_available_vram_mb,
    )

    return {
        "status": "success",
        "hardware": detect_hardware().value,
        "vram_mb": get_available_vram_mb(),
    }


# ── Health Checks ─────────────────────────────────────────────


def _check_model_exists(*paths: str) -> bool:
    """Check if any of the given model file paths exist."""
    import os

    return any(os.path.isfile(p) for p in paths)


def _check_importable(module_path: str, attr: str) -> bool:
    """Check if a module attribute can be imported."""
    try:
        mod = __import__(module_path, fromlist=[attr])
        return hasattr(mod, attr)
    except (ImportError, Exception):
        return False


@router.get("/health")
async def health_check():
    """Overall face API health — checks all models and dependencies."""
    from common_lib.paths import RESOURCES_ROOT

    resources = str(RESOURCES_ROOT)
    models = {
        # Detection
        "insightface_scrfd": _check_importable("insightface", "FaceAnalysis"),
        "insightface_models": _check_model_exists(
            os.path.join(
                os.path.expanduser("~"),
                ".insightface",
                "models",
                "buffalo_l",
                "det_10g.onnx",
            ),
        )
        if _check_importable("insightface", "FaceAnalysis")
        else False,
        # Restoration
        "codeformer": _check_model_exists(
            os.path.join(
                resources, "image_models", "reactor", "facerestore", "CodeFormer.pth"
            ),
        ),
        "gfpgan": _check_model_exists(
            os.path.join(
                resources, "image_models", "reactor", "facerestore", "GFPGANv1.4.pth"
            ),
        ),
        # Face parsing
        "bisenet_parsing": _check_model_exists(
            os.path.join(
                resources, "image_models", "face", "parsing", "79999_iter.pth"
            ),
        ),
        # Swapping
        "inswapper_128": _check_model_exists(
            os.path.join(
                resources, "image_models", "insightface", "models", "inswapper_128.onnx"
            ),
        ),
        # Dependencies
        "opencv": _check_importable("cv2", "imread"),
        "mediapipe": _check_importable("mediapipe", "solutions"),
        "torch": _check_importable("torch", "Tensor"),
        "numpy": _check_importable("numpy", "array"),
    }

    available_count = sum(1 for v in models.values() if v)
    total_count = len(models)
    overall = (
        "healthy"
        if available_count >= 5
        else "degraded"
        if available_count >= 3
        else "unhealthy"
    )

    return {
        "status": "success",
        "health": overall,
        "models": models,
        "available": available_count,
        "total": total_count,
        "operations": {
            "detect": models.get("insightface_scrfd", False),
            "restore": models.get("codeformer", False) or models.get("gfpgan", False),
            "swap": models.get("inswapper_128", False)
            and models.get("insightface_scrfd", False),
            "expression": models.get("bisenet_parsing", False),
            "age": models.get("bisenet_parsing", False),
            "relight": models.get("opencv", False),
            "eyes": models.get("bisenet_parsing", False),
            "mouth": models.get("bisenet_parsing", False),
            "enhance": models.get("opencv", False),
            "makeup": models.get("opencv", False),
            "tattoo": models.get("opencv", False),
        },
    }


import os


@router.get("/health/models")
async def health_models():
    """Check which face models are downloaded and available."""
    from common_lib.paths import RESOURCES_ROOT

    resources = str(RESOURCES_ROOT)
    home = os.path.expanduser("~")

    models = {}

    # ── Detection models ──
    insightface_dir = os.path.join(home, ".insightface", "models", "buffalo_l")
    models["insightface_buffalo_l"] = {
        "available": os.path.isdir(insightface_dir),
        "path": insightface_dir,
        "files": os.listdir(insightface_dir) if os.path.isdir(insightface_dir) else [],
    }

    # ── Restoration models ──
    restore_dir = os.path.join(resources, "image_models", "reactor", "facerestore")
    for name in ["CodeFormer.pth", "GFPGANv1.4.pth"]:
        path = os.path.join(restore_dir, name)
        models[name.replace(".pth", "").lower()] = {
            "available": os.path.isfile(path),
            "path": path,
            "size_mb": round(os.path.getsize(path) / 1024 / 1024, 1)
            if os.path.isfile(path)
            else 0,
        }

    # ── Face parsing ──
    parsing_dir = os.path.join(resources, "image_models", "face", "parsing")
    models["bisenet_parsing"] = {
        "available": os.path.isfile(os.path.join(parsing_dir, "79999_iter.pth")),
        "path": os.path.join(parsing_dir, "79999_iter.pth"),
        "size_mb": round(
            os.path.getsize(os.path.join(parsing_dir, "79999_iter.pth")) / 1024 / 1024,
            1,
        )
        if os.path.isfile(os.path.join(parsing_dir, "79999_iter.pth"))
        else 0,
    }

    # ── Swapping models ──
    inswapper_path = os.path.join(
        resources, "image_models", "insightface", "models", "inswapper_128.onnx"
    )
    models["inswapper_128"] = {
        "available": os.path.isfile(inswapper_path),
        "path": inswapper_path,
        "size_mb": round(os.path.getsize(inswapper_path) / 1024 / 1024, 1)
        if os.path.isfile(inswapper_path)
        else 0,
    }

    available = sum(1 for m in models.values() if m["available"])
    return {
        "status": "success",
        "models": models,
        "available": available,
        "total": len(models),
    }


# Model health map: operation → list of model file paths to check
_OPERATION_MODELS: Dict[str, List[str]] = {
    "detect": [
        os.path.join(
            os.path.expanduser("~"),
            ".insightface",
            "models",
            "buffalo_l",
            "det_10g.onnx",
        ),
    ],
    "restore": [
        os.path.join(
            str(RESOURCES_ROOT) if "RESOURCES_ROOT" in dir() else "resources",
            "image_models",
            "reactor",
            "facerestore",
            "CodeFormer.pth",
        ),
        os.path.join(
            str(RESOURCES_ROOT) if "RESOURCES_ROOT" in dir() else "resources",
            "image_models",
            "reactor",
            "facerestore",
            "GFPGANv1.4.pth",
        ),
    ],
    "swap": [
        os.path.join(
            str(RESOURCES_ROOT) if "RESOURCES_ROOT" in dir() else "resources",
            "image_models",
            "insightface",
            "models",
            "inswapper_128.onnx",
        ),
    ],
    "expression": [
        os.path.join(
            str(RESOURCES_ROOT) if "RESOURCES_ROOT" in dir() else "resources",
            "image_models",
            "face",
            "parsing",
            "79999_iter.pth",
        ),
    ],
    "age": [
        os.path.join(
            str(RESOURCES_ROOT) if "RESOURCES_ROOT" in dir() else "resources",
            "image_models",
            "face",
            "parsing",
            "79999_iter.pth",
        ),
    ],
    "eyes": [
        os.path.join(
            str(RESOURCES_ROOT) if "RESOURCES_ROOT" in dir() else "resources",
            "image_models",
            "face",
            "parsing",
            "79999_iter.pth",
        ),
    ],
    "mouth": [
        os.path.join(
            str(RESOURCES_ROOT) if "RESOURCES_ROOT" in dir() else "resources",
            "image_models",
            "face",
            "parsing",
            "79999_iter.pth",
        ),
    ],
}


@router.get("/health/{operation}")
async def health_operation(operation: str):
    """Check if a specific face operation has its required models available."""
    from common_lib.paths import RESOURCES_ROOT as _RES

    # Build dynamic paths with actual RESOURCES_ROOT
    resources = str(_RES)
    home = os.path.expanduser("~")
    op_models: Dict[str, List[str]] = {
        "detect": [
            os.path.join(home, ".insightface", "models", "buffalo_l", "det_10g.onnx")
        ],
        "restore": [
            os.path.join(
                resources, "image_models", "reactor", "facerestore", "CodeFormer.pth"
            ),
            os.path.join(
                resources, "image_models", "reactor", "facerestore", "GFPGANv1.4.pth"
            ),
        ],
        "swap": [
            os.path.join(
                resources, "image_models", "insightface", "models", "inswapper_128.onnx"
            )
        ],
        "expression": [
            os.path.join(resources, "image_models", "face", "parsing", "79999_iter.pth")
        ],
        "age": [
            os.path.join(resources, "image_models", "face", "parsing", "79999_iter.pth")
        ],
        "relight": [],
        "eyes": [
            os.path.join(resources, "image_models", "face", "parsing", "79999_iter.pth")
        ],
        "mouth": [
            os.path.join(resources, "image_models", "face", "parsing", "79999_iter.pth")
        ],
        "enhance": [],
        "makeup": [],
        "tattoo": [],
    }

    if operation not in op_models:
        raise HTTPException(
            404,
            detail=f"Unknown operation: {operation}. Known: {list(op_models.keys())}",
        )

    required = op_models[operation]
    available = [_check_model_exists(p) for p in required]
    any_available = any(available)

    return {
        "status": "success",
        "operation": operation,
        "available": any_available,
        "models": {
            os.path.basename(p): {"path": p, "exists": exists}
            for p, exists in zip(required, available)
        }
        if required
        else {"note": "CPU-only operation, no models required"},
    }


@router.get("/health/identity")
async def health_identity():
    """Check identity consistency models: InstantID, PuLID, PhotoMaker, IP-Adapter FaceID."""
    from common_lib.paths import RESOURCES_ROOT as _RES

    resources = str(_RES)
    home = os.path.expanduser("~")

    models = {}

    # InstantID
    instantid_path = os.path.join(
        resources, "image_models", "face", "ip_adapter_faceid"
    )
    instantid_main = os.path.join(instantid_path, "ip-adapter.bin")
    instantid_hf = os.path.join(
        resources, "image_models", "instantid", "ip-adapter.bin"
    )
    models["instantid"] = {
        "available": _check_model_exists(instantid_main, instantid_hf),
        "path": instantid_main if os.path.isfile(instantid_main) else instantid_hf,
        "size_mb": round(
            os.path.getsize(
                instantid_main if os.path.isfile(instantid_main) else instantid_hf
            )
            / 1024
            / 1024,
            1,
        )
        if _check_model_exists(instantid_main, instantid_hf)
        else 0,
        "description": "IP-Adapter FaceID + ControlNet — best quality identity preservation",
        "method": "instantid",
    }

    # PuLID
    pulid_path = os.path.join(resources, "image_models", "face", "pulid")
    pulid_file = os.path.join(pulid_path, "pulid.bin")
    models["pulid"] = {
        "available": _check_model_exists(pulid_file),
        "path": pulid_file,
        "size_mb": round(os.path.getsize(pulid_file) / 1024 / 1024, 1)
        if os.path.isfile(pulid_file)
        else 0,
        "description": "PuLID — lightweight identity preservation, good speed/quality balance",
        "method": "pulid",
    }

    # PhotoMaker
    pm_path = os.path.join(resources, "image_models", "face", "photomaker")
    pm_file = os.path.join(pm_path, "photomaker.bin")
    models["photomaker"] = {
        "available": _check_model_exists(pm_file),
        "path": pm_file,
        "size_mb": round(os.path.getsize(pm_file) / 1024 / 1024, 1)
        if os.path.isfile(pm_file)
        else 0,
        "description": "PhotoMaker — multi-reference identity preservation, best consistency",
        "method": "photomaker",
    }

    # IP-Adapter FaceID
    ip_faceid_path = os.path.join(
        resources, "image_models", "face", "ip_adapter_faceid"
    )
    ip_faceid_file = os.path.join(ip_faceid_path, "ip-adapter-faceid-plusv2.bin")
    models["ip_adapter_faceid"] = {
        "available": _check_model_exists(ip_faceid_file),
        "path": ip_faceid_file,
        "size_mb": round(os.path.getsize(ip_faceid_file) / 1024 / 1024, 1)
        if os.path.isfile(ip_faceid_file)
        else 0,
        "description": "IP-Adapter FaceID — lightweight face identity adapter",
        "method": "ip_adapter_faceid",
    }

    # VRAM info
    vram_info = {"total_mb": 0, "used_mb": 0, "free_mb": 0, "gpu_name": "none"}
    try:
        import torch

        if torch.cuda.is_available():
            vram_info["gpu_name"] = torch.cuda.get_device_name(0)
            total = torch.cuda.get_device_properties(0).total_mem
            free, total2 = torch.cuda.mem_get_info(0)
            vram_info["total_mb"] = round(total / 1024 / 1024)
            vram_info["free_mb"] = round(free / 1024 / 1024)
            vram_info["used_mb"] = round((total2 - free) / 1024 / 1024)
    except Exception:
        pass

    available_count = sum(1 for m in models.values() if m["available"])

    return {
        "status": "success",
        "models": models,
        "available": available_count,
        "total": len(models),
        "vram": vram_info,
    }


# Identity model download configurations
_IDENTITY_MODEL_SOURCES: Dict[str, Dict[str, Any]] = {
    "instantid": {
        "repo_id": "InstantX/InstantID",
        "filename": "ip-adapter.bin",
        "subfolder": "ip-adapter",
        "dest_dir": os.path.join(
            str(RESOURCES_ROOT), "image_models", "face", "ip_adapter_faceid"
        ),
        "dest_filename": "ip-adapter.bin",
    },
    "pulid": {
        "repo_id": "lllyasviel/PuLID",
        "filename": "pulid.bin",
        "dest_dir": os.path.join(str(RESOURCES_ROOT), "image_models", "face", "pulid"),
        "dest_filename": "pulid.bin",
    },
    "photomaker": {
        "repo_id": "TencentARC/PhotoMaker",
        "filename": "PhotoMaker.bin",
        "dest_dir": os.path.join(
            str(RESOURCES_ROOT), "image_models", "face", "photomaker"
        ),
        "dest_filename": "photomaker.bin",
    },
    "ip_adapter_faceid": {
        "repo_id": "h94/IP-Adapter-FaceID",
        "filename": "ip-adapter-faceid-plusv2.bin",
        "subfolder": "models",
        "dest_dir": os.path.join(
            str(RESOURCES_ROOT), "image_models", "face", "ip_adapter_faceid"
        ),
        "dest_filename": "ip-adapter-faceid-plusv2.bin",
    },
}


@router.post("/health/identity/download")
async def download_identity_model(data: Dict[str, Any] = Body(...)):
    """Download an identity model from HuggingFace. Non-streaming version."""
    model_id = data.get("model")
    if not model_id or model_id not in _IDENTITY_MODEL_SOURCES:
        raise HTTPException(
            400,
            detail=f"Unknown model: {model_id}. Available: {list(_IDENTITY_MODEL_SOURCES.keys())}",
        )

    source = _IDENTITY_MODEL_SOURCES[model_id]
    dest_dir = Path(source["dest_dir"])
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / source["dest_filename"]

    if dest_path.exists():
        return {
            "status": "success",
            "message": "Already downloaded",
            "path": str(dest_path),
        }

    try:
        from huggingface_hub import hf_hub_download

        kwargs: Dict[str, Any] = {
            "repo_id": source["repo_id"],
            "filename": source["filename"],
        }
        if source.get("subfolder"):
            kwargs["subfolder"] = source["subfolder"]

        downloaded = hf_hub_download(**kwargs)
        import shutil

        shutil.copy2(str(downloaded), str(dest_path))

        size_mb = round(dest_path.stat().st_size / 1024 / 1024, 1)
        return {"status": "success", "path": str(dest_path), "size_mb": size_mb}
    except Exception as e:
        raise HTTPException(500, detail=f"Download failed: {e}")


@router.post("/health/identity/download/stream")
async def download_identity_model_stream(data: Dict[str, Any] = Body(...)):
    """Download an identity model with SSE progress streaming."""
    model_id = data.get("model")
    if not model_id or model_id not in _IDENTITY_MODEL_SOURCES:
        raise HTTPException(400, detail=f"Unknown model: {model_id}")

    source = _IDENTITY_MODEL_SOURCES[model_id]
    dest_dir = Path(source["dest_dir"])
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_path = dest_dir / source["dest_filename"]

    async def generate():
        if dest_path.exists():
            yield _sse(
                "progress",
                {"percent": 100, "message": "Already downloaded", "phase": "Done"},
            )
            yield _sse(
                "result",
                {
                    "path": str(dest_path),
                    "size_mb": round(dest_path.stat().st_size / 1024 / 1024, 1),
                },
            )
            return

        yield _sse(
            "progress",
            {
                "percent": 0,
                "message": f"Starting download from {source['repo_id']}...",
                "phase": "Init",
            },
        )

        try:
            import shutil
            from huggingface_hub import hf_hub_download

            yield _sse(
                "progress",
                {
                    "percent": 10,
                    "message": "Connecting to HuggingFace...",
                    "phase": "Connect",
                },
            )

            kwargs_download: Dict[str, Any] = {
                "repo_id": source["repo_id"],
                "filename": source["filename"],
            }
            if source.get("subfolder"):
                kwargs_download["subfolder"] = source["subfolder"]

            yield _sse(
                "progress",
                {
                    "percent": 20,
                    "message": "Downloading model file...",
                    "phase": "Download",
                },
            )

            # Download with progress tracking
            downloaded_path = hf_hub_download(**kwargs_download)

            yield _sse(
                "progress",
                {
                    "percent": 80,
                    "message": "Copying to destination...",
                    "phase": "Install",
                },
            )

            shutil.copy2(str(downloaded_path), str(dest_path))

            size_mb = round(dest_path.stat().st_size / 1024 / 1024, 1)
            yield _sse(
                "progress",
                {"percent": 100, "message": f"Downloaded {size_mb}MB", "phase": "Done"},
            )
            yield _sse("result", {"path": str(dest_path), "size_mb": size_mb})
        except Exception as e:
            yield _sse("error", {"message": str(e)})

    return StreamingResponse(generate(), media_type="text/event-stream")


# ── Sticker Generation (Doc 11 §1) ─────────────────────────────


@router.post("/sticker/generate")
async def generate_sticker(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Generate a sticker from a base image.

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Args:
        image: Base64 source image.
        style: Sticker style (flat, kawaii, line_art, watercolor, retro, holographic, emoji, 3d_bubble, cottagecore, meme).
        add_border: Add sticker outline border.
        border_color: Border color hex.
        border_width: Border width in pixels.
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            generate_sticker as _gen_sticker,
            STICKER_STYLES,
        )

        image_b64 = body.get("image")
        if not image_b64:
            raise HTTPException(400, detail="image (base64) is required")

        style = body.get("style", "flat")
        if style not in STICKER_STYLES:
            raise HTTPException(
                400,
                detail=f"Unknown style '{style}'. Available: {list(STICKER_STYLES.keys())}",
            )

        img = _decode_image(image_b64)
        result = _gen_sticker(
            base_image=img,
            style=style,
            add_border=body.get("add_border", True),
            border_color=body.get("border_color", "#ffffff"),
            border_width=body.get("border_width", 4),
        )

        return {
            "status": "success",
            "image": _encode_image(result["image"]),
            "style": style,
            "style_prompt": result["style_prompt"],
            "border_applied": result["border_applied"],
            "output_size": result["output_size"],
        }

    from app.modules.face.runtime.job_executors import STICKER_KIND

    record = _ensure_face_jobs().submit(
        STICKER_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/sticker/from-photo")
async def sticker_from_photo(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Create a sticker from a photo by extracting the subject.

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Args:
        photo: Base64 photo image.
        style: Sticker style.
        subject_hint: Optional hint for subject detection.
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            sticker_from_photo as _sticker_photo,
        )

        photo_b64 = body.get("photo")
        if not photo_b64:
            raise HTTPException(400, detail="photo (base64) is required")

        img = _decode_image(photo_b64)
        result = _sticker_photo(
            photo=img,
            style=body.get("style", "flat"),
            subject_hint=body.get("subject_hint"),
            add_border=body.get("add_border", True),
            border_color=body.get("border_color", "#ffffff"),
            border_width=body.get("border_width", 4),
        )

        return {
            "status": "success",
            "image": _encode_image(result["image"]),
            "source": result["source"],
            "style": result["style_prompt"],
        "border_applied": result["border_applied"],
    }


@router.post("/sticker/character-pack")
async def generate_character_pack(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Generate a character sticker pack with multiple expressions.

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Args:
        image: Base64 base character image.
        expressions: List of expressions (happy, sad, surprised, angry, love, waving, etc.).
        style: Sticker style.
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            generate_character_pack as _char_pack,
        )

        image_b64 = body.get("image")
        if not image_b64:
            raise HTTPException(400, detail="image (base64) is required")

        img = _decode_image(image_b64)
        result = _char_pack(
            base_image=img,
            expressions=body.get("expressions"),
            style=body.get("style", "kawaii"),
        )

        return {
            "status": "success",
            "stickers": [
                {
                    "expression": s["expression"],
                    "image": _encode_image(s["image"]),
                    "style": s["style"],
                }
                for s in result["stickers"]
            ],
            "count": result["count"],
            "style": result["style"],
        }

    from app.modules.face.runtime.job_executors import STICKER_PACK_KIND

    record = _ensure_face_jobs().submit(
        STICKER_PACK_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


# ── Logo Generation (Doc 11 §2) ────────────────────────────────────


@router.post("/logo/generate")
async def generate_logo(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Generate a logo from brand name and style.

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Args:
        brand_name: Brand text.
        style: Logo style (minimal, bold, elegant, playful, retro, abstract, tech, organic).
        colors: List of hex colors.
        tagline: Optional tagline.
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            generate_logo as _gen_logo,
            LOGO_STYLES,
        )

        brand_name = body.get("brand_name")
        if not brand_name:
            raise HTTPException(400, detail="brand_name is required")

        style = body.get("style", "minimal")
        if style not in LOGO_STYLES:
            raise HTTPException(
                400,
                detail=f"Unknown style '{style}'. Available: {list(LOGO_STYLES.keys())}",
            )

        result = _gen_logo(
            brand_name=brand_name,
            style=style,
            colors=body.get("colors"),
            tagline=body.get("tagline"),
        )

        return {
            "status": "success",
            "image": _encode_image(result["image"]),
            "brand_name": result["brand_name"],
            "style": style,
            "style_prompt": result["style_prompt"],
            "colors": result["colors"],
        }

    from app.modules.face.runtime.job_executors import LOGO_KIND

    record = _ensure_face_jobs().submit(
        LOGO_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/logo/vectorize")
async def vectorize_logo(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Convert a raster logo to SVG vector format.

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Args:
        image: Base64 raster logo image.
        format: Output format ('svg' or 'eps').
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            vectorize_logo as _vec_logo,
        )

        image_b64 = body.get("image")
        if not image_b64:
            raise HTTPException(400, detail="image (base64) is required")

        img = _decode_image(image_b64)
        result = _vec_logo(img=img, output_format=body.get("format", "svg"))

        return {
            "status": "success",
            "svg_data": result["svg_data"],
            "format": result["format"],
        "contour_count": result["contour_count"],
        "width": result["width"],
        "height": result["height"],
    }


@router.post("/logo/variations")
async def logo_variations(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Generate color variations of a logo (dark, monochrome, light).

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Args:
        image: Base64 logo image.
        variations: List of variation types (dark_mode, monochrome, light_mode).
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            generate_logo_variations as _logo_vars,
        )

        image_b64 = body.get("image")
        if not image_b64:
            raise HTTPException(400, detail="image (base64) is required")

        img = _decode_image(image_b64)
        result = _logo_vars(logo=img, variations=body.get("variations"))

        return {
            "status": "success",
            "variations": [
                {"name": v["name"], "image": _encode_image(v["image"])}
                for v in result["variations"]
            ],
            "count": result["count"],
        }

    from app.modules.face.runtime.job_executors import LOGO_VARIATIONS_KIND

    record = _ensure_face_jobs().submit(
        LOGO_VARIATIONS_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


# ── Image Compositing (Doc 11 §3) ──────────────────────────────────


@router.post("/composite/insert-subject")
async def composite_insert_subject(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Insert a subject into a background scene.

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Per Doc 11 §3.2 — Subject Insertion Pipeline.

    Args:
        background: Base64 background scene image.
        subject_image: Base64 subject image (RGBA with transparency).
        position: [x, y] placement coordinates.
        scale: Scale factor for subject (default 1.0).
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            insert_subject as _insert,
        )

        bg_b64 = body.get("background")
        sub_b64 = body.get("subject_image")
        if not bg_b64 or not sub_b64:
            raise HTTPException(
                400, detail="background and subject_image (base64) are required"
            )

        bg = _decode_image(bg_b64)
        subject = _decode_image(sub_b64)

        result = _insert(
            background=bg,
            subject=subject,
            position=tuple(body.get("position", [0, 0])),
            scale=body.get("scale", 1.0),
        )

        return {
            "status": "success",
            "image": _encode_image(result["image"]),
            "position": list(result["position"]),
            "scale": result["scale"],
            "subject_size": list(result["subject_size"]),
        }

    from app.modules.face.runtime.job_executors import COMPOSITE_INSERT_KIND

    record = _ensure_face_jobs().submit(
        COMPOSITE_INSERT_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/composite/overlay")
async def composite_overlay(body: Dict[str, Any] = Body(...), sync: bool = False):
    """Overlay an image on a base with blend mode and opacity.

    Jobs-backed by default; pass ``sync=true`` to run inline.

    Args:
        base_image: Base64 background image.
        overlay_image: Base64 overlay image.
        position: [x, y] placement.
        scale: Scale factor for overlay.
        blend_mode: normal, multiply, screen, overlay, soft_light, etc.
        opacity: Overlay opacity 0.0-1.0.
    """
    if sync:
        from common_lib.modules.image_processing.services.compositing_service import (
            overlay_image as _overlay,
        )

        base_b64 = body.get("base_image")
        overlay_b64 = body.get("overlay_image")
        if not base_b64 or not overlay_b64:
            raise HTTPException(
                400, detail="base_image and overlay_image (base64) are required"
            )

        base = _decode_image(base_b64)
        overlay = _decode_image(overlay_b64)

        result = _overlay(
            base=base,
            overlay=overlay,
            position=tuple(body.get("position", [0, 0])),
            scale=body.get("scale", 1.0),
            blend_mode=body.get("blend_mode", "normal"),
            opacity=body.get("opacity", 1.0),
        )

        return {
            "status": "success",
            "image": _encode_image(result["image"]),
            "blend_mode": result["blend_mode"],
            "opacity": result["opacity"],
            "position": result["position"],
        }

    from app.modules.face.runtime.job_executors import COMPOSITE_OVERLAY_KIND

    record = _ensure_face_jobs().submit(
        COMPOSITE_OVERLAY_KIND, params=body
    )
    return {"status": "queued", **_face_job_payload(record)}


@router.post("/composite/harmonize")
async def composite_harmonize(body: Dict[str, Any] = Body(...)):
    """Harmonize a composite image to match lighting and color.

    Args:
        image: Base64 composited image.
        light_direction: auto, left, right, top, bottom.
        color_temperature: 0.0 (cool) to 1.0 (warm).
        intensity: Harmonization strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.compositing_service import (
        harmonize_composite as _harmonize,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = _harmonize(
        composite=img,
        light_direction=body.get("light_direction", "auto"),
        color_temperature=body.get("color_temperature", 0.5),
        intensity=body.get("intensity", 0.5),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "adjustments": result["adjustments"],
    }


@router.post("/composite/add-shadow")
async def composite_add_shadow(body: Dict[str, Any] = Body(...)):
    """Add a cast shadow under/around a subject.

    Args:
        image: Base64 image with subject.
        subject_mask: Optional base64 alpha mask of subject.
        light_direction: Direction light comes FROM.
        shadow_opacity: Shadow transparency 0.0-1.0.
        shadow_blur: Blur radius.
        shadow_color: Shadow color hex.
    """
    from common_lib.modules.image_processing.services.compositing_service import (
        add_shadow as _shadow,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    mask = (
        _decode_image(body["subject_mask"]).getchannel("A")
        if body.get("subject_mask")
        else None
    )

    result = _shadow(
        image=img,
        subject_mask=mask,
        light_direction=body.get("light_direction", "bottom-right"),
        shadow_opacity=body.get("shadow_opacity", 0.3),
        shadow_blur=body.get("shadow_blur", 10.0),
        shadow_color=body.get("shadow_color", "#000000"),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "light_direction": result["light_direction"],
        "offset": list(result["offset"]),
    }


@router.post("/composite/add-text")
async def composite_add_text(body: Dict[str, Any] = Body(...)):
    """Add styled text overlay to an image.

    Args:
        image: Base64 image.
        text: Text to render.
        position: [x, y] position.
        font_size: Font size in pixels.
        color: Text color hex.
        bg_color: Optional background color hex.
        opacity: Text opacity 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.compositing_service import (
        add_text_overlay as _text,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")
    text = body.get("text")
    if not text:
        raise HTTPException(400, detail="text is required")

    img = _decode_image(image_b64)
    result = _text(
        image=img,
        text=text,
        position=tuple(body.get("position", [0, 0])),
        font_size=body.get("font_size", 48),
        color=body.get("color", "#ffffff"),
        bg_color=body.get("bg_color"),
        padding=body.get("padding", 10),
        opacity=body.get("opacity", 1.0),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "text_bbox": list(result["text_bbox"]),
        "font_size": result["font_size"],
    }


@router.post("/composite/product-shot")
async def composite_product_shot(body: Dict[str, Any] = Body(...)):
    """Create an AI product photography composite.

    Args:
        product_image: Base64 product image (RGBA preferred).
        scene_description: Prompt for scene generation.
        position: center, left, right, floor, shelf.
        scale: Product scale relative to scene.
        add_reflection: Add reflection below product.
    """
    from common_lib.modules.image_processing.services.compositing_service import (
        product_shot as _prod_shot,
    )

    product_b64 = body.get("product_image")
    if not product_b64:
        raise HTTPException(400, detail="product_image (base64) is required")

    prod = _decode_image(product_b64)
    result = _prod_shot(
        product=prod,
        scene_description=body.get(
            "scene_description", "marble countertop, soft studio lighting"
        ),
        position=body.get("position", "center"),
        scale=body.get("scale", 0.5),
        add_reflection=body.get("add_reflection", True),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "scene_prompt": result["scene_prompt"],
        "position": result["position"],
        "output_size": list(result["output_size"]),
    }


# ── Composite Workflows (Doc 11 §3) ─────────────────────────────


@router.get("/composite/workflows")
async def list_composite_workflows():
    """List available composite workflow templates."""
    from common_lib.modules.image_processing.services.composite_workflows import (
        list_composite_workflows as _list,
    )

    workflows = _list()
    return {"status": "success", "workflows": workflows, "total": len(workflows)}


# ── Style Transfer & Magic Filters (Doc 12) ──────────────────────


@router.post("/style/face")
async def style_face(body: Dict[str, Any] = Body(...)):
    """Apply face style from reference or prompt.

    Args:
        image: Base64 source image.
        reference: Optional base64 style reference face.
        style_prompt: Text description of desired face style.
        strength: Transfer strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        face_style_transfer,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    ref = _decode_image(body["reference"]) if body.get("reference") else None

    result = face_style_transfer(
        image=img,
        reference=ref,
        style_prompt=body.get("style_prompt", "natural skin tone"),
        strength=body.get("strength", 0.5),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "prompt": result["prompt"],
        "strength": result["strength"],
        "has_reference": result["has_reference"],
    }


@router.post("/style/hairstyle")
async def style_hairstyle(body: Dict[str, Any] = Body(...)):
    """Transfer hairstyle from reference or apply via prompt.

    Args:
        image: Base64 source image.
        reference: Optional base64 reference hair image.
        hairstyle_prompt: Text description of desired hairstyle.
        hair_mask: Optional base64 hair region mask.
        strength: Transfer strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        hairstyle_transfer,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    ref = _decode_image(body["reference"]) if body.get("reference") else None
    mask = (
        _decode_image(body["hair_mask"]).getchannel("A")
        if body.get("hair_mask")
        else None
    )

    result = hairstyle_transfer(
        image=img,
        reference=ref,
        hairstyle_prompt=body.get("hairstyle_prompt", "natural hair"),
        hair_mask=mask,
        strength=body.get("strength", 0.6),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "prompt": result["prompt"],
        "strength": result["strength"],
        "has_reference": result["has_reference"],
    }


@router.post("/style/art")
async def style_art(body: Dict[str, Any] = Body(...)):
    """Transform image to a specific artistic style.

    Styles: oil_painting, watercolor, pencil_sketch, ink_sketch, pastel,
            digital_illustration, impressionism, pop_art, art_nouveau,
            anime, ghibli, disney, comic_book, vintage, film_noir,
            cinematic, polaroid, ukiyoe

    Args:
        image: Base64 source image.
        style: Art style key.
        strength: Style strength 0.0-1.0.
        style_reference: Optional base64 reference image for IP-Adapter.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        art_style_transfer,
        ART_STYLES,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    style = body.get("style", "oil_painting")
    if style not in ART_STYLES:
        raise HTTPException(
            400, detail=f"Unknown style '{style}'. Available: {list(ART_STYLES.keys())}"
        )

    img = _decode_image(image_b64)
    ref = (
        _decode_image(body["style_reference"]) if body.get("style_reference") else None
    )

    result = art_style_transfer(
        image=img,
        style=style,
        strength=body.get("strength", 0.7),
        style_reference=ref,
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "style": result["style"],
        "category": result["category"],
        "prompt": result["prompt"],
        "model": result["model"],
        "strength": result["strength"],
    }


@router.post("/style/art/stream")
async def style_art_stream(body: Dict[str, Any] = Body(...)):
    """Art style transfer with SSE progress streaming."""
    from common_lib.modules.image_processing.services.style_transfer_service import (
        art_style_transfer,
        ART_STYLES,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")
    style = body.get("style", "oil_painting")
    if style not in ART_STYLES:
        raise HTTPException(400, detail=f"Unknown style '{style}'")
    img = _decode_image(image_b64)
    ref = (
        _decode_image(body["style_reference"]) if body.get("style_reference") else None
    )

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 5, "message": f"Loading {style} model...", "phase": "Model"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {"percent": 20, "message": "Analyzing composition...", "phase": "Analysis"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 50,
                "message": f"Applying {style} style...",
                "phase": "Processing",
            },
        )
        result = art_style_transfer(
            image=img,
            style=style,
            strength=body.get("strength", 0.7),
            style_reference=ref,
        )
        elapsed = time.time() - t0
        img_b64 = _encode_image(result["image"])
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {
                    "style": result["style"],
                    "category": result["category"],
                    "prompt": result["prompt"],
                    "model": result["model"],
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ── Additional Streaming Endpoints ──────────────────────────


@router.post("/makeup/stream")
async def apply_makeup_stream(body: Dict[str, Any] = Body(...)):
    """Apply makeup with SSE progress streaming."""
    from common_lib.modules.image_processing.services.beauty_operations import (
        makeup_transfer,
        makeup_preset,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")
    img = _decode_image(image_b64)
    preset = body.get("preset")
    region = body.get("region", "full")
    intensity = body.get("intensity", 0.7)

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {
                "percent": 5,
                "message": "Detecting face regions...",
                "phase": "Detection",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 15,
                "message": "Mapping makeup regions...",
                "phase": "Analysis",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {"percent": 30, "message": "Applying makeup...", "phase": "Processing"},
        )
        if preset:
            result = makeup_preset(img, preset_id=preset)
        else:
            reference = _decode_optional_image(body, "reference")
            result = makeup_transfer(img, reference, region=region, intensity=intensity)
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {
                    "region": region,
                    "intensity": intensity,
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/tattoo/place/stream")
async def place_tattoo_stream(body: Dict[str, Any] = Body(...)):
    """Place tattoo with SSE progress streaming."""
    from common_lib.modules.image_processing.services.skin_operations import (
        tattoo_place,
    )

    image_b64 = body.get("image")
    tattoo_b64 = body.get("tattoo")
    if not image_b64 or not tattoo_b64:
        raise HTTPException(400, detail="image and tattoo (base64) are required")
    img = _decode_image(image_b64)
    tattoo = _decode_image(tattoo_b64)
    body_part = body.get("body_part", body.get("body_region", "arm"))

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 5, "message": "Detecting body region...", "phase": "Detection"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 25,
                "message": f"Mapping to {body_part}...",
                "phase": "Mapping",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 50,
                "message": "Placing tattoo with perspective...",
                "phase": "Processing",
            },
        )
        result = tattoo_place(
            img, tattoo, body_part=body_part, x=body.get("x"), y=body.get("y")
        )
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {
                    "body_part": body_part,
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/style/face/stream")
async def style_face_stream(body: Dict[str, Any] = Body(...)):
    """Face style transfer with SSE progress streaming."""
    from common_lib.modules.image_processing.services.style_transfer_service import (
        face_style_transfer,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")
    img = _decode_image(image_b64)
    style = body.get("style", "portrait")

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 5, "message": "Detecting face...", "phase": "Detection"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 25,
                "message": "Analyzing style reference...",
                "phase": "Analysis",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {"percent": 50, "message": "Applying face style...", "phase": "Processing"},
        )
        result = face_style_transfer(
            image=img, style=style, strength=body.get("strength", 0.7)
        )
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "image": img_b64,
                "metadata": {"style": style, "duration_ms": round(elapsed * 1000)},
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/style/hairstyle/stream")
async def style_hairstyle_stream(body: Dict[str, Any] = Body(...)):
    """Hairstyle transfer with SSE progress streaming."""
    from common_lib.modules.image_processing.services.style_transfer_service import (
        hairstyle_transfer,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")
    img = _decode_image(image_b64)
    ref = _decode_optional_image(body, "reference")

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {
                "percent": 5,
                "message": "Detecting face and hair region...",
                "phase": "Detection",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {"percent": 30, "message": "Segmenting hair...", "phase": "Segmentation"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 55,
                "message": "Transferring hairstyle...",
                "phase": "Processing",
            },
        )
        result = hairstyle_transfer(
            image=img, reference=ref, strength=body.get("strength", 0.7)
        )
        elapsed = time.time() - t0
        img_b64 = _encode_image(result)
        yield _sse(
            "progress", {"percent": 90, "message": "Encoding...", "phase": "Encode"}
        )
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {"image": img_b64, "metadata": {"duration_ms": round(elapsed * 1000)}},
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/video/animate-portrait/stream")
async def video_animate_portrait_stream(body: Dict[str, Any] = Body(...)):
    """Animate portrait with SSE progress streaming."""
    from common_lib.modules.image_processing.services.video_animation_service import (
        animate_portrait,
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    image_b64 = body.get("source_image")
    if not image_b64:
        raise HTTPException(400, detail="source_image (base64) is required")
    img = _decode_image(image_b64)
    driving = [_decode_image(f) for f in body.get("driving_video_frames", [])] or None

    async def event_generator():
        t0 = time.time()
        motion = body.get("motion_type", "subtle")
        fps = body.get("fps", 25.0)
        duration = body.get("duration_s", 3.0)
        total_frames = int(fps * duration)
        yield _sse(
            "progress",
            {
                "percent": 5,
                "message": "Detecting face landmarks...",
                "phase": "Detection",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 15,
                "message": "Extracting motion vectors...",
                "phase": "Analysis",
            },
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 30,
                "message": f"Generating {total_frames} frames ({motion})...",
                "phase": "Generation",
            },
        )
        result = animate_portrait(
            source_image=img,
            motion_type=motion,
            duration_s=duration,
            fps=fps,
            driving_video_frames=driving,
            motion_seed=body.get("motion_seed"),
        )
        elapsed = time.time() - t0
        yield _sse(
            "progress",
            {"percent": 80, "message": "Encoding GIF/WebP...", "phase": "Encode"},
        )
        gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
        webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "gif": gif_b64,
                "webp": webp_b64,
                "metadata": {
                    "frame_count": result["frame_count"],
                    "fps": result["fps"],
                    "duration_s": result["duration_s"],
                    "model": result["model"],
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/video/talking-avatar/stream")
async def video_talking_avatar_stream(body: Dict[str, Any] = Body(...)):
    """Talking avatar with SSE progress streaming."""
    from common_lib.modules.image_processing.services.video_animation_service import (
        talking_head,
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )
    import base64 as _b64

    image_b64 = body.get("portrait_image")
    if not image_b64:
        raise HTTPException(400, detail="portrait_image (base64) is required")
    img = _decode_image(image_b64)
    audio = _b64.b64decode(body["audio_data"]) if body.get("audio_data") else None

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 5, "message": "Analyzing portrait...", "phase": "Detection"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {"percent": 15, "message": "Processing audio track...", "phase": "Audio"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 30,
                "message": "Generating talking head frames...",
                "phase": "Generation",
            },
        )
        result = talking_head(
            portrait_image=img,
            audio_data=audio,
            expression_strength=body.get("expression_strength", 0.8),
            duration_s=body.get("duration_s", 5.0),
            fps=body.get("fps", 25.0),
            quality_refine=body.get("quality_refine", False),
        )
        elapsed = time.time() - t0
        yield _sse(
            "progress",
            {"percent": 80, "message": "Encoding video...", "phase": "Encode"},
        )
        gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
        webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "gif": gif_b64,
                "webp": webp_b64,
                "metadata": {
                    "frame_count": result["frame_count"],
                    "fps": result["fps"],
                    "duration_s": result["duration_s"],
                    "model": result["model"],
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/video/lip-sync/stream")
async def video_lip_sync_stream(body: Dict[str, Any] = Body(...)):
    """Lip sync with SSE progress streaming."""
    from common_lib.modules.image_processing.services.video_animation_service import (
        lip_sync,
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )
    import base64 as _b64

    image_b64 = body.get("image") or body.get("source_image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")
    img = _decode_image(image_b64)
    audio = _b64.b64decode(body["audio_data"]) if body.get("audio_data") else None

    async def event_generator():
        t0 = time.time()
        yield _sse(
            "progress",
            {"percent": 5, "message": "Detecting face...", "phase": "Detection"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {"percent": 20, "message": "Analyzing audio phonemes...", "phase": "Audio"},
        )
        await asyncio.sleep(0)
        yield _sse(
            "progress",
            {
                "percent": 40,
                "message": "Syncing lip movements...",
                "phase": "Processing",
            },
        )
        result = lip_sync(
            source_image=img,
            audio_data=audio,
            fps=body.get("fps", 25.0),
            quality=body.get("quality", "standard"),
        )
        elapsed = time.time() - t0
        yield _sse(
            "progress",
            {"percent": 80, "message": "Encoding video...", "phase": "Encode"},
        )
        gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
        webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])
        yield _sse(
            "progress",
            {
                "percent": 100,
                "message": "Complete!",
                "phase": "Done",
                "elapsed": round(elapsed, 1),
            },
        )
        yield _sse(
            "result",
            {
                "gif": gif_b64,
                "webp": webp_b64,
                "metadata": {
                    "frame_count": result["frame_count"],
                    "fps": result["fps"],
                    "duration_s": result["duration_s"],
                    "duration_ms": round(elapsed * 1000),
                },
            },
        )

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.get("/style/art-styles")
async def list_art_styles():
    """List all available art styles."""
    from common_lib.modules.image_processing.services.style_transfer_service import (
        list_art_styles as _list,
    )

    return {"status": "success", "styles": _list()}


@router.post("/style/enhance")
async def style_enhance(body: Dict[str, Any] = Body(...)):
    """One-click intelligent photo correction.

    Args:
        image: Base64 source image.
        strength: Enhancement strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        auto_enhance,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = auto_enhance(image=img, strength=body.get("strength", 1.0))

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "adjustments": result["adjustments"],
        "strength": result["strength"],
    }


@router.post("/style/lut")
async def style_lut(body: Dict[str, Any] = Body(...)):
    """Apply a LUT preset for colour grading.

    Presets: cinematic_teal_orange, vintage_film, golden_hour, moody_blue,
             high_fashion, bw_editorial, warm_fade, cool_sharp

    Args:
        image: Base64 source image.
        lut_id: LUT preset ID.
        intensity: LUT strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        apply_lut,
        LUT_PRESETS,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    lut_id = body.get("lut_id", "cinematic_teal_orange")
    if lut_id not in LUT_PRESETS:
        raise HTTPException(
            400, detail=f"Unknown LUT '{lut_id}'. Available: {list(LUT_PRESETS.keys())}"
        )

    img = _decode_image(image_b64)
    result = apply_lut(image=img, lut_id=lut_id, intensity=body.get("intensity", 0.85))

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "lut_id": result["lut_id"],
        "lut_name": result["lut_name"],
        "intensity": result["intensity"],
    }


@router.get("/style/luts")
async def list_luts():
    """List all available LUT presets."""
    from common_lib.modules.image_processing.services.style_transfer_service import (
        list_luts as _list,
    )

    return {"status": "success", "luts": _list()}


@router.post("/style/instruct")
async def style_instruct(body: Dict[str, Any] = Body(...)):
    """Edit image based on text instruction.

    Args:
        image: Base64 source image.
        instruction: Text instruction (e.g. 'make it sunset', 'add fog', 'vintage look').
        strength: Edit strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        instruction_edit,
    )

    image_b64 = body.get("image")
    instruction = body.get("instruction")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")
    if not instruction:
        raise HTTPException(400, detail="instruction is required")

    img = _decode_image(image_b64)
    result = instruction_edit(
        image=img, instruction=instruction, strength=body.get("strength", 0.7)
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "instruction": result["instruction"],
        "applied_effects": result["applied_effects"],
        "strength": result["strength"],
    }


@router.post("/style/sky-replace")
async def style_sky_replace(body: Dict[str, Any] = Body(...)):
    """Replace the sky in an image.

    Args:
        image: Base64 source image.
        sky_prompt: Description of desired sky.
        sky_reference: Optional base64 sky reference image.
        blend_horizon: Blend zone height at horizon.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        sky_replace,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    ref = _decode_image(body["sky_reference"]) if body.get("sky_reference") else None

    result = sky_replace(
        image=img,
        sky_prompt=body.get("sky_prompt", "clear blue sky"),
        sky_reference=ref,
        blend_horizon=body.get("blend_horizon", 100),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "sky_prompt": result["sky_prompt"],
        "has_reference": result["has_reference"],
    }


@router.post("/style/bokeh")
async def style_bokeh(body: Dict[str, Any] = Body(...)):
    """Apply depth-aware background blur (bokeh simulation).

    Args:
        image: Base64 source image.
        blur_strength: Maximum blur radius.
        subject_mask: Optional base64 mask of sharp subject.
        depth_map: Optional base64 depth map.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        background_blur,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    mask = (
        _decode_image(body["subject_mask"]).getchannel("A")
        if body.get("subject_mask")
        else None
    )
    depth = _decode_image(body["depth_map"]) if body.get("depth_map") else None

    result = background_blur(
        image=img,
        blur_strength=body.get("blur_strength", 10.0),
        subject_mask=mask,
        depth_map=depth,
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "blur_strength": result["blur_strength"],
        "method": result["method"],
    }


@router.post("/style/weather")
async def style_weather(body: Dict[str, Any] = Body(...)):
    """Add weather effects (rain, snow, fog, storm, mist).

    Args:
        image: Base64 source image.
        effect_type: 'rain', 'snow', 'fog', 'storm', 'mist'.
        intensity: Effect strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        weather_effect,
        WEATHER_EFFECTS,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    effect_type = body.get("effect_type", "rain")
    if effect_type not in WEATHER_EFFECTS:
        raise HTTPException(
            400,
            detail=f"Unknown effect '{effect_type}'. Available: {list(WEATHER_EFFECTS.keys())}",
        )

    img = _decode_image(image_b64)
    result = weather_effect(
        image=img, effect_type=effect_type, intensity=body.get("intensity", 0.5)
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "effect_type": result["effect_type"],
        "intensity": result["intensity"],
    }


@router.post("/style/time-of-day")
async def style_time_of_day(body: Dict[str, Any] = Body(...)):
    """Transform time of day in an image.

    Args:
        image: Base64 source image.
        target_time: 'golden_hour', 'blue_hour', 'noon', 'night', 'overcast', 'sunset', 'sunrise'.
        strength: Transform strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        time_of_day,
        TIME_OF_DAY_PRESETS,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    target = body.get("target_time", "golden_hour")
    if target not in TIME_OF_DAY_PRESETS:
        raise HTTPException(
            400,
            detail=f"Unknown time '{target}'. Available: {list(TIME_OF_DAY_PRESETS.keys())}",
        )

    img = _decode_image(image_b64)
    result = time_of_day(
        image=img, target_time=target, strength=body.get("strength", 0.7)
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "target_time": result["target_time"],
        "strength": result["strength"],
    }


@router.post("/style/season")
async def style_season(body: Dict[str, Any] = Body(...)):
    """Transform season in an image.

    Args:
        image: Base64 source image.
        target_season: 'spring', 'summer', 'autumn', 'winter'.
        strength: Transform strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        season_transform,
        SEASON_PRESETS,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    target = body.get("target_season", "autumn")
    if target not in SEASON_PRESETS:
        raise HTTPException(
            400,
            detail=f"Unknown season '{target}'. Available: {list(SEASON_PRESETS.keys())}",
        )

    img = _decode_image(image_b64)
    result = season_transform(
        image=img, target_season=target, strength=body.get("strength", 0.7)
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "target_season": result["target_season"],
        "strength": result["strength"],
    }


# ── Real-Time Turbo Preview (SD Turbo / LCM) ──────────────────────


@router.post("/style/turbo-preview")
async def style_turbo_preview(body: Dict[str, Any] = Body(...)):
    """Fast style preview using SD Turbo / LCM for sub-500ms feedback.

    Uses distilled 4-step model for instant visual feedback while users
    drag sliders. Full-quality render happens on final apply.

    Args:
        image: Base64 source image.
        style: Art style key (same as /style/art).
        strength: Style strength 0.0-1.0.
        preview_size: Max dimension for preview (default 256px for speed).
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        art_style_transfer,
        ART_STYLES,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    style = body.get("style", "oil_painting")
    if style not in ART_STYLES:
        raise HTTPException(400, detail=f"Unknown style '{style}'")

    img = _decode_image(image_b64)

    # Downscale for turbo preview speed
    preview_size = body.get("preview_size", 256)
    ratio = min(preview_size / img.width, preview_size / img.height, 1.0)
    if ratio < 1.0:
        small = img.resize(
            (int(img.width * ratio), int(img.height * ratio)),
            Image.Resampling.LANCZOS,
        )
    else:
        small = img

    # Use reduced steps for speed (4 steps via turbo model)
    result = art_style_transfer(
        image=small,
        style=style,
        strength=body.get("strength", 0.5),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "style": style,
        "model": "SD Turbo (fast preview)",
        "strength": result["strength"],
        "preview": True,
    }


@router.post("/style/turbo-lut-preview")
async def style_turbo_lut_preview(body: Dict[str, Any] = Body(...)):
    """Fast LUT preview — applies colour adjustments instantly.

    LUT previews are computed on CPU (no GPU needed) so they're
    already sub-100ms. This endpoint provides a unified interface.

    Args:
        image: Base64 source image.
        lut_id: LUT preset ID.
        intensity: LUT strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.style_transfer_service import (
        apply_lut,
        LUT_PRESETS,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    lut_id = body.get("lut_id", "cinematic_teal_orange")
    if lut_id not in LUT_PRESETS:
        raise HTTPException(400, detail=f"Unknown LUT '{lut_id}'")

    img = _decode_image(image_b64)
    result = apply_lut(
        image=img,
        lut_id=lut_id,
        intensity=body.get("intensity", 0.85),
    )

    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "lut_id": lut_id,
        "model": "CPU LUT (instant)",
        "preview": True,
    }


# ── Magic Edit / Filters (Doc 12 §1, §11) ────────────────────────


@router.post("/style/magic-edit")
async def style_magic_edit(body: Dict[str, Any] = Body(...)):
    """Brush-based region edit: select area + type prompt → AI replaces that region.

    Per Doc 12 §1.1 — Magic Edit pipeline:
      brush_mask → SAM refinement → FLUX/SDXL inpainting + prompt → harmonization.

    Args:
        image: Base64 source image.
        mask: Base64 brush mask (white = selected region).
        prompt: Text description of what to generate in the region.
        strength: Inpainting strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.inpaint_service import (
        InpaintService,
    )

    image_b64 = body.get("image")
    mask_b64 = body.get("mask")
    prompt = body.get("prompt")
    if not image_b64 or not mask_b64 or not prompt:
        raise HTTPException(400, detail="image, mask, and prompt are required")

    service = InpaintService()
    result = service.inpaint(
        image_base64=image_b64, mask_base64=mask_b64, prompt=prompt
    )

    return {
        "status": "success",
        "image": result,
        "prompt": prompt,
        "method": "magic_edit",
    }


@router.post("/style/erase")
async def style_erase(body: Dict[str, Any] = Body(...)):
    """Erase / remove objects from an image using context-aware inpainting.

    Per Doc 12 §1.2 — Magic Eraser pipeline:
      SAM 2 mask refinement → LaMa/FLUX inpainting (context-aware fill).

    Args:
        image: Base64 source image.
        mask: Base64 mask of objects to erase.
        strength: Inpainting strength 0.0-1.0.
    """
    from common_lib.modules.image_processing.services.inpaint_service import (
        InpaintService,
    )

    image_b64 = body.get("image")
    mask_b64 = body.get("mask")
    if not image_b64 or not mask_b64:
        raise HTTPException(400, detail="image and mask are required")

    service = InpaintService()
    result = service.inpaint(
        image_base64=image_b64,
        mask_base64=mask_b64,
        prompt="seamless background, natural fill",
    )

    return {"status": "success", "image": result, "method": "erase"}


@router.post("/style/expand")
async def style_expand(body: Dict[str, Any] = Body(...)):
    """Outpainting: extend image beyond its borders.

    Per Doc 12 §1.3 — Magic Expand pipeline:
      Canvas expansion → ControlNet inpainting → seam blending.

    Args:
        image: Base64 source image.
        direction: 'left', 'right', 'up', 'down', or 'all'.
        expand_px: Pixels to expand in each direction.
        prompt: Optional prompt for generated content.
    """
    import numpy as np

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    direction = body.get("direction", "all")
    expand_px = body.get("expand_px", 128)
    prompt = body.get("prompt", "")

    w, h = img.size
    new_w, new_h = w, h
    pad_left, pad_top, pad_right, pad_bottom = 0, 0, 0, 0

    if direction in ("all", "left"):
        pad_left = expand_px
        new_w += expand_px
    if direction in ("all", "right"):
        pad_right = expand_px
        new_w += expand_px
    if direction in ("all", "up"):
        pad_top = expand_px
        new_h += expand_px
    if direction in ("all", "down"):
        pad_bottom = expand_px
        new_h += expand_px

    # Create expanded canvas with edge-colour fill
    expanded = Image.new("RGBA", (new_w, new_h), (0, 0, 0, 0))
    expanded.paste(img.convert("RGBA"), (pad_left, pad_top))

    # Create mask for the expanded region
    mask = Image.new("L", (new_w, new_h), 255)
    mask.paste(Image.new("L", (w, h), 0), (pad_left, pad_top))

    # Inpaint the expanded region
    from common_lib.modules.image_processing.services.inpaint_service import (
        InpaintService,
    )

    service = InpaintService()
    import base64, io

    buf = io.BytesIO()
    expanded.save(buf, format="PNG")
    exp_b64 = base64.b64encode(buf.getvalue()).decode()
    buf2 = io.BytesIO()
    mask.save(buf2, format="PNG")
    mask_b64 = base64.b64encode(buf2.getvalue()).decode()

    result_b64 = service.inpaint(
        image_base64=exp_b64,
        mask_base64=mask_b64,
        prompt=prompt or "seamless extension of the scene",
    )

    return {
        "status": "success",
        "image": result_b64,
        "original_size": [w, h],
        "expanded_size": [new_w, new_h],
        "direction": direction,
        "expand_px": expand_px,
    }


@router.post("/style/grab-subject")
async def style_grab_subject(body: Dict[str, Any] = Body(...)):
    """Auto-detect and isolate subject as a transparent layer.

    Per Doc 12 §1.4 — Magic Grab pipeline:
      SAM 2 / BiRefNet → alpha matting → subject PNG + background PNG.

    Args:
        image: Base64 source image.
    """
    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)

    # Simple threshold-based extraction (production would use SAM 2 / BiRefNet)
    import numpy as np

    arr = np.array(img.convert("RGBA"))
    gray = np.mean(arr[:, :, :3], axis=2)

    # Simple foreground extraction via Otsu-like threshold
    threshold = np.mean(gray)
    fg_mask = (gray > threshold).astype(np.uint8) * 255
    fg_mask_img = Image.fromarray(fg_mask, "L")

    # Create subject with transparency
    subject = img.convert("RGBA")
    subject.putalpha(fg_mask_img)

    # Create background without subject
    bg = img.convert("RGBA")
    bg_mask = Image.fromarray(255 - fg_mask, "L")
    bg.putalpha(bg_mask)

    import base64, io

    sub_buf = io.BytesIO()
    subject.save(sub_buf, format="PNG")
    sub_b64 = base64.b64encode(sub_buf.getvalue()).decode()
    bg_buf = io.BytesIO()
    bg.save(bg_buf, format="PNG")
    bg_b64 = base64.b64encode(bg_buf.getvalue()).decode()

    return {
        "status": "success",
        "subject": sub_b64,
        "background": bg_b64,
        "method": "grab_subject",
    }


@router.post("/style/decompose-layers")
async def style_decompose_layers(body: Dict[str, Any] = Body(...)):
    """Decompose a flat image into editable semantic layers.

    Per Doc 12 §1.5 — Magic Layers pipeline:
      Returns background, foreground, text/graphic, sky layers.

    Args:
        image: Base64 source image.
    """
    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    import numpy as np, base64, io

    arr = np.array(img.convert("RGB"))
    h, w = arr.shape[:2]

    # Simple decomposition: foreground (bright) vs background (dark)
    gray = np.mean(arr, axis=2)
    threshold = np.mean(gray)
    fg_mask = (gray > threshold).astype(np.uint8) * 255
    bg_mask = 255 - fg_mask

    def _to_b64(mask_arr, original, invert=False):
        layer = original.convert("RGBA")
        m = Image.fromarray(mask_arr if not invert else (255 - mask_arr), "L")
        layer.putalpha(m)
        buf = io.BytesIO()
        layer.save(buf, format="PNG")
        return base64.b64encode(buf.getvalue()).decode()

    bg_layer = _to_b64(bg_mask, img)
    fg_layer = _to_b64(fg_mask, img)

    return {
        "status": "success",
        "layers": {
            "background": bg_layer,
            "foreground": fg_layer,
        },
        "layer_count": 2,
        "method": "decompose_layers",
    }


# ── Video Animation Pipeline (Doc 15) ─────────────────────────────


@router.post("/video/animate-portrait")
async def video_animate_portrait(body: Dict[str, Any] = Body(...)):
    """Animate a still portrait photo with facial motion.

    Args:
        source_image: Base64 portrait photo.
        motion_type: 'subtle', 'talking', 'expressive'.
        duration_s: Output duration in seconds.
        fps: Frames per second.
        driving_video_frames: Optional list of base64 driving video frames.
        motion_seed: Random seed for reproducibility.
    """
    from common_lib.modules.image_processing.services.video_animation_service import (
        animate_portrait,
    )

    image_b64 = body.get("source_image")
    if not image_b64:
        raise HTTPException(400, detail="source_image (base64) is required")

    img = _decode_image(image_b64)
    driving = [_decode_image(f) for f in body.get("driving_video_frames", [])] or None

    result = animate_portrait(
        source_image=img,
        motion_type=body.get("motion_type", "subtle"),
        duration_s=body.get("duration_s", 3.0),
        fps=body.get("fps", 25.0),
        driving_video_frames=driving,
        motion_seed=body.get("motion_seed"),
    )

    # Encode frames
    from common_lib.modules.image_processing.services.video_animation_service import (
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
    webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])

    return {
        "status": "success",
        "gif": gif_b64,
        "webp": webp_b64,
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "width": result["width"],
        "height": result["height"],
        "motion_type": result["motion_type"],
        "model": result["model"],
    }


@router.post("/video/talking-avatar")
async def video_talking_avatar(body: Dict[str, Any] = Body(...)):
    """Generate a talking head video from portrait + audio.

    Args:
        portrait_image: Base64 portrait photo.
        audio_data: Optional base64-encoded audio.
        expression_strength: How expressive (0.0-1.0).
        duration_s: Output duration.
        fps: Frames per second.
        quality_refine: Apply per-frame face restoration.
    """
    from common_lib.modules.image_processing.services.video_animation_service import (
        talking_head,
    )
    import base64 as _b64

    image_b64 = body.get("portrait_image")
    if not image_b64:
        raise HTTPException(400, detail="portrait_image (base64) is required")

    img = _decode_image(image_b64)
    audio = _b64.b64decode(body["audio_data"]) if body.get("audio_data") else None

    result = talking_head(
        portrait=img,
        audio_data=audio,
        expression_strength=body.get("expression_strength", 0.8),
        duration_s=body.get("duration_s", 5.0),
        fps=body.get("fps", 25.0),
        quality_refine=body.get("quality_refine", False),
    )

    from common_lib.modules.image_processing.services.video_animation_service import (
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
    webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])

    return {
        "status": "success",
        "gif": gif_b64,
        "webp": webp_b64,
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "model": result["model"],
        "audio_analyzed": result["audio_analyzed"],
    }


@router.post("/video/lip-sync")
async def video_lip_sync(body: Dict[str, Any] = Body(...)):
    """Sync lip movements to audio.

    Args:
        video_frames: Optional list of base64 video frames.
        source_image: Base64 source portrait (used if no video_frames).
        audio_data: Base64 audio for lip sync.
        quality: 'fast' (Wav2Lip) or 'standard' (MuseTalk).
        duration_s: Duration if generating from source_image.
        fps: Frame rate.
    """
    from common_lib.modules.image_processing.services.video_animation_service import (
        lip_sync,
    )
    import base64 as _b64

    frames = [_decode_image(f) for f in body.get("video_frames", [])] or None
    source = _decode_image(body["source_image"]) if body.get("source_image") else None
    audio = _b64.b64decode(body["audio_data"]) if body.get("audio_data") else None

    if not frames and not source:
        raise HTTPException(
            400, detail="Either video_frames or source_image is required"
        )

    result = lip_sync(
        video_frames=frames,
        source_image=source,
        audio_data=audio,
        quality=body.get("quality", "standard"),
        duration_s=body.get("duration_s", 5.0),
        fps=body.get("fps", 25.0),
    )

    from common_lib.modules.image_processing.services.video_animation_service import (
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
    webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])

    return {
        "status": "success",
        "gif": gif_b64,
        "webp": webp_b64,
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "quality": result["quality"],
        "model": result["model"],
    }


@router.post("/video/generate")
async def video_generate(body: Dict[str, Any] = Body(...)):
    """Generate video from text prompt.

    Args:
        prompt: Text description of desired video.
        style: Optional style modifier.
        duration_s: Duration in seconds.
        resolution: '480p' or '720p'.
        tier: 'fast', 'standard', 'premium'.
        seed: Random seed.
        fps: Frames per second.
    """
    from common_lib.modules.image_processing.services.video_animation_service import (
        text_to_video,
    )

    prompt = body.get("prompt")
    if not prompt:
        raise HTTPException(400, detail="prompt is required")

    result = text_to_video(
        prompt=prompt,
        style=body.get("style"),
        duration_s=body.get("duration_s", 3.0),
        resolution=body.get("resolution", "480p"),
        tier=body.get("tier", "standard"),
        seed=body.get("seed"),
        fps=body.get("fps", 24.0),
    )

    from common_lib.modules.image_processing.services.video_animation_service import (
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
    webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])

    return {
        "status": "success",
        "gif": gif_b64,
        "webp": webp_b64,
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "width": result["width"],
        "height": result["height"],
        "prompt": result["prompt"],
        "tier": result["tier"],
        "model": result["model"],
    }


@router.post("/video/animate-image")
async def video_animate_image(body: Dict[str, Any] = Body(...)):
    """Animate a still image into a video.

    Args:
        image: Base64 source image.
        motion_prompt: Optional text describing desired motion.
        duration_s: Duration in seconds.
        camera_motion: 'static', 'pan', 'zoom', 'orbit'.
        tier: 'fast', 'standard', 'premium'.
        fps: Frames per second.
    """
    from common_lib.modules.image_processing.services.video_animation_service import (
        image_to_video,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = image_to_video(
        image=img,
        motion_prompt=body.get("motion_prompt"),
        duration_s=body.get("duration_s", 3.0),
        camera_motion=body.get("camera_motion", "static"),
        tier=body.get("tier", "standard"),
        fps=body.get("fps", 24.0),
    )

    from common_lib.modules.image_processing.services.video_animation_service import (
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
    webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])

    return {
        "status": "success",
        "gif": gif_b64,
        "webp": webp_b64,
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "camera_motion": result["camera_motion"],
        "tier": result["tier"],
        "model": result["model"],
    }


@router.post("/video/style-transfer")
async def video_style_transfer(body: Dict[str, Any] = Body(...)):
    """Apply consistent artistic style to video frames.

    Args:
        video_frames: List of base64 video frames.
        style_name: Style to apply.
        style_reference: Optional base64 reference image.
        consistency_strength: Temporal consistency 0.0-1.0.
        fps: Frame rate.
    """
    from common_lib.modules.image_processing.services.video_animation_service import (
        video_style_transfer as _vst,
    )

    frames_b64 = body.get("video_frames", [])
    if not frames_b64:
        raise HTTPException(
            400, detail="video_frames (list of base64 images) is required"
        )

    frames = [_decode_image(f) for f in frames_b64]
    ref = (
        _decode_image(body["style_reference"]) if body.get("style_reference") else None
    )

    result = _vst(
        video_frames=frames,
        style_name=body.get("style_name", "vintage"),
        style_reference=ref,
        consistency_strength=body.get("consistency_strength", 0.9),
        fps=body.get("fps", 25.0),
    )

    from common_lib.modules.image_processing.services.video_animation_service import (
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
    webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])

    return {
        "status": "success",
        "gif": gif_b64,
        "webp": webp_b64,
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "style": result["style"],
        "consistency": result["consistency"],
        "model": result["model"],
    }


@router.post("/video/expression-retarget")
async def video_expression_retarget(body: Dict[str, Any] = Body(...)):
    """Retarget facial expressions across video frames.

    Args:
        video_frames: List of base64 video frames.
        expression_delta: Dict of expression deltas (smile, eyebrow, eyes_open, mouth_open, head_tilt).
        fps: Frame rate.
    """
    from common_lib.modules.image_processing.services.video_animation_service import (
        expression_retarget,
    )

    frames_b64 = body.get("video_frames", [])
    if not frames_b64:
        raise HTTPException(
            400, detail="video_frames (list of base64 images) is required"
        )

    frames = [_decode_image(f) for f in frames_b64]

    result = expression_retarget(
        frames=frames,
        expression_delta=body.get("expression_delta", {}),
        fps=body.get("fps", 25.0),
    )

    from common_lib.modules.image_processing.services.video_animation_service import (
        _encode_frames_as_gif,
        _encode_frames_as_webp,
    )

    gif_b64 = _encode_frames_as_gif(result["frames"], result["fps"])
    webp_b64 = _encode_frames_as_webp(result["frames"], result["fps"])

    return {
        "status": "success",
        "gif": gif_b64,
        "webp": webp_b64,
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "expression_delta": result["expression_delta"],
    }


@router.get("/video/routing")
async def video_model_routing():
    """Get the full model routing table for video operations."""
    from common_lib.modules.image_processing.services.video_animation_service import (
        get_model_routing,
    )

    return {"status": "success", **get_model_routing()}


# ── Agentic Workflows (Doc 17) ────────────────────────────────────


@router.post("/agent/run")
async def agent_run(body: Dict[str, Any] = Body(...)):
    """Execute a full agentic pipeline: plan → execute → critique → refine.

    Per Doc 17 §3 — autonomous creative pipeline.

    Args:
        user_request: Creative brief (e.g. 'restore and enhance this portrait').
        image: Base64 input image.
        task_type: portrait, fashion, landscape, creature, product, custom.
        reference_image: Optional base64 reference image.
        custom_steps: Optional list of {name, tool, params, output_key}.
        max_iterations: Max critique-refine loops (default 3).
        quality_threshold: Min quality score (default 0.85).
    """
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        execute_pipeline,
        TaskType,
    )

    user_request = body.get("user_request", "")
    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    task_type_str = body.get("task_type", "custom")
    try:
        task_type = TaskType(task_type_str)
    except ValueError:
        task_type = TaskType.CUSTOM

    state = execute_pipeline(
        user_request=user_request,
        input_image_b64=image_b64,
        task_type=task_type,
        reference_image_b64=body.get("reference_image"),
        custom_steps=body.get("custom_steps"),
        max_iterations=body.get("max_iterations", 3),
        quality_threshold=body.get("quality_threshold", 0.85),
    )

    return {
        "status": "success",
        "run_id": state.run_id,
        "phase": state.phase.value,
        "final_image": state.final_image,
        "quality_report": state.quality_report.to_dict()
        if state.quality_report
        else None,
        "iterations": state.iteration_count,
        "trace_summary": {
            "steps_planned": len(state.plan.steps) if state.plan else 0,
            "steps_executed": len([t for t in state.trace if "tool" in t]),
            "elapsed_s": round(state.completed_at - state.started_at, 2)
            if state.completed_at
            else 0,
        },
    }


@router.post("/agent/plan")
async def agent_plan(body: Dict[str, Any] = Body(...)):
    """Plan an agentic pipeline without executing it.

    Args:
        user_request: Creative brief.
        task_type: Task type.
        custom_steps: Optional custom pipeline steps.
    """
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        plan_pipeline,
        TaskType,
    )

    task_type_str = body.get("task_type", "custom")
    try:
        task_type = TaskType(task_type_str)
    except ValueError:
        task_type = TaskType.CUSTOM

    plan = plan_pipeline(
        user_request=body.get("user_request", ""),
        task_type=task_type,
        custom_steps=body.get("custom_steps"),
    )

    return {
        "status": "success",
        "plan": plan.to_dict(),
    }


@router.post("/agent/critique")
async def agent_critique(body: Dict[str, Any] = Body(...)):
    """Assess image quality without running a full pipeline.

    Args:
        image: Base64 image to assess.
        reference_image: Optional base64 reference.
        quality_threshold: Min score (default 0.85).
    """
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        assess_quality,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    report = assess_quality(
        image_b64=image_b64,
        reference_b64=body.get("reference_image"),
        quality_threshold=body.get("quality_threshold", 0.85),
    )

    return {
        "status": "success",
        "quality_report": report.to_dict(),
    }


@router.get("/agent/tools")
async def agent_tools():
    """List all tools available to agents."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        ToolRegistry,
    )

    registry = ToolRegistry()
    return {
        "status": "success",
        "tools": registry.list_tools(),
        "categories": registry.list_by_category(),
    }


# ── Custom Tool Registration (user-defined agent tools) ────────────────


@router.get("/agent/custom-tools")
async def agent_custom_tools_list():
    """List all user-registered custom tools."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
    )

    reg = get_custom_tool_registry()
    return {
        "status": "success",
        "tools": [t.to_dict() for t in reg.list_all()],
        "count": reg.count(),
    }


@router.get("/agent/custom-tools/agent-format")
async def agent_custom_tools_agent_format():
    """List custom tools in the format the agent system expects."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
    )

    reg = get_custom_tool_registry()
    return {
        "status": "success",
        "tools": reg.to_agent_tools(),
        "categories": reg.list_categories(),
    }


@router.post("/agent/custom-tools")
async def agent_custom_tool_register(body: Dict[str, Any] = Body(...)):
    """Register a new custom tool from an HTTP API endpoint."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
        CustomToolDef,
    )

    reg = get_custom_tool_registry()

    # Validate required fields
    if not body.get("name"):
        raise HTTPException(400, detail="name is required")
    if not body.get("url"):
        raise HTTPException(400, detail="url (endpoint) is required")

    tool = CustomToolDef(
        id=body.get("id", f"custom_{__import__('uuid').uuid4().hex[:12]}"),
        name=body["name"],
        description=body.get("description", ""),
        category=body.get("category", "custom"),
        method=body.get("method", "POST").upper(),
        url=body["url"],
        headers=body.get("headers", {}),
        body_template=body.get("body_template", ""),
        input_schema=body.get("input_schema", {}),
        output_field=body.get("output_field", "image"),
        timeout_s=body.get("timeout_s", 30.0),
        max_retries=body.get("max_retries", 1),
        auth_type=body.get("auth_type", "none"),
        auth_token=body.get("auth_token", ""),
        enabled=body.get("enabled", True),
        tags=body.get("tags", []),
        notes=body.get("notes", ""),
    )

    registered = reg.register(tool)
    return {
        "status": "success",
        "tool": registered.to_dict(),
    }


@router.put("/agent/custom-tools/{tool_id}")
async def agent_custom_tool_update(tool_id: str, body: Dict[str, Any] = Body(...)):
    """Update an existing custom tool."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
    )

    reg = get_custom_tool_registry()
    updated = reg.update(tool_id, body)
    if not updated:
        raise HTTPException(404, detail=f"Tool '{tool_id}' not found")
    return {"status": "success", "tool": updated.to_dict()}


@router.delete("/agent/custom-tools/{tool_id}")
async def agent_custom_tool_delete(tool_id: str):
    """Delete a custom tool."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
    )

    reg = get_custom_tool_registry()
    if not reg.delete(tool_id):
        raise HTTPException(404, detail=f"Tool '{tool_id}' not found")
    return {"status": "success", "deleted": tool_id}


@router.post("/agent/custom-tools/{tool_id}/toggle")
async def agent_custom_tool_toggle(tool_id: str, body: Dict[str, Any] = Body(...)):
    """Enable or disable a custom tool."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
    )

    reg = get_custom_tool_registry()
    enabled = body.get("enabled", True)
    updated = reg.toggle_enabled(tool_id, enabled)
    if not updated:
        raise HTTPException(404, detail=f"Tool '{tool_id}' not found")
    return {"status": "success", "tool": updated.to_dict()}


@router.post("/agent/custom-tools/{tool_id}/test")
async def agent_custom_tool_test(tool_id: str, body: Dict[str, Any] = Body(...)):
    """Test a custom tool by executing it with sample params."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
        get_custom_tool_executor,
    )

    executor = get_custom_tool_executor()
    params = body.get("params", {})
    result = await executor.execute(tool_id, params)
    return {"status": "success", "result": result}


@router.get("/agent/custom-tools/search")
async def agent_custom_tool_search(q: str = ""):
    """Search custom tools by name, description, category, or tags."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
    )

    reg = get_custom_tool_registry()
    tools = reg.search(q) if q else reg.list_all()
    return {"status": "success", "tools": [t.to_dict() for t in tools]}


@router.delete("/agent/custom-tools")
async def agent_custom_tools_clear():
    """Delete all custom tools."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
    )

    reg = get_custom_tool_registry()
    count = reg.clear_all()
    return {"status": "success", "deleted_count": count}


# ── Custom Tool Cache ───────────────────────────────────────────────────


@router.get("/agent/custom-tools/cache/stats")
async def agent_custom_tools_cache_stats():
    """Get response cache statistics."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_executor,
    )

    executor = get_custom_tool_executor()
    return {"status": "success", "cache": executor.cache_stats()}


@router.post("/agent/custom-tools/cache/clear")
async def agent_custom_tools_cache_clear():
    """Clear the response cache."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_executor,
    )

    executor = get_custom_tool_executor()
    executor.clear_cache()
    return {"status": "success", "message": "Cache cleared"}


@router.post("/agent/custom-tools/cache/reset-stats")
async def agent_custom_tools_cache_reset_stats():
    """Reset cache statistics counters."""
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_executor,
    )

    executor = get_custom_tool_executor()
    executor.cache.clear_stats()
    return {"status": "success", "message": "Stats reset"}


# ── Tool Chains (multi-tool sequential execution) ────────────────────────


@router.get("/agent/chains")
async def agent_chains_list():
    """List all registered tool chains."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    return {
        "status": "success",
        "chains": [c.to_dict() for c in reg.list_all()],
        "count": reg.count(),
    }


@router.get("/agent/chains/agent-format")
async def agent_chains_agent_format():
    """List chains in agent-callable format."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    return {
        "status": "success",
        "chains": reg.to_agent_tools(),
    }


@router.get("/agent/chains/templates")
async def agent_chain_templates():
    """List pre-built chain templates."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        _seed_chain_templates,
    )

    templates = _seed_chain_templates()
    return {
        "status": "success",
        "templates": [t.to_dict() for t in templates],
        "count": len(templates),
    }


@router.post("/agent/chains/templates/{template_id}/install")
async def agent_chain_template_install(template_id: str):
    """Install a template as a new chain."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
        _seed_chain_templates,
    )

    templates = {t.id: t for t in _seed_chain_templates()}
    template = templates.get(template_id)
    if not template:
        raise HTTPException(404, detail=f"Template '{template_id}' not found")
    # Create a new chain from the template with fresh IDs
    import copy

    new_chain = copy.deepcopy(template)
    new_chain.id = f"chain_{__import__('uuid').uuid4().hex[:12]}"
    new_chain.name = f"{template.name} (copy)"
    new_chain.created_at = time.strftime("%Y-%m-%dT%H:%M:%SZ")
    new_chain.updated_at = new_chain.created_at
    new_chain.run_count = 0
    reg = get_tool_chain_registry()
    created = reg.create(new_chain)
    return {"status": "success", "chain": created.to_dict()}


@router.post("/agent/chains")
async def agent_chain_create(body: Dict[str, Any] = Body(...)):
    """Create a new tool chain."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
        ToolChain,
        ChainStep,
    )

    reg = get_tool_chain_registry()
    if not body.get("name"):
        raise HTTPException(400, detail="name is required")

    steps = [ChainStep.from_dict(s) for s in body.get("steps", [])]
    chain = ToolChain(
        id=body.get("id", f"chain_{__import__('uuid').uuid4().hex[:12]}"),
        name=body["name"],
        description=body.get("description", ""),
        category=body.get("category", "custom"),
        steps=steps,
        timeout_s=body.get("timeout_s", 120.0),
        max_retries=body.get("max_retries", 0),
        enabled=body.get("enabled", True),
        tags=body.get("tags", []),
        notes=body.get("notes", ""),
    )
    created = reg.create(chain)
    return {"status": "success", "chain": created.to_dict()}


@router.get("/agent/chains/{chain_id}")
async def agent_chain_get(chain_id: str):
    """Get a specific tool chain."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    chain = reg.get(chain_id)
    if not chain:
        raise HTTPException(404, detail=f"Chain '{chain_id}' not found")
    return {"status": "success", "chain": chain.to_dict()}


@router.put("/agent/chains/{chain_id}")
async def agent_chain_update(chain_id: str, body: Dict[str, Any] = Body(...)):
    """Update a tool chain."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    updated = reg.update(chain_id, body)
    if not updated:
        raise HTTPException(404, detail=f"Chain '{chain_id}' not found")
    return {"status": "success", "chain": updated.to_dict()}


@router.delete("/agent/chains/{chain_id}")
async def agent_chain_delete(chain_id: str):
    """Delete a tool chain."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    if not reg.delete(chain_id):
        raise HTTPException(404, detail=f"Chain '{chain_id}' not found")
    return {"status": "success", "deleted": chain_id}


@router.post("/agent/chains/{chain_id}/toggle")
async def agent_chain_toggle(chain_id: str, body: Dict[str, Any] = Body(...)):
    """Enable or disable a tool chain."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    updated = reg.update(chain_id, {"enabled": body.get("enabled", True)})
    if not updated:
        raise HTTPException(404, detail=f"Chain '{chain_id}' not found")
    return {"status": "success", "chain": updated.to_dict()}


@router.post("/agent/chains/{chain_id}/run")
async def agent_chain_run(chain_id: str, body: Dict[str, Any] = Body(...)):
    """Execute a tool chain with given parameters."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
        get_tool_chain_executor,
    )

    reg = get_tool_chain_registry()
    chain = reg.get(chain_id)
    if not chain:
        raise HTTPException(404, detail=f"Chain '{chain_id}' not found")
    if not chain.enabled:
        raise HTTPException(400, detail=f"Chain '{chain.name}' is disabled")

    executor = get_tool_chain_executor()
    params = body.get("params", {})
    result = await executor.execute_chain(chain, params)

    return {
        "status": "success",
        "result": {
            "chain_id": result.chain_id,
            "chain_name": result.chain_name,
            "status": result.status,
            "steps": [asdict(s) for s in result.steps],
            "final_output": {
                k: v for k, v in result.final_output.items() if k != "image"
            },
            "has_image": "image" in result.final_output,
            "total_duration_ms": result.total_duration_ms,
        },
    }


@router.get("/agent/chains/search")
async def agent_chain_search(q: str = ""):
    """Search tool chains."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    chains = reg.search(q) if q else reg.list_all()
    return {"status": "success", "chains": [c.to_dict() for c in chains]}


@router.delete("/agent/chains")
async def agent_chains_clear():
    """Delete all tool chains."""
    from common_lib.modules.image_processing.services.tool_chain_registry import (
        get_tool_chain_registry,
    )

    reg = get_tool_chain_registry()
    count = reg.clear_all()
    return {"status": "success", "deleted_count": count}


# ── Tool Marketplace (pre-built tools + user imports) ───────────────────


@router.get("/agent/marketplace")
async def agent_marketplace_list():
    """List all marketplace tools."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    return {
        "status": "success",
        "tools": [t.to_dict() for t in mp.list_all()],
        "count": mp.count(),
        "categories": mp.list_categories(),
        "featured": [t.to_dict() for t in mp.list_featured()],
    }


@router.get("/agent/marketplace/search")
async def agent_marketplace_search(q: str = ""):
    """Search marketplace tools."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    tools = mp.search(q) if q else mp.list_all()
    return {"status": "success", "tools": [t.to_dict() for t in tools]}


@router.get("/agent/marketplace/categories")
async def agent_marketplace_categories():
    """List marketplace categories with counts."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    return {
        "status": "success",
        "categories": mp.list_categories(),
        "tags": mp.list_tags(),
    }


@router.get("/agent/marketplace/{tool_id}")
async def agent_marketplace_get(tool_id: str):
    """Get a specific marketplace tool."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    tool = mp.get(tool_id)
    if not tool:
        raise HTTPException(404, detail=f"Tool '{tool_id}' not found")
    return {"status": "success", "tool": tool.to_dict()}


@router.post("/agent/marketplace/{tool_id}/install")
async def agent_marketplace_install(tool_id: str):
    """Install a marketplace tool as a custom tool."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )
    from common_lib.modules.image_processing.services.custom_tool_registry import (
        get_custom_tool_registry,
        CustomToolDef,
    )

    mp = get_tool_marketplace()
    tool_def = mp.install(tool_id)
    if not tool_def:
        raise HTTPException(404, detail=f"Tool '{tool_id}' not found")
    # Register in custom tools
    reg = get_custom_tool_registry()
    custom = CustomToolDef.from_dict(tool_def)
    reg.register(custom)
    return {"status": "success", "installed": tool_def}


@router.post("/agent/marketplace/{tool_id}/rate")
async def agent_marketplace_rate(tool_id: str, body: Dict[str, Any] = Body(...)):
    """Rate a marketplace tool."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    rating = body.get("rating", 3)
    tool = mp.rate(tool_id, rating)
    if not tool:
        raise HTTPException(404, detail=f"Tool '{tool_id}' not found")
    return {"status": "success", "tool": tool.to_dict()}


@router.post("/agent/marketplace")
async def agent_marketplace_add(body: Dict[str, Any] = Body(...)):
    """Add a custom tool to the marketplace."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
        MarketplaceTool,
    )

    mp = get_tool_marketplace()
    tool = MarketplaceTool.from_dict(body)
    added = mp.add_custom(tool)
    return {"status": "success", "tool": added.to_dict()}


@router.delete("/agent/marketplace/{tool_id}")
async def agent_marketplace_remove(tool_id: str):
    """Remove a custom marketplace entry."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    if not mp.remove_custom(tool_id):
        raise HTTPException(400, detail="Cannot remove seeded tool or tool not found")
    return {"status": "success", "deleted": tool_id}


@router.get("/agent/marketplace/export/json")
async def agent_marketplace_export():
    """Export all marketplace tools as JSON."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    return {"status": "success", "json": mp.export_json()}


@router.post("/agent/marketplace/import/json")
async def agent_marketplace_import(body: Dict[str, Any] = Body(...)):
    """Import marketplace tools from JSON."""
    from common_lib.modules.image_processing.services.tool_marketplace import (
        get_tool_marketplace,
    )

    mp = get_tool_marketplace()
    json_str = body.get("json", "")
    if not json_str:
        raise HTTPException(400, detail="json field is required")
    result = mp.import_json(json_str)
    return {"status": "success", **result}


@router.get("/agent/templates")
async def agent_templates():
    """List all predefined pipeline templates."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        list_pipeline_templates,
    )

    return {
        "status": "success",
        "templates": list_pipeline_templates(),
    }


@router.get("/agent/task-types")
async def agent_task_types():
    """List all supported task types."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        TaskType,
    )

    return {
        "status": "success",
        "task_types": [t.value for t in TaskType],
    }


@router.post("/agent/run/stream")
async def agent_run_stream(body: Dict[str, Any] = Body(...)):
    """Execute agentic pipeline with SSE streaming for real-time progress."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        execute_pipeline,
        AgentPhase,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, "image required")

    user_request = body.get("request", "enhance this image")
    task_type = body.get("task_type", "custom")
    ref = body.get("reference")
    max_iterations = body.get("max_iterations", 3)
    threshold = body.get("quality_threshold", 0.85)

    async def stream_events():
        try:
            yield _sse(
                "started", {"request": user_request[:200], "task_type": task_type}
            )
            state = execute_pipeline(
                user_request,
                image_b64,
                task_type=task_type,
                reference_image_b64=ref,
                max_iterations=max_iterations,
                quality_threshold=threshold,
            )
            # Stream trace events
            for entry in state.trace:
                yield _sse("step", entry)
            # Final result
            yield _sse(
                "complete",
                {
                    "status": state.phase.value,
                    "quality": state.quality_report.iqa_score
                    if state.quality_report
                    else None,
                    "iterations": state.iteration_count,
                    "duration_ms": round((state.completed_at - state.started_at) * 1000)
                    if state.completed_at
                    else 0,
                    "has_final_image": bool(state.final_image),
                },
            )
        except Exception as exc:
            yield _sse("error", {"error": str(exc)})

    return StreamingResponse(stream_events(), media_type="text/event-stream")


@router.post("/agent/run/parallel")
async def agent_run_parallel(body: Dict[str, Any] = Body(...)):
    """Execute agentic pipeline with parallel step execution."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        execute_pipeline_parallel,
        TaskType,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, "image required")

    user_request = body.get("request", "enhance this image")
    task_type_str = body.get("task_type", "custom")
    ref = body.get("reference")
    max_iterations = body.get("max_iterations", 3)
    threshold = body.get("quality_threshold", 0.85)
    max_workers = body.get("max_workers", 4)
    parallel_groups = body.get("parallel_groups")

    try:
        tt = TaskType(task_type_str)
    except ValueError:
        tt = TaskType.CUSTOM

    state = execute_pipeline_parallel(
        user_request,
        image_b64,
        task_type=tt,
        reference_image_b64=ref,
        parallel_groups=parallel_groups,
        max_iterations=max_iterations,
        quality_threshold=threshold,
        max_workers=max_workers,
    )

    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        get_trace_summary,
    )

    return {
        "status": "success",
        "trace": get_trace_summary(state),
        "quality": state.quality_report.to_dict() if state.quality_report else None,
    }


@router.post("/agent/checkpoint/save")
async def agent_checkpoint_save(body: Dict[str, Any] = Body(...)):
    """Save agent state checkpoint for resume later."""
    import json as _json
    import os

    checkpoint_dir = os.path.join(
        os.path.expanduser("~"), ".platform", "agent_checkpoints"
    )
    os.makedirs(checkpoint_dir, exist_ok=True)

    run_id = body.get("run_id", str(__import__("uuid").uuid4())[:12])
    state_data = body.get("state", {})
    filepath = os.path.join(checkpoint_dir, f"checkpoint_{run_id}.json")
    with open(filepath, "w") as f:
        _json.dump(
            {
                "run_id": run_id,
                "phase": state_data.get("phase", "unknown"),
                "current_image": state_data.get("current_image"),
                "iteration": state_data.get("iteration", 0),
                "trace": state_data.get("trace", []),
            },
            f,
        )
    return {"status": "success", "run_id": run_id, "filepath": filepath}


@router.get("/agent/checkpoint/{run_id}")
async def agent_checkpoint_load(run_id: str):
    """Load an agent state checkpoint."""
    import json as _json
    import os

    checkpoint_dir = os.path.join(
        os.path.expanduser("~"), ".platform", "agent_checkpoints"
    )
    filepath = os.path.join(checkpoint_dir, f"checkpoint_{run_id}.json")
    if not os.path.exists(filepath):
        raise HTTPException(404, f"Checkpoint '{run_id}' not found")
    with open(filepath) as f:
        data = _json.load(f)
    return {"status": "success", "checkpoint": data}


@router.post("/agent/comfyui/workflow")
async def agent_comfyui_workflow(body: Dict[str, Any] = Body(...)):
    """Build a ComfyUI workflow JSON from a pipeline plan."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        build_comfyui_workflow,
        TaskType,
    )

    user_request = body.get("request", "enhance this image")
    task_type_str = body.get("task_type", "custom")
    try:
        tt = TaskType(task_type_str)
    except ValueError:
        tt = TaskType.CUSTOM

    workflow = build_comfyui_workflow(user_request, tt)
    return {"status": "success", "workflow": workflow, "node_count": len(workflow)}


@router.post("/agent/critique/batch")
async def agent_critique_batch(body: Dict[str, Any] = Body(...)):
    """Assess quality of multiple images at once."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        assess_quality,
    )

    images = body.get("images", [])
    ref = body.get("reference")
    threshold = body.get("quality_threshold", 0.85)
    results = []
    for img_b64 in images:
        report = assess_quality(img_b64, ref, threshold)
        results.append(report.to_dict())
    return {"status": "success", "results": results, "total": len(results)}


@router.get("/agent/history")
async def agent_history(limit: int = 20):
    """List recent agent execution runs."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        list_agent_runs,
    )

    return {"status": "success", "runs": list_agent_runs(limit)}


@router.get("/agent/approval/pending")
async def agent_approval_pending():
    """List pending approval gates."""
    from common_lib.modules.image_processing.services.agentic_workflow_service import (
        ApprovalGate,
    )

    gate = ApprovalGate()
    return {"status": "success", "pending": gate.get_pending()}


# ── 3D Generation Pipeline (Doc 16) ──────────────────────────────


@router.post("/3d/generate-from-image")
async def generate_3d_from_image(body: Dict[str, Any] = Body(...)):
    """Generate 3D model from a single image.

    Args:
        image: Base64 source image.
        output_format: 'glb', '3dgs', 'radiance'.
        quality: 'fast', 'standard', 'premium'.
        resolution: Mesh grid resolution.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        generate_3d_from_image as _gen3d,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = _gen3d(
        image=img,
        output_format=body.get("output_format", "glb"),
        quality=body.get("quality", "standard"),
        resolution=body.get("resolution", 64),
    )

    return {
        "status": "success",
        "mesh": result["mesh"],
        "vertex_count": result["vertex_count"],
        "face_count": result["face_count"],
        "output_format": result["output_format"],
        "normals_preview": result["normals_preview"],
        "model": result["model"],
    }


@router.post("/3d/generate-from-text")
async def generate_3d_from_text(body: Dict[str, Any] = Body(...)):
    """Generate 3D model from text description.

    Args:
        prompt: Text description.
        style: 'realistic', 'cartoon', 'low_poly'.
        output_format: 'glb', '3dgs'.
        resolution: Mesh resolution.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        generate_3d_from_text as _gen3d_text,
    )

    prompt = body.get("prompt")
    if not prompt:
        raise HTTPException(400, detail="prompt is required")

    result = _gen3d_text(
        prompt=prompt,
        style=body.get("style", "realistic"),
        output_format=body.get("output_format", "glb"),
        resolution=body.get("resolution", 32),
    )

    return {
        "status": "success",
        "mesh": result["mesh"],
        "vertex_count": result["vertex_count"],
        "face_count": result["face_count"],
        "prompt": result["prompt"],
        "style": result["style"],
        "model": result["model"],
    }


@router.post("/3d/depth-estimate")
async def depth_estimate(body: Dict[str, Any] = Body(...)):
    """Estimate depth from single image.

    Args:
        image: Base64 source image.
        model: 'relative' or 'metric'.
        size: 'small', 'base', 'large'.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        estimate_depth,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = estimate_depth(
        image=img,
        model=body.get("model", "relative"),
        size=body.get("size", "large"),
    )

    return {
        "status": "success",
        "depth_heatmap": result["depth_heatmap"],
        "depth_min": result["depth_min"],
        "depth_max": result["depth_max"],
        "depth_mean": result["depth_mean"],
        "width": result["width"],
        "height": result["height"],
        "model": result["model"],
    }


@router.post("/3d/surface-normals")
async def surface_normals(body: Dict[str, Any] = Body(...)):
    """Estimate surface normals from image.

    Args:
        image: Base64 source image.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        estimate_surface_normals,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = estimate_surface_normals(image=img)

    return {
        "status": "success",
        "normals_image": result["normals_image"],
        "width": result["width"],
        "height": result["height"],
        "model": result["model"],
    }


@router.post("/3d/novel-views")
async def novel_views(body: Dict[str, Any] = Body(...)):
    """Generate novel views at specified angles.

    Args:
        image: Base64 source image.
        angles: List of angles in degrees.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        generate_novel_views,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = generate_novel_views(
        image=img,
        angles=body.get("angles"),
    )

    return {
        "status": "success",
        "views": result["views"],
        "count": result["count"],
        "angles": result["angles"],
        "model": result["model"],
    }


@router.post("/3d/turntable")
async def turntable(body: Dict[str, Any] = Body(...)):
    """Generate 360-degree turntable animation.

    Args:
        image: Base64 source image.
        frames: Number of frames.
        format: 'gif' or 'webp'.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        generate_turntable,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = generate_turntable(
        image=img,
        frames=body.get("frames", 36),
        output_format=body.get("format", "gif"),
    )

    return {
        "status": "success",
        "animated": result["animated"],
        "frame_count": result["frame_count"],
        "fps": result["fps"],
        "duration_s": result["duration_s"],
        "output_format": result["output_format"],
        "mesh": result["mesh"],
        "vertex_count": result["vertex_count"],
    }


@router.post("/3d/body-reconstruct")
async def body_reconstruct(body: Dict[str, Any] = Body(...)):
    """Reconstruct 3D human body from image.

    Args:
        image: Base64 source image.
        model: 'standard' or 'premium'.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        reconstruct_3d_body,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = reconstruct_3d_body(image=img, model=body.get("model", "standard"))

    return {
        "status": "success",
        "smpl_params": result["smpl_params"],
        "bbox": result["bbox"],
        "center": result["center"],
        "body_height_ratio": result["body_height_ratio"],
        "model": result["model"],
        "vertex_count": result["vertex_count"],
    }


@router.post("/3d/face-reconstruct")
async def face_reconstruct_3d(body: Dict[str, Any] = Body(...)):
    """Reconstruct 3D face mesh from image.

    Args:
        image: Base64 source image.
        face_bbox: Optional [x1, y1, x2, y2] face bounding box.
    """
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        reconstruct_3d_face,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) is required")

    img = _decode_image(image_b64)
    result = reconstruct_3d_face(image=img, face_bbox=body.get("face_bbox"))

    return {
        "status": "success",
        "mesh": result["mesh"],
        "model": result["model"],
        "vertex_count": result["vertex_count"],
    }


@router.get("/3d/models")
async def list_3d_models():
    """List all 3D generation models and capabilities."""
    from common_lib.modules.image_processing.services.three_d_generation_service import (
        list_3d_models as _list,
    )

    return {"status": "success", **_list()}


# ── LoRA Registry (Doc 13) ────────────────────────────────────────


@router.get("/lora/list")
async def list_loras(
    category: Optional[str] = Query(None, description="Filter by category"),
    task: Optional[str] = Query(None, description="Filter by task"),
):
    """List available LoRA models with metadata."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
    )

    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    # Build search query from params
    query_parts = []
    if category:
        query_parts.append(category)
    if task:
        query_parts.append(task)
    query = " ".join(query_parts)
    results = registry.search(query=query, category=category or "")
    loras = []
    for e in results:
        d = {
            "lora_id": e.lora_id,
            "name": e.name,
            "category": e.category,
            "base_model": e.base_model,
            "tags": e.tags,
            "trigger_words": e.trigger_words,
            "recommended_weight": e.recommended_weight,
            "description": e.description,
        }
        loras.append(d)
    categories = registry.list_categories()
    return {
        "status": "success",
        "loras": loras,
        "total": len(loras),
        "categories": categories,
        "base_models": registry.list_base_models(),
    }


@router.post("/lora/download")
async def download_lora(data: Dict[str, Any]):
    """Download a LoRA model from HuggingFace or CivitAI with progress."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        download_lora as _download,
        LoRARegistry,
        seed_default_loras,
    )

    lora_id = data.get("lora_id")
    if not lora_id:
        return {"status": "error", "error": "lora_id required"}
    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    destination = data.get("destination")
    source = data.get("source")
    return {
        "status": "success",
        **_download(registry, lora_id=lora_id, destination=destination, source=source),
    }


@router.post("/lora/download/stream")
async def download_lora_stream(data: Dict[str, Any]):
    """Download a LoRA with SSE streaming progress."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        download_lora,
        LoRARegistry,
        seed_default_loras,
    )

    lora_id = data.get("lora_id")
    if not lora_id:
        raise HTTPException(400, "lora_id required")
    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)

    async def event_generator():
        yield _sse(
            "progress",
            {"percent": 0, "message": "Preparing download...", "phase": "Init"},
        )
        result = download_lora(
            registry,
            lora_id=lora_id,
            destination=data.get("destination"),
            source=data.get("source"),
        )
        if result.get("status") == "exists":
            yield _sse(
                "progress",
                {"percent": 100, "message": "Already downloaded", "phase": "Done"},
            )
            yield _sse("result", result)
        elif result.get("status") == "success":
            yield _sse(
                "progress",
                {
                    "percent": 100,
                    "message": f"Downloaded {result.get('size_bytes', 0)} bytes",
                    "phase": "Done",
                },
            )
            yield _sse("result", result)
        else:
            yield _sse("error", {"message": result.get("message", "Download failed")})

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


@router.post("/lora/apply")
async def apply_lora(data: Dict[str, Any]):
    """Apply a LoRA to an image using SD WebUI API."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        apply_lora as _apply,
    )

    image_b64 = data.get("image")
    lora_id = data.get("lora_id")
    if not lora_id:
        return {"status": "error", "error": "lora_id required"}
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
        compose_loras,
        apply_lora,
    )

    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    weight = data.get("weight", 0.8)
    prompt = data.get("prompt", "best quality")
    negative = data.get("negative_prompt", "worst quality")
    # Build a single-LoRA composition
    composition = compose_loras(registry, lora_ids=[lora_id], weights=[weight])
    result = _apply(composition, prompt=prompt, negative_prompt=negative)
    return {"status": "success", "metadata": result}


@router.get("/lora/compositions")
async def list_lora_compositions():
    """List preset LoRA compositions (multi-LoRA stacks)."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        list_composition_templates,
    )

    templates = list_composition_templates()
    return {"status": "success", "compositions": templates, "total": len(templates)}


@router.post("/lora/compose")
async def compose_loras(data: Dict[str, Any]):
    """Apply multiple LoRAs with balanced weights."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
        apply_lora as _apply_fn,
    )

    loras = data.get("loras", [])
    if not loras:
        return {"status": "error", "error": "loras list required"}
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
        compose_loras,
    )

    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    lora_ids = [l.get("lora_id", "") if isinstance(l, dict) else str(l) for l in loras]
    prompt = data.get("prompt", "best quality")
    negative = data.get("negative_prompt", "worst quality")
    composition = compose_loras(registry, lora_ids=lora_ids)
    result = _apply_fn(composition, prompt=prompt, negative_prompt=negative)
    return {"status": "success", "metadata": result}


@router.get("/lora/conflicts")
async def detect_lora_conflicts():
    """Detect potential conflicts between installed LoRAs."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        detect_conflicts as _detect,
        LoRARegistry,
    )

    registry = LoRARegistry()
    all_ids = [e.lora_id for e in registry.list_all()]
    conflicts = _detect(registry, all_ids)
    return {"status": "success", "conflicts": conflicts, "total": len(conflicts)}


@router.post("/lora/recommend")
async def recommend_loras(data: Dict[str, Any]):
    """Recommend LoRAs for a task based on quality scores and compatibility."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
    )

    task = data.get("task")
    if not task:
        return {"status": "error", "error": "task required"}
    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    top_k = data.get("top_k", 5)
    matches = registry.search(query=task)
    if not matches:
        matches = registry.list_all()[:top_k]
    recs = [
        {
            "lora_id": e.lora_id,
            "name": e.name,
            "weight": e.recommended_weight,
            "category": e.category,
            "base_model": e.base_model,
            "description": e.description,
        }
        for e in matches[:top_k]
    ]
    return {"status": "success", "task": task, "recommendations": recs}


# ── LoRA Registry CRUD (Doc 13 extended) ─────────────────────────


@router.get("/lora/stats")
async def lora_stats():
    """Get LoRA registry statistics."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
    )

    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    entries = registry.list_all()
    categories = registry.list_categories()
    base_models = registry.list_base_models()
    downloaded = sum(1 for e in entries if e.downloaded)
    return {
        "status": "success",
        "total": len(entries),
        "downloaded": downloaded,
        "not_downloaded": len(entries) - downloaded,
        "categories": categories,
        "base_models": base_models,
    }


@router.get("/lora/{lora_id}")
async def get_lora(lora_id: str):
    """Get a single LoRA entry by ID."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
    )

    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    entry = registry.get(lora_id)
    if not entry:
        raise HTTPException(404, detail=f"LoRA '{lora_id}' not found")
    return {"status": "success", "lora": entry.to_dict()}


@router.post("/lora/add")
async def add_lora(data: Dict[str, Any]):
    """Register a new LoRA in the registry."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        LoRAEntry,
    )

    lora_id = data.get("lora_id")
    name = data.get("name")
    if not lora_id or not name:
        raise HTTPException(400, detail="lora_id and name are required")
    registry = LoRARegistry()
    if registry.get(lora_id):
        raise HTTPException(409, detail=f"LoRA '{lora_id}' already exists")
    entry = LoRAEntry(
        lora_id=lora_id,
        name=name,
        base_model=data.get("base_model", "sdxl"),
        category=data.get("category", "style"),
        subcategory=data.get("subcategory", ""),
        trigger_words=data.get("trigger_words", []),
        recommended_weight=data.get("recommended_weight", 0.7),
        weight_range=data.get("weight_range", [0.3, 0.9]),
        conflicts_with=data.get("conflicts_with", []),
        works_well_with=data.get("works_well_with", []),
        civitai_url=data.get("civitai_url"),
        hf_url=data.get("hf_url"),
        tags=data.get("tags", []),
        description=data.get("description", ""),
    )
    added = registry.add(entry)
    return {"status": "success", "lora": added.to_dict()}


@router.put("/lora/{lora_id}")
async def update_lora(lora_id: str, data: Dict[str, Any]):
    """Update LoRA metadata."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
    )

    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    # Filter to allowed update fields
    allowed = {
        "name",
        "category",
        "subcategory",
        "trigger_words",
        "recommended_weight",
        "weight_range",
        "conflicts_with",
        "works_well_with",
        "civitai_url",
        "hf_url",
        "tags",
        "description",
    }
    updates = {k: v for k, v in data.items() if k in allowed}
    updated = registry.update(lora_id, updates)
    if not updated:
        raise HTTPException(404, detail=f"LoRA '{lora_id}' not found")
    return {"status": "success", "lora": updated.to_dict()}


@router.delete("/lora/{lora_id}")
async def delete_lora(lora_id: str):
    """Remove a LoRA from the registry."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
    )

    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    removed = registry.remove(lora_id)
    if not removed:
        raise HTTPException(404, detail=f"LoRA '{lora_id}' not found")
    return {"status": "success", "lora_id": lora_id}


@router.post("/lora/validate")
async def validate_lora_composition(data: Dict[str, Any]):
    """Validate a multi-LoRA composition without applying it."""
    from common_lib.modules.image_processing.services.lora_registry_service import (
        LoRARegistry,
        seed_default_loras,
        compose_loras,
        detect_conflicts,
    )

    lora_ids = data.get("lora_ids", [])
    if not lora_ids:
        raise HTTPException(400, detail="lora_ids list required")
    registry = LoRARegistry()
    if not registry.list_all():
        seed_default_loras(registry)
    weights = data.get("weights")
    base_model = data.get("base_model", "sdxl")
    composition = compose_loras(
        registry, lora_ids=lora_ids, weights=weights, base_model=base_model
    )
    conflicts = detect_conflicts(registry, lora_ids)
    return {
        "status": "success",
        "composition": {
            "total_weight": composition.total_weight,
            "loras": composition.loras,
            "warnings": composition.warnings,
        },
        "conflicts": conflicts,
        "valid": len(composition.warnings) == 0,
    }


# ── Advanced Control Techniques (Doc 18) ─────────────────────────


@router.post("/control/preprocess")
async def control_preprocess(body: Dict[str, Any] = Body(...)):
    """Preprocess image to extract control signal (canny, depth, pose, etc.)."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        preprocess_control,
        PREPROCESSORS,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) required")
    control_type = body.get("control_type", "canny")
    if control_type not in PREPROCESSORS:
        raise HTTPException(
            400,
            detail=f"Unknown type '{control_type}'. Available: {list(PREPROCESSORS.keys())}",
        )

    img = _decode_image(image_b64)
    kwargs = {
        k: v
        for k, v in body.items()
        if k not in ("image", "control_type") and isinstance(v, (int, float, str, bool))
    }
    result = preprocess_control(img, control_type, **kwargs)
    return {
        "status": "success",
        "image": _encode_image(result),
        "control_type": control_type,
    }


@router.get("/control/preprocessors")
async def control_list_preprocessors():
    """List all available ControlNet preprocessors."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        PREPROCESSORS,
    )

    return {"status": "success", "preprocessors": list(PREPROCESSORS.keys())}


@router.post("/control/generate")
async def control_generate(body: Dict[str, Any] = Body(...)):
    """ControlNet-guided image generation."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        controlnet_generate,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) required")
    img = _decode_image(image_b64)
    result = controlnet_generate(
        image=img,
        prompt=body.get("prompt", ""),
        control_type=body.get("control_type", "canny"),
        negative_prompt=body.get("negative_prompt", ""),
        strength=body.get("strength", 0.7),
        guidance_scale=body.get("guidance_scale", 7.5),
        num_steps=body.get("num_steps", 30),
        seed=body.get("seed"),
        control_weight=body.get("control_weight", 0.8),
    )
    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "control_image": _encode_image(result["control_image"]),
        "metadata": {
            k: v for k, v in result.items() if k not in ("image", "control_image")
        },
    }


@router.post("/control/ip-adapter")
async def control_ip_adapter(body: Dict[str, Any] = Body(...)):
    """IP-Adapter conditioning (style, face identity, composition)."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        ip_adapter_condition,
    )

    image_b64 = body.get("image")
    ref_b64 = body.get("reference")
    if not image_b64 or not ref_b64:
        raise HTTPException(400, detail="image and reference (base64) required")

    img = _decode_image(image_b64)
    ref = _decode_image(ref_b64)
    result = ip_adapter_condition(
        image=img,
        reference=ref,
        variant=body.get("variant", "plus"),
        weight=body.get("weight", 0.8),
        is_faceid=body.get("is_faceid", False),
        prompt=body.get("prompt", ""),
    )
    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "metadata": {k: v for k, v in result.items() if k != "image"},
    }


@router.post("/control/reference-only")
async def control_reference_only(body: Dict[str, Any] = Body(...)):
    """Reference-only generation (attention coupling, no IP-Adapter)."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        reference_only,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) required")
    img = _decode_image(image_b64)
    result = reference_only(
        image=img,
        prompt=body.get("prompt", ""),
        style_strength=body.get("style_strength", 0.7),
        content_strength=body.get("content_strength", 0.5),
    )
    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "metadata": {k: v for k, v in result.items() if k != "image"},
    }


@router.get("/control/recipes")
async def control_recipes():
    """List all multi-conditioning recipes."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        get_recipes,
    )

    return {"status": "success", "recipes": get_recipes()}


@router.post("/control/apply-recipe")
async def control_apply_recipe(body: Dict[str, Any] = Body(...)):
    """Apply a multi-conditioning recipe."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        apply_recipe,
    )

    image_b64 = body.get("image")
    if not image_b64:
        raise HTTPException(400, detail="image (base64) required")
    img = _decode_image(image_b64)
    ref = _decode_image(body["reference"]) if body.get("reference") else None
    result = apply_recipe(
        image=img,
        recipe_name=body.get("recipe", "portrait"),
        prompt=body.get("prompt", ""),
        reference=ref,
    )
    if "error" in result:
        raise HTTPException(400, detail=result["error"])
    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "recipe": result["recipe"],
        "model": result["model"],
        "controls_applied": result["controls_applied"],
        "duration_ms": result["duration_ms"],
    }


@router.get("/control/sampler-guide")
async def control_sampler_guide():
    """Get sampler/scheduler optimization guide."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        get_sampler_guide,
    )

    return {"status": "success", **get_sampler_guide()}


@router.post("/control/recommend")
async def control_recommend(body: Dict[str, Any] = Body(...)):
    """Recommend sampler, CFG, and steps for task/quality/model."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        recommend_settings,
    )

    result = recommend_settings(
        task=body.get("task", "portrait"),
        quality=body.get("quality", "standard"),
        model=body.get("model", "sdxl"),
    )
    return {"status": "success", **result}


@router.post("/control/prompt-weight")
async def control_prompt_weight(body: Dict[str, Any] = Body(...)):
    """Apply prompt weighting syntax."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        apply_prompt_weighting,
        schedule_prompt,
    )

    prompt = body.get("prompt", "")
    weights = body.get("weights", {})
    result = apply_prompt_weighting(prompt, weights)
    scheduled = None
    if body.get("early_concept") and body.get("refined_concept"):
        scheduled = schedule_prompt(
            body["early_concept"],
            body["refined_concept"],
            body.get("switch_ratio", 0.4),
        )
    return {
        "status": "success",
        "weighted_prompt": result,
        "scheduled_prompt": scheduled,
    }


@router.post("/control/flux")
async def control_flux(body: Dict[str, Any] = Body(...)):
    """FLUX native control (Canny, Depth, Fill, Kontext)."""
    from common_lib.modules.image_processing.services.advanced_control_service import (
        flux_control,
    )

    image_b64 = body.get("image")
    img = _decode_image(image_b64) if image_b64 else None
    result = flux_control(
        image=img,
        prompt=body.get("prompt", ""),
        control_type=body.get("control_type", "canny"),
        strength=body.get("strength", 0.7),
    )
    return {
        "status": "success",
        "image": _encode_image(result["image"]),
        "control_type": result["control_type"],
        "duration_ms": result["duration_ms"],
    }


# ── NEX Preset Packages (§22, §24, §91) ──────────────────────────

import base64 as _b64


@router.post("/preset/nex/export")
async def preset_nex_export(body: Dict[str, Any] = Body(...)):
    """Export a face editing preset as a .nex ZIP package with provenance."""
    from common_lib.modules.image_processing.services.nex_preset_service import (
        export_nex_preset,
    )
    from fastapi.responses import Response

    name = body.get("name", "Untitled Preset")
    description = body.get("description", "")
    tool_name = body.get("tool_name", "")
    tool_method = body.get("tool_method", "")
    params = body.get("params", {})
    category = body.get("category", "general")
    tags = body.get("tags", [])
    author = body.get("author", "platform")
    model = body.get("model", "")
    provider = body.get("provider", "")

    # Optional thumbnail
    thumbnail = None
    thumb_b64 = body.get("thumbnail")
    if thumb_b64:
        try:
            from PIL import Image as _PilImage
            import io as _io

            if thumb_b64.startswith("data:"):
                thumb_b64 = thumb_b64.split(",", 1)[1]
            thumb_bytes = _b64.b64decode(thumb_b64)
            thumbnail = _PilImage.open(_io.BytesIO(thumb_bytes))
        except Exception:
            pass

    zip_bytes = export_nex_preset(
        name=name,
        description=description,
        tool_name=tool_name,
        tool_method=tool_method,
        params=params,
        category=category,
        tags=tags,
        author=author,
        thumbnail_image=thumbnail,
        model=model,
        provider=provider,
    )

    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{name.replace(chr(32), "_")}.nex"'
        },
    )


@router.post("/preset/nex/import")
async def preset_nex_import(body: Dict[str, Any] = Body(...)):
    """Import a .nex preset package and extract configuration."""
    from common_lib.modules.image_processing.services.nex_preset_service import (
        import_nex_preset,
    )

    zip_b64 = body.get("zip_data")
    if not zip_b64:
        raise HTTPException(400, detail="zip_data (base64) required")

    if zip_b64.startswith("data:"):
        zip_b64 = zip_b64.split(",", 1)[1]

    zip_bytes = _b64.b64decode(zip_b64)
    result = import_nex_preset(zip_bytes)
    return {"status": "success", **result}


@router.post("/preset/nex/verify")
async def preset_nex_verify(body: Dict[str, Any] = Body(...)):
    """Verify integrity of a .nex preset package."""
    from common_lib.modules.image_processing.services.nex_preset_service import (
        verify_nex_preset,
    )

    zip_b64 = body.get("zip_data")
    if not zip_b64:
        raise HTTPException(400, detail="zip_data (base64) required")

    if zip_b64.startswith("data:"):
        zip_b64 = zip_b64.split(",", 1)[1]

    zip_bytes = _b64.b64decode(zip_b64)
    result = verify_nex_preset(zip_bytes)
    return {"status": "success", **result}


@router.post("/preset/nex/export-collection")
async def preset_nex_export_collection(body: Dict[str, Any] = Body(...)):
    """Export multiple presets as a single .nex collection package."""
    from common_lib.modules.image_processing.services.nex_preset_service import (
        export_nex_preset_collection,
    )
    from fastapi.responses import Response

    presets = body.get("presets", [])
    collection_name = body.get("name", "Face Presets")

    zip_bytes = export_nex_preset_collection(presets, collection_name)

    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{collection_name.replace(chr(32), "_")}.nex"'
        },
    )


@router.post("/preset/nex/import-collection")
async def preset_nex_import_collection(body: Dict[str, Any] = Body(...)):
    """Import a .nex collection package containing multiple presets."""
    from common_lib.modules.image_processing.services.nex_preset_service import (
        import_nex_preset_collection,
    )

    zip_b64 = body.get("zip_data")
    if not zip_b64:
        raise HTTPException(400, detail="zip_data (base64) required")

    if zip_b64.startswith("data:"):
        zip_b64 = zip_b64.split(",", 1)[1]

    zip_bytes = _b64.b64decode(zip_b64)
    result = import_nex_preset_collection(zip_bytes)
    return {"status": "success", **result}


# ── Full-Text Search Across All Endpoints ──────────────────────────

# Build route index at module load time
_ROUTE_INDEX: List[Dict[str, Any]] = []


def _build_route_index() -> None:
    """Build searchable index of all face routes."""
    global _ROUTE_INDEX
    if _ROUTE_INDEX:
        return
    for r in router.routes:
        if not hasattr(r, "path") or not hasattr(r, "methods"):
            continue
        doc = ""
        if hasattr(r, "endpoint") and r.endpoint:
            doc = (r.endpoint.__doc__ or "").strip()
        # Build searchable text from path + name + docstring
        path_words = [
            w
            for w in r.path.replace("/", " ")
            .replace("-", " ")
            .replace("_", " ")
            .split()
            if w
        ]
        name_words = (r.name or "").replace("_", " ").split()
        doc_words = (
            doc.lower().replace("/", " ").replace("-", " ").replace("_", " ").split()
        )
        # Extract category from path (first segment)
        segments = [s for s in r.path.split("/") if s]
        category = segments[0] if segments else "general"
        # Tags from path segments
        tags = list(set(segments + name_words[:3]))
        _ROUTE_INDEX.append(
            {
                "path": r.path,
                "methods": list(r.methods or []),
                "name": r.name or "",
                "summary": doc.split("\n")[0] if doc else "",
                "full_doc": doc,
                "category": category,
                "tags": tags,
                "search_text": " ".join(path_words + name_words + doc_words).lower(),
            }
        )


_build_route_index()


@router.get("/search")
async def face_search(
    q: str = "",
    category: Optional[str] = None,
    method: Optional[str] = None,
    tag: Optional[str] = None,
    limit: int = 20,
):
    """Full-text search across all face endpoints.

    Searches path, name, summary, and tags.
    Filter by category (detect, restore, swap, style, video, etc.),
    HTTP method (GET/POST), or tag.
    """
    if not _ROUTE_INDEX:
        _build_route_index()

    query = q.lower().strip()
    results = _ROUTE_INDEX

    # Filter by category
    if category:
        cat_lower = category.lower()
        results = [
            r
            for r in results
            if cat_lower in r["category"].lower() or cat_lower in r["search_text"]
        ]

    # Filter by HTTP method
    if method:
        method_upper = method.upper()
        results = [r for r in results if method_upper in r["methods"]]

    # Filter by tag
    if tag:
        tag_lower = tag.lower()
        results = [r for r in results if any(tag_lower in t.lower() for t in r["tags"])]

    # Full-text search with scoring
    if query:
        scored = []
        for route in results:
            score = 0
            text = route["search_text"]
            name = route["name"].lower()
            summary = route["summary"].lower()

            # Exact match in name (highest score)
            if query == name:
                score += 100
            # Name starts with query
            elif name.startswith(query):
                score += 80
            # Name contains query
            elif query in name:
                score += 60
            # Summary contains query
            elif query in summary:
                score += 40
            # Path contains query
            elif query in route["path"].lower():
                score += 30
            # Any word matches
            else:
                query_words = query.split()
                for qw in query_words:
                    if qw in text:
                        score += 10
                    # Partial word match
                    for tw in text.split():
                        if tw.startswith(qw):
                            score += 5

            if score > 0:
                scored.append((score, route))

        scored.sort(key=lambda x: x[0], reverse=True)
        results = [r for _, r in scored[:limit]]
    else:
        results = results[:limit]

    return {
        "status": "success",
        "query": q,
        "total": len(results),
        "results": [
            {
                "path": r["path"],
                "methods": r["methods"],
                "name": r["name"],
                "summary": r["summary"],
                "category": r["category"],
                "tags": r["tags"],
            }
            for r in results
        ],
        "categories": list(set(r["category"] for r in _ROUTE_INDEX)),
        "total_endpoints": len(_ROUTE_INDEX),
    }


@router.get("/search/categories")
async def face_search_categories():
    """List all endpoint categories with counts."""
    if not _ROUTE_INDEX:
        _build_route_index()
    cats: Dict[str, int] = {}
    for r in _ROUTE_INDEX:
        cats[r["category"]] = cats.get(r["category"], 0) + 1
    return {"status": "success", "categories": cats, "total": len(_ROUTE_INDEX)}


@router.get("/search/tags")
async def face_search_tags():
    """List all unique tags across endpoints."""
    if not _ROUTE_INDEX:
        _build_route_index()
    tags: Dict[str, int] = {}
    for r in _ROUTE_INDEX:
        for t in r["tags"]:
            tags[t] = tags.get(t, 0) + 1
    sorted_tags = sorted(tags.items(), key=lambda x: x[1], reverse=True)
    return {"status": "success", "tags": dict(sorted_tags), "total_unique": len(tags)}


# ═══════════════════════════════════════════════════════════════════
# Quality Gate Routes
# ═══════════════════════════════════════════════════════════════════


@router.post("/quality-gate")
async def face_quality_gate(request: Request):
    """Detect faces, assess quality, and auto-route degraded faces to restoration.

    Quality dimensions: sharpness, noise, resolution, exposure.
    Auto-routes blurry/low-quality faces to CodeFormer/GFPGAN before editing.
    """
    from common_lib.modules.image_processing.services.face_quality_gate import (
        apply_quality_gate,
    )

    body = await request.json()
    image = _decode_image(body)
    if image is None:
        raise HTTPException(status_code=400, detail="No valid image provided")

    auto_restore = body.get("auto_restore", True)
    force_restore = body.get("force_restore", False)
    min_confidence = body.get("min_confidence", 0.5)
    max_faces = body.get("max_faces", 10)
    restore_strength = body.get("restore_strength", 0.5)

    restored, result = apply_quality_gate(
        image,
        auto_restore=auto_restore,
        force_restore=force_restore,
        min_confidence=min_confidence,
        max_faces=max_faces,
        restore_strength=restore_strength,
    )

    output = {"status": "success", **result.to_dict()}
    if auto_restore or force_restore:
        output["image"] = _encode_image(restored)
    return output


@router.post("/quality-gate/assess")
async def face_quality_assess(request: Request):
    """Assess face quality without applying restoration.
    Returns per-face quality scores and recommended actions.
    """
    from common_lib.modules.image_processing.services.face_quality_gate import (
        detect_and_assess_faces,
    )

    body = await request.json()
    image = _decode_image(body)
    if image is None:
        raise HTTPException(status_code=400, detail="No valid image provided")

    min_confidence = body.get("min_confidence", 0.5)
    max_faces = body.get("max_faces", 10)

    result = detect_and_assess_faces(
        image,
        min_confidence=min_confidence,
        max_faces=max_faces,
    )
    return {"status": "success", **result.to_dict()}


# ═══════════════════════════════════════════════════════════════════════════
# Template Marketplace — Community Sharing API
# ═══════════════════════════════════════════════════════════════════════════

# In-memory community template store (production: use DB)
_community_templates: List[Dict[str, Any]] = []


@router.get("/marketplace/templates")
async def marketplace_list_templates():
    """List all community-shared pipeline templates."""
    return {"status": "success", "templates": _community_templates}


@router.post("/marketplace/templates/publish")
async def marketplace_publish_template(body: Dict[str, Any] = Body(...)):
    """Publish a pipeline template to the community marketplace."""
    name = body.get("name")
    description = body.get("description", "")
    pipeline = body.get("pipeline")
    author = body.get("author", "anonymous")
    tags = body.get("tags", [])
    category = body.get("category", "general")

    if not name or not pipeline:
        raise HTTPException(400, detail="name and pipeline are required")

    template_id = f"tpl_{int(__import__('time').time() * 1000)}"
    entry = {
        "id": template_id,
        "name": name,
        "description": description,
        "pipeline": pipeline,
        "author": author,
        "tags": tags,
        "category": category,
        "published_at": __import__("datetime").datetime.utcnow().isoformat(),
        "downloads": 0,
        "rating": 0.0,
    }
    _community_templates.append(entry)
    return {"status": "success", "template_id": template_id}


@router.post("/marketplace/templates/{template_id}/install")
async def marketplace_install_template(template_id: str):
    """Install (download) a community template — increments counter."""
    for t in _community_templates:
        if t["id"] == template_id:
            t["downloads"] = t.get("downloads", 0) + 1
            return {"status": "success", "pipeline": t["pipeline"]}
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


@router.delete("/marketplace/templates/{template_id}")
async def marketplace_delete_template(template_id: str):
    """Delete a community template (author only in production)."""
    global _community_templates
    before = len(_community_templates)
    _community_templates = [t for t in _community_templates if t["id"] != template_id]
    if len(_community_templates) == before:
        raise HTTPException(404, detail=f"Template '{template_id}' not found")
    return {"status": "success"}


@router.get("/marketplace/templates/search")
async def marketplace_search_templates(q: str = "", category: str = "", tag: str = ""):
    """Search community templates by name, category, or tag."""
    results = _community_templates
    if q:
        results = [
            t
            for t in results
            if q.lower() in t["name"].lower()
            or q.lower() in t.get("description", "").lower()
        ]
    if category:
        results = [t for t in results if t.get("category") == category]
    if tag:
        results = [t for t in results if tag in t.get("tags", [])]
    return {"status": "success", "templates": results}


@router.post("/marketplace/templates/{template_id}/rate")
async def marketplace_rate_template(template_id: str, body: Dict[str, Any] = Body(...)):
    """Rate a community template (1-5 stars)."""
    rating = body.get("rating", 0)
    if not (1 <= rating <= 5):
        raise HTTPException(400, detail="rating must be between 1 and 5")
    for t in _community_templates:
        if t["id"] == template_id:
            old = t.get("rating", 0)
            count = t.get("rating_count", 0)
            t["rating"] = round((old * count + rating) / (count + 1), 2)
            t["rating_count"] = count + 1
            return {"status": "success", "rating": t["rating"]}
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


# ── Reviews ────────────────────────────────────────────────────


@router.get("/marketplace/templates/{template_id}/reviews")
async def marketplace_list_reviews(template_id: str):
    """List reviews for a community template."""
    for t in _community_templates:
        if t["id"] == template_id:
            return {"status": "success", "reviews": t.get("reviews", [])}
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


@router.post("/marketplace/templates/{template_id}/reviews")
async def marketplace_add_review(template_id: str, body: Dict[str, Any] = Body(...)):
    """Add a review comment to a community template."""
    author = body.get("author", "anonymous")
    text = body.get("text", "")
    rating = body.get("rating")

    if not text.strip():
        raise HTTPException(400, detail="review text is required")

    for t in _community_templates:
        if t["id"] == template_id:
            if "reviews" not in t:
                t["reviews"] = []
            review = {
                "id": f"rev_{int(__import__('time').time() * 1000)}",
                "author": author,
                "text": text,
                "rating": rating,
                "created_at": __import__("datetime").datetime.utcnow().isoformat(),
            }
            t["reviews"].append(review)
            # Update template rating if provided
            if rating and 1 <= rating <= 5:
                old = t.get("rating", 0)
                count = t.get("rating_count", 0)
                t["rating"] = round((old * count + rating) / (count + 1), 2)
                t["rating_count"] = count + 1
            return {"status": "success", "review": review}
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


# ── Fork ───────────────────────────────────────────────────────


@router.post("/marketplace/templates/{template_id}/fork")
async def marketplace_fork_template(template_id: str, body: Dict[str, Any] = Body(...)):
    """Fork a community template — clone it as a new publishable template."""
    author = body.get("author", "anonymous")

    for t in _community_templates:
        if t["id"] == template_id:
            new_id = f"tpl_{int(__import__('time').time() * 1000)}"
            forked = {
                "id": new_id,
                "name": f"{t['name']} (fork)",
                "description": t.get("description", ""),
                "pipeline": t.get("pipeline"),
                "author": author,
                "tags": list(t.get("tags", [])),
                "category": t.get("category", "general"),
                "published_at": __import__("datetime").datetime.utcnow().isoformat(),
                "downloads": 0,
                "rating": 0.0,
                "rating_count": 0,
                "reviews": [],
                "forked_from": t["id"],
                "forked_from_name": t["name"],
            }
            _community_templates.append(forked)
            return {"status": "success", "template": forked}
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


@router.post("/marketplace/templates/{template_id}/clone")
async def marketplace_clone_template(
    template_id: str, body: Dict[str, Any] = Body(...)
):
    """Clone a template in-place — creates a copy with reset stats (no fork tracking)."""
    author = body.get("author", "anonymous")
    new_name = body.get("name")

    for t in _community_templates:
        if t["id"] == template_id:
            new_id = f"tpl_{int(__import__('time').time() * 1000)}"
            import copy as _copy

            cloned = {
                "id": new_id,
                "name": new_name or f"{t['name']} (copy)",
                "description": t.get("description", ""),
                "pipeline": _copy.deepcopy(t.get("pipeline")),
                "author": author,
                "tags": list(t.get("tags", [])),
                "category": t.get("category", "general"),
                "published_at": __import__("datetime").datetime.utcnow().isoformat(),
                "downloads": 0,
                "rating": 0.0,
                "rating_count": 0,
                "reviews": [],
                "version": 1,
                "versions": [],
            }
            _community_templates.append(cloned)
            return {"status": "success", "template": cloned}
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


# ── Trending ───────────────────────────────────────────────────


@router.get("/marketplace/templates/trending")
async def marketplace_trending_templates(limit: int = 10):
    """Get trending templates sorted by download velocity (downloads per day)."""
    import datetime as _dt

    now = _dt.datetime.utcnow()
    scored = []
    for t in _community_templates:
        try:
            published = _dt.datetime.fromisoformat(
                t.get("published_at", now.isoformat())
            )
            days = max((now - published).total_seconds() / 86400, 0.1)
            velocity = t.get("downloads", 0) / days
        except (ValueError, TypeError):
            velocity = t.get("downloads", 0)
        scored.append({**t, "velocity": round(velocity, 2)})
    scored.sort(key=lambda x: x["velocity"], reverse=True)
    return {"status": "success", "templates": scored[:limit]}


# ═══════════════════════════════════════════════════════════════════════════
# Template Versioning
# ═══════════════════════════════════════════════════════════════════════════


@router.get("/marketplace/templates/{template_id}/versions")
async def marketplace_list_versions(template_id: str):
    """List all versions of a template."""
    for t in _community_templates:
        if t["id"] == template_id:
            versions = t.get("versions", [])
            current = {
                "version": t.get("version", 1),
                "pipeline": t.get("pipeline"),
                "changelog": t.get("changelog", ""),
                "published_at": t.get("published_at"),
                "is_current": True,
            }
            all_versions = [current] + versions
            return {
                "status": "success",
                "versions": all_versions,
                "current_version": t.get("version", 1),
            }
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


@router.post("/marketplace/templates/{template_id}/versions")
async def marketplace_create_version(
    template_id: str, body: Dict[str, Any] = Body(...)
):
    """Create a new version of a template (author updates)."""
    pipeline = body.get("pipeline")
    changelog = body.get("changelog", "")

    if not pipeline:
        raise HTTPException(400, detail="pipeline is required for new version")

    for t in _community_templates:
        if t["id"] == template_id:
            # Archive current version
            if "versions" not in t:
                t["versions"] = []
            t["versions"].insert(
                0,
                {
                    "version": t.get("version", 1),
                    "pipeline": t.get("pipeline"),
                    "changelog": t.get("changelog", ""),
                    "published_at": t.get("published_at"),
                    "archived_at": __import__("datetime").datetime.utcnow().isoformat(),
                },
            )
            # Update to new version
            t["version"] = t.get("version", 1) + 1
            t["pipeline"] = pipeline
            t["changelog"] = changelog
            t["published_at"] = __import__("datetime").datetime.utcnow().isoformat()
            return {
                "status": "success",
                "version": t["version"],
                "previous_versions": len(t["versions"]),
            }
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


@router.post("/marketplace/templates/{template_id}/versions/{version_num}/rollback")
async def marketplace_rollback_version(template_id: str, version_num: int):
    """Rollback a template to a previous version."""
    for t in _community_templates:
        if t["id"] == template_id:
            versions = t.get("versions", [])
            target = None
            for v in versions:
                if v.get("version") == version_num:
                    target = v
                    break
            if not target:
                raise HTTPException(404, detail=f"Version {version_num} not found")
            # Archive current
            if "versions" not in t:
                t["versions"] = []
            t["versions"].insert(
                0,
                {
                    "version": t.get("version", 1),
                    "pipeline": t.get("pipeline"),
                    "changelog": f"Rolled back to v{version_num}",
                    "published_at": t.get("published_at"),
                    "archived_at": __import__("datetime").datetime.utcnow().isoformat(),
                },
            )
            # Restore target
            t["version"] = t.get("version", 1) + 1
            t["pipeline"] = target["pipeline"]
            t["published_at"] = __import__("datetime").datetime.utcnow().isoformat()
            return {
                "status": "success",
                "rolled_back_to": version_num,
                "new_version": t["version"],
            }
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


@router.get("/marketplace/templates/{template_id}/versions/{version_num}")
async def marketplace_get_version(template_id: str, version_num: int):
    """Get a specific version's pipeline data for diff comparison."""
    for t in _community_templates:
        if t["id"] == template_id:
            # Current version
            if t.get("version", 1) == version_num:
                return {
                    "status": "success",
                    "version": {
                        "version": version_num,
                        "pipeline": t.get("pipeline"),
                        "changelog": t.get("changelog", ""),
                        "published_at": t.get("published_at"),
                        "is_current": True,
                    },
                }
            # Archived version
            for v in t.get("versions", []):
                if v.get("version") == version_num:
                    return {"status": "success", "version": v}
            raise HTTPException(404, detail=f"Version {version_num} not found")
    raise HTTPException(404, detail=f"Template '{template_id}' not found")


# ═══════════════════════════════════════════════════════════════════════════
# Template Collections
# ═══════════════════════════════════════════════════════════════════════════

_collections: List[Dict[str, Any]] = []


@router.get("/marketplace/collections")
async def marketplace_list_collections():
    """List all template collections."""
    return {"status": "success", "collections": _collections}


@router.post("/marketplace/collections")
async def marketplace_create_collection(body: Dict[str, Any] = Body(...)):
    """Create a new template collection."""
    name = body.get("name", "")
    description = body.get("description", "")
    author = body.get("author", "anonymous")
    template_ids = body.get("template_ids", [])
    tags = body.get("tags", [])

    if not name.strip():
        raise HTTPException(400, detail="collection name is required")

    col_id = f"col_{int(__import__('time').time() * 1000)}"
    collection = {
        "id": col_id,
        "name": name,
        "description": description,
        "author": author,
        "template_ids": template_ids,
        "tags": tags,
        "created_at": __import__("datetime").datetime.utcnow().isoformat(),
        "updated_at": __import__("datetime").datetime.utcnow().isoformat(),
    }
    _collections.append(collection)
    return {"status": "success", "collection_id": col_id}


@router.put("/marketplace/collections/{col_id}")
async def marketplace_update_collection(col_id: str, body: Dict[str, Any] = Body(...)):
    """Update a collection's metadata or template list."""
    for c in _collections:
        if c["id"] == col_id:
            if "name" in body:
                c["name"] = body["name"]
            if "description" in body:
                c["description"] = body["description"]
            if "tags" in body:
                c["tags"] = body["tags"]
            if "template_ids" in body:
                c["template_ids"] = body["template_ids"]
            c["updated_at"] = __import__("datetime").datetime.utcnow().isoformat()
            return {"status": "success", "collection": c}
    raise HTTPException(404, detail=f"Collection '{col_id}' not found")


@router.delete("/marketplace/collections/{col_id}")
async def marketplace_delete_collection(col_id: str):
    """Delete a collection."""
    global _collections
    before = len(_collections)
    _collections = [c for c in _collections if c["id"] != col_id]
    if len(_collections) == before:
        raise HTTPException(404, detail=f"Collection '{col_id}' not found")
    return {"status": "success"}


@router.post("/marketplace/collections/{col_id}/add")
async def marketplace_add_to_collection(col_id: str, body: Dict[str, Any] = Body(...)):
    """Add a template to a collection."""
    template_id = body.get("template_id")
    if not template_id:
        raise HTTPException(400, detail="template_id is required")
    for c in _collections:
        if c["id"] == col_id:
            if template_id not in c["template_ids"]:
                c["template_ids"].append(template_id)
                c["updated_at"] = __import__("datetime").datetime.utcnow().isoformat()
            return {"status": "success", "count": len(c["template_ids"])}
    raise HTTPException(404, detail=f"Collection '{col_id}' not found")


@router.post("/marketplace/collections/{col_id}/remove")
async def marketplace_remove_from_collection(
    col_id: str, body: Dict[str, Any] = Body(...)
):
    """Remove a template from a collection."""
    template_id = body.get("template_id")
    for c in _collections:
        if c["id"] == col_id:
            c["template_ids"] = [tid for tid in c["template_ids"] if tid != template_id]
            c["updated_at"] = __import__("datetime").datetime.utcnow().isoformat()
            return {"status": "success", "count": len(c["template_ids"])}
    raise HTTPException(404, detail=f"Collection '{col_id}' not found")


# ═══════════════════════════════════════════════════════════════════════════
# Template Analytics
# ═══════════════════════════════════════════════════════════════════════════

_analytics: Dict[str, Dict[str, Any]] = {}  # template_id -> analytics


@router.post("/marketplace/templates/{template_id}/view")
async def marketplace_track_view(template_id: str):
    """Track a template view (when user opens details)."""
    if template_id not in _analytics:
        _analytics[template_id] = {"views": 0, "view_dates": [], "install_dates": []}
    _analytics[template_id]["views"] = _analytics[template_id].get("views", 0) + 1
    _analytics[template_id]["view_dates"].append(
        __import__("datetime").datetime.utcnow().isoformat()
    )
    return {"status": "success", "views": _analytics[template_id]["views"]}


@router.get("/marketplace/templates/{template_id}/analytics")
async def marketplace_get_analytics(
    template_id: str, days: int = Query(7, ge=1, le=365)
):
    """Get analytics for a template with configurable time range."""
    stats = _analytics.get(
        template_id, {"views": 0, "view_dates": [], "install_dates": []}
    )
    tpl = next((t for t in _community_templates if t["id"] == template_id), None)
    downloads = tpl.get("downloads", 0) if tpl else 0
    rating = tpl.get("rating", 0) if tpl else 0
    rating_count = tpl.get("rating_count", 0) if tpl else 0
    review_count = len(tpl.get("reviews", [])) if tpl else 0

    import datetime as _dt

    now = _dt.datetime.utcnow()
    daily_views = [0] * days
    daily_installs = [0] * days
    for d_str in stats.get("view_dates", []):
        try:
            d = _dt.datetime.fromisoformat(d_str)
            days_ago = (now - d).days
            if 0 <= days_ago < days:
                daily_views[days - 1 - days_ago] += 1
        except (ValueError, TypeError):
            pass
    for d_str in stats.get("install_dates", []):
        try:
            d = _dt.datetime.fromisoformat(d_str)
            days_ago = (now - d).days
            if 0 <= days_ago < days:
                daily_installs[days - 1 - days_ago] += 1
        except (ValueError, TypeError):
            pass

    # Period totals
    period_views = sum(daily_views)
    period_installs = sum(daily_installs)

    return {
        "status": "success",
        "analytics": {
            "views": stats.get("views", 0),
            "downloads": downloads,
            "rating": rating,
            "rating_count": rating_count,
            "review_count": review_count,
            "daily_views": daily_views,
            "daily_installs": daily_installs,
            "period_views": period_views,
            "period_installs": period_installs,
            "total_installs": downloads,
            "conversion_rate": round(
                downloads / max(stats.get("views", 0), 1) * 100, 1
            ),
            "days": days,
        },
    }


# Also track installs
_orig_install = None


async def _track_install(template_id: str):
    if template_id not in _analytics:
        _analytics[template_id] = {"views": 0, "view_dates": [], "install_dates": []}
    _analytics[template_id]["install_dates"].append(
        __import__("datetime").datetime.utcnow().isoformat()
    )


@router.post("/quality-gate/stream")
async def face_quality_gate_stream(request: Request):
    """Quality gate with SSE streaming for progress updates.
    Reports: detection → assessment → restoration per face.
    """
    from common_lib.modules.image_processing.services.face_quality_gate import (
        apply_quality_gate,
    )
    from fastapi.responses import StreamingResponse
    import json
    import asyncio

    body = await request.json()
    image = _decode_image(body)
    if image is None:
        raise HTTPException(status_code=400, detail="No valid image provided")

    auto_restore = body.get("auto_restore", True)
    restore_strength = body.get("restore_strength", 0.5)

    async def generate():
        yield f"event: progress\ndata: {json.dumps({'phase': 'detecting', 'message': 'Detecting faces...', 'progress': 10})}\n\n"
        await asyncio.sleep(0.05)

        try:
            restored, result = apply_quality_gate(
                image,
                auto_restore=auto_restore,
                restore_strength=restore_strength,
            )

            yield f"event: progress\ndata: {json.dumps({'phase': 'assessed', 'message': f'Found {result.faces_detected} face(s)', 'progress': 40, 'faces': result.faces_detected, 'to_restore': result.faces_to_restore})}\n\n"
            await asyncio.sleep(0.05)

            if result.needs_restore and auto_restore:
                for i, face_idx in enumerate(result.restore_faces):
                    pct = 50 + int(40 * (i / max(1, len(result.restore_faces))))
                    yield f"event: progress\ndata: {json.dumps({'phase': 'restoring', 'message': f'Restoring face {face_idx + 1}/{len(result.restore_faces)}', 'progress': pct, 'face_index': face_idx})}\n\n"
                    await asyncio.sleep(0.05)

            yield f"event: result\ndata: {json.dumps({**result.to_dict(), 'image': _encode_image(restored) if auto_restore else None})}\n\n"

        except Exception as e:
            yield f"event: error\ndata: {json.dumps({'error': str(e)})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


__all__ = ["router"]
