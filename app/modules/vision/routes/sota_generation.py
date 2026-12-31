"""SOTA Image Generation REST endpoints — thin routers over the jobs module.

Models: Krea 2, Qwen-Image-2.1, Ming-Image-0.1-Design
All generation runs as jobs (DB-shaped ``JobRecord`` via the jobs module);
artifacts live on disk and only ref strings land in ``result_refs``.
"""

from __future__ import annotations

import json
import logging
import os
import threading
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from pydantic import BaseModel, Field

from app.modules.jobs.actor import capture_job_actor, owned_job_service

from common_lib.modules.image_processing.vision.sota_generation_service import (
    MODE_CAPABILITIES,
    SAMPLE_BATCH_JSON,
    SUPPORTED_MODELS,
    validate_model,
)

logger = logging.getLogger(__name__)
router = APIRouter(
    prefix="/sota",
    tags=["SOTA Image Generation"],
    dependencies=[Depends(capture_job_actor)],
)


# ---------------------------------------------------------------------------
# Request/Response Models
# ---------------------------------------------------------------------------


class SOTASingleRequest(BaseModel):
    """Single prompt generation request."""

    prompt: str = Field(..., description="Text prompt for generation")
    negative_prompt: str = Field("", description="Negative prompt")
    model: str = Field(..., description="Model identifier: krea-2-turbo, qwen21, ming")
    width: int = Field(1024, description="Width in pixels (multiple of 16/32)")
    height: int = Field(1024, description="Height in pixels (multiple of 16/32)")
    steps: int = Field(20, description="Number of inference steps")
    cfg: float = Field(1.0, description="Guidance scale (CFG)")
    seed: int = Field(0, description="Random seed (0 = random)")
    device: str = Field("cuda", description="Device: cuda or cpu")


class SOTASingleResponse(BaseModel):
    """Single prompt generation response."""

    task_id: str
    job_id: str
    status: str = "queued"
    message: str
    model: str


class SOTABatchRequest(BaseModel):
    """Batch generation request from JSON."""

    model: str = Field(..., description="Model identifier: krea-2-turbo, qwen21, ming")
    items: List[Dict[str, Any]] = Field(
        ...,
        description="List of generation items. Each item: "
        '{"prompt": str, "mode": "txt2img|img2img|inpaint|outpaint", '
        '"params": {"width": int, "height": int, "steps": int, "cfg": float, "seed": int, '
        '"strength": float, "pad": int, "source": int, "mask": str}}',
    )
    device: str = Field("cuda", description="Device: cuda or cpu")
    output_dir: Optional[str] = Field(None, description="Custom output directory")


class SOTABatchResponse(BaseModel):
    """Batch generation response."""

    task_id: str
    job_id: str
    status: str = "queued"
    message: str
    model: str
    total_items: int


class SOTATaskStatus(BaseModel):
    """Task status response."""

    task_id: str
    job_id: Optional[str] = None
    status: str  # queued/started, running, completed, failed, cancelled
    model: str
    progress: Optional[Dict[str, Any]] = None
    results: Optional[List[Dict[str, Any]]] = None
    result_refs: Optional[List[str]] = None
    error: Optional[str] = None
    created_at: float
    completed_at: Optional[float] = None


# ---------------------------------------------------------------------------
# Model validation
# ---------------------------------------------------------------------------

# Use shared constants from service module
MODE_CAPABILITIES = MODE_CAPABILITIES
SUPPORTED_MODELS = SUPPORTED_MODELS


def _validate_model(model: str) -> None:
    """Validate model identifier."""
    if not validate_model(model):
        raise HTTPException(
            status_code=400,
            detail=f"Unknown model: {model}. Supported: {list(SUPPORTED_MODELS)}",
        )


def _ensure_jobs() -> Any:
    """Register vision executors and return the actor-aware JobService proxy."""
    from app.modules.vision.runtime.job_executors import (
        ensure_vision_executors_registered,
    )

    ensure_vision_executors_registered()
    return owned_job_service()


# ---------------------------------------------------------------------------
# JobRecord -> legacy task-shape mapping
# ---------------------------------------------------------------------------

_JOB_TO_LEGACY: Dict[str, str] = {
    "queued": "started",
    "running": "running",
    "completed": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
}

_LEGACY_TO_JOB: Dict[str, str] = {
    "started": "queued",
    "queued": "queued",
    "running": "running",
    "completed": "completed",
    "failed": "failed",
    "cancelled": "cancelled",
}

_SOTA_KINDS: tuple[str, ...] = ("vision.sota.single", "vision.sota.batch")


def _to_timestamp(value: Any) -> float:
    if isinstance(value, datetime):
        return value.timestamp()
    try:
        return float(value)
    except (TypeError, ValueError):
        return 0.0


def _load_result_meta(result_refs: List[str]) -> List[Dict[str, Any]]:
    """Load b64-free ``result.json`` metadata for completed jobs."""
    results: List[Dict[str, Any]] = []
    for ref in result_refs:
        if not ref.endswith("result.json"):
            continue
        try:
            with open(ref, "r", encoding="utf-8") as fh:
                payload = json.load(fh)
            if isinstance(payload, dict):
                results.append(payload)
        except (OSError, ValueError):
            continue
    return results


def _job_to_task(record: Any) -> Dict[str, Any]:
    """Map a JobRecord snapshot onto the legacy SOTA task shape."""
    params: Dict[str, Any] = {}
    try:
        params = record.get_params() or {}
    except Exception:
        params = {}
    if not isinstance(params, dict):
        params = {}
    status: str = _JOB_TO_LEGACY.get(str(record.status), str(record.status))
    refs: List[str] = []
    try:
        refs = record.get_result_refs() or []
    except Exception:
        refs = []
    progress: Dict[str, Any] = {
        "current": float(record.progress or 0.0),
        "total": 100,
        "percent": float(record.progress or 0.0),
    }
    created_at: float = _to_timestamp(record.created_at)
    completed_at: Optional[float] = None
    if status in ("completed", "failed", "cancelled"):
        completed_at = _to_timestamp(record.updated_at)
    results: Optional[List[Dict[str, Any]]] = None
    if status == "completed":
        results = _load_result_meta([str(r) for r in refs])
    return {
        "task_id": str(record.id),
        "job_id": str(record.id),
        "status": status,
        "model": str(params.get("model", "")),
        "progress": progress,
        "results": results,
        "result_refs": [str(r) for r in refs],
        "error": record.error,
        "created_at": created_at,
        "completed_at": completed_at,
    }


def _lookup_task(task_id: str) -> Optional[Dict[str, Any]]:
    """Find a task in the jobs module, falling back to the legacy store."""
    svc = _ensure_jobs()
    record = svc.get(task_id)
    if record is not None:
        return _job_to_task(record)
    try:
        from common_lib.modules.image_processing.vision.sota_generation_service import (
            get_task_status as _legacy_get,
        )

        legacy = _legacy_get(task_id)
        if legacy is not None:
            task = dict(legacy)
            task.setdefault("job_id", task.get("task_id"))
            task.setdefault("result_refs", [])
            return task
    except Exception:  # noqa: BLE001
        logger.debug("sota: legacy task lookup failed for %s", task_id, exc_info=True)
    return None


# ---------------------------------------------------------------------------
# Sample JSON for batch generation
# ---------------------------------------------------------------------------


@router.get("/sample-batch-json")
async def get_sample_batch_json() -> Dict[str, Any]:
    """Get sample JSON format for batch generation."""
    return SAMPLE_BATCH_JSON


@router.get("/models")
async def list_models() -> Dict[str, Any]:
    """List all supported SOTA models with their capabilities."""
    return {
        "models": [
            {"id": model_id, **caps} for model_id, caps in MODE_CAPABILITIES.items()
        ]
    }


# ---------------------------------------------------------------------------
# Router Endpoints (job-backed)
# ---------------------------------------------------------------------------


@router.post("/generate/single", response_model=SOTASingleResponse)
async def generate_single(
    request: SOTASingleRequest,
):
    """Generate a single image using a SOTA model (jobs-backed).

    Supported models:
    - krea-2-turbo: Krea 2 Turbo (txt2img, img2img)
    - qwen21: Qwen-Image-2.1 (txt2img, img2img, inpaint, outpaint)
    - ming: Ming-Image-0.1-Design (txt2img only)
    """
    from app.modules.vision.runtime.job_executors import SOTA_SINGLE_KIND

    _validate_model(request.model)

    svc = _ensure_jobs()
    record = svc.submit(
        SOTA_SINGLE_KIND,
        params={
            "model": request.model,
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "width": request.width,
            "height": request.height,
            "steps": request.steps,
            "cfg": request.cfg,
            "seed": request.seed,
            "device": request.device,
        },
    )

    return SOTASingleResponse(
        task_id=record.id,
        job_id=record.id,
        status="queued",
        message=f"Generation queued for {request.model}",
        model=request.model,
    )


@router.post("/generate/batch", response_model=SOTABatchResponse)
async def generate_batch(
    request: SOTABatchRequest,
):
    """Generate a batch of images from JSON using a SOTA model (jobs-backed).

    The JSON format matches the sample returned by GET /sota/sample-batch-json.

    Supported models:
    - krea-2-turbo: Krea 2 Turbo (txt2img, img2img)
    - qwen21: Qwen-Image-2.1 (txt2img, img2img, inpaint, outpaint)
    - ming: Ming-Image-0.1-Design (txt2img only)
    """
    from app.modules.vision.runtime.job_executors import SOTA_BATCH_KIND

    _validate_model(request.model)

    if not request.items:
        raise HTTPException(status_code=400, detail="items list cannot be empty")

    svc = _ensure_jobs()
    record = svc.submit(
        SOTA_BATCH_KIND,
        params={
            "model": request.model,
            "items": request.items,
            "device": request.device,
        },
    )

    return SOTABatchResponse(
        task_id=record.id,
        job_id=record.id,
        status="queued",
        message=f"Batch generation queued for {request.model}",
        model=request.model,
        total_items=len(request.items),
    )


@router.post("/generate/batch/upload", response_model=SOTABatchResponse)
async def generate_batch_upload(
    model: str = Form(...),
    file: UploadFile = File(...),
    device: str = Form("cuda"),
    output_dir: Optional[str] = Form(None),
):
    """Upload a JSON file for batch generation (jobs-backed).

    The JSON file should contain an array of generation items.
    """
    from app.modules.vision.runtime.job_executors import SOTA_BATCH_KIND

    _validate_model(model)

    try:
        content = await file.read()
        items = json.loads(content.decode("utf-8"))

        if not isinstance(items, list):
            raise HTTPException(
                status_code=400, detail="JSON must be an array of generation items"
            )

    except json.JSONDecodeError as e:
        raise HTTPException(status_code=400, detail=f"Invalid JSON: {e}")

    svc = _ensure_jobs()
    record = svc.submit(
        SOTA_BATCH_KIND,
        params={"model": model, "items": items, "device": device},
    )

    return SOTABatchResponse(
        task_id=record.id,
        job_id=record.id,
        status="queued",
        message=f"Batch generation queued for {model}",
        model=model,
        total_items=len(items),
    )


@router.get("/tasks/{task_id}", response_model=SOTATaskStatus)
async def get_task_status_endpoint(task_id: str):
    """Get the status of a generation task (jobs-backed)."""
    task = _lookup_task(task_id)
    if not task:
        raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
    return SOTATaskStatus(**task)


@router.get("/tasks", response_model=List[SOTATaskStatus])
async def list_tasks_endpoint(
    status: Optional[str] = None,
    model: Optional[str] = None,
    limit: int = 50,
):
    """List all generation tasks with optional filters (jobs-backed)."""
    svc = _ensure_jobs()
    job_status: Optional[str] = None
    if status:
        job_status = _LEGACY_TO_JOB.get(status, status)
    tasks: List[Dict[str, Any]] = []
    for kind in _SOTA_KINDS:
        for record in svc.list(status=job_status, kind=kind, limit=limit):
            task = _job_to_task(record)
            if model and task.get("model") != model:
                continue
            tasks.append(task)
    tasks.sort(key=lambda t: t.get("created_at", 0.0), reverse=True)
    try:
        from common_lib.modules.image_processing.vision.sota_generation_service import (
            list_tasks as _legacy_list,
        )

        for legacy in _legacy_list(status=status, model=model, limit=limit):
            if any(t["task_id"] == legacy.get("task_id") for t in tasks):
                continue
            entry = dict(legacy)
            entry.setdefault("job_id", entry.get("task_id"))
            entry.setdefault("result_refs", [])
            tasks.append(entry)
    except Exception:  # noqa: BLE001
        logger.debug("sota: legacy task list failed", exc_info=True)
    return [SOTATaskStatus(**t) for t in tasks[:limit]]


@router.delete("/tasks/{task_id}")
async def cancel_task_endpoint(task_id: str):
    """Cancel a queued/running task (jobs-backed, cooperative)."""
    svc = _ensure_jobs()
    record = svc.get(task_id)
    if record is not None:
        if str(record.status) in ("completed", "failed"):
            raise HTTPException(
                status_code=400, detail=f"Cannot cancel task in {record.status} state"
            )
        svc.cancel(task_id)
        return {"status": "cancelled", "task_id": task_id, "job_id": task_id}
    try:
        from common_lib.modules.image_processing.vision.sota_generation_service import (
            cancel_task as _legacy_cancel,
            get_task_status as _legacy_get,
        )

        if _legacy_cancel(task_id):
            return {"status": "cancelled", "task_id": task_id, "job_id": task_id}
        task = _legacy_get(task_id)
        if not task:
            raise HTTPException(status_code=404, detail=f"Task {task_id} not found")
        if task.get("status") in ("completed", "failed"):
            raise HTTPException(
                status_code=400, detail=f"Cannot cancel task in {task['status']} state"
            )
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(
            status_code=404, detail=f"Task {task_id} not found"
        ) from exc
    return {"status": "cancelled", "task_id": task_id, "job_id": task_id}


@router.post("/generate/stream")
async def generate_single_stream(
    request: SOTASingleRequest,
    raw_request: Request,
):
    """Stream live generation progress and preview frames via SSE (ComfyUI-style).

    Emits newline-delimited SSE JSON events:
      - {"event": "started", "job_id": ..., "model": ..., "total_steps": ...}
      - {"event": "progress", "job_id": ..., "step": ..., "total_steps": ..., "progress": ..., "preview_b64": ...}
      - {"event": "completed", "job_id": ..., "image_b64": ..., "image_url": ..., "duration_ms": ...}
      - {"event": "cancelled", "job_id": ...}
      - {"event": "error", "job_id": ..., "message": ...}

    Disconnecting the client automatically cancels the underlying job.
    """
    import asyncio
    import json
    import time
    from fastapi.responses import StreamingResponse
    from app.modules.vision.runtime.job_executors import SOTA_SINGLE_KIND

    _validate_model(request.model)
    svc = _ensure_jobs()
    record = svc.submit(
        SOTA_SINGLE_KIND,
        params={
            "model": request.model,
            "prompt": request.prompt,
            "negative_prompt": request.negative_prompt,
            "width": request.width,
            "height": request.height,
            "steps": request.steps,
            "cfg": request.cfg,
            "seed": request.seed,
            "device": request.device,
        },
    )
    job_id = record.id
    total_steps = request.steps or 20
    started_at = time.monotonic()

    def _sse(payload: Dict[str, Any]) -> str:
        return f"data: {json.dumps(payload)}\n\n"

    async def _event_stream():
        yield _sse(
            {
                "event": "started",
                "job_id": job_id,
                "model": request.model,
                "total_steps": total_steps,
            }
        )

        last_key = None
        while True:
            if await raw_request.is_disconnected():
                try:
                    svc.cancel(job_id)
                except Exception:  # noqa: BLE001
                    pass
                yield _sse({"event": "cancelled", "job_id": job_id})
                return

            try:
                cur = svc.get(job_id)
            except Exception as exc:  # noqa: BLE001
                yield _sse({"event": "error", "job_id": job_id, "message": str(exc)})
                return

            if cur is None:
                yield _sse(
                    {
                        "event": "error",
                        "job_id": job_id,
                        "message": f"Job {job_id} not found",
                    }
                )
                return

            status = getattr(cur, "status", None) or (
                cur.get("status") if isinstance(cur, dict) else "running"
            )
            meta = (
                getattr(cur, "metadata", None)
                or (cur.get("metadata") if isinstance(cur, dict) else None)
                or {}
            )
            result = (
                getattr(cur, "result", None)
                or (cur.get("result") if isinstance(cur, dict) else None)
                or {}
            )
            progress = getattr(cur, "progress", None)
            if progress is None and isinstance(cur, dict):
                progress = cur.get("progress")
            step = meta.get("step") if isinstance(meta, dict) else None
            preview_b64 = meta.get("preview_b64") if isinstance(meta, dict) else None

            if status in ("completed", "succeeded"):
                duration_ms = int((time.monotonic() - started_at) * 1000)
                yield _sse(
                    {
                        "event": "completed",
                        "job_id": job_id,
                        "status": status,
                        "image_b64": result.get("image_b64")
                        if isinstance(result, dict)
                        else None,
                        "image_url": result.get("image_url")
                        if isinstance(result, dict)
                        else None,
                        "duration_ms": duration_ms,
                    }
                )
                return

            if status in ("cancelled", "canceled"):
                yield _sse({"event": "cancelled", "job_id": job_id})
                return

            if status in ("failed", "error"):
                err = getattr(cur, "error", None) or (
                    cur.get("error") if isinstance(cur, dict) else "Generation failed"
                )
                yield _sse({"event": "error", "job_id": job_id, "message": str(err)})
                return

            key = (status, progress, step, bool(preview_b64))
            if key != last_key:
                last_key = key
                yield _sse(
                    {
                        "event": "progress",
                        "job_id": job_id,
                        "status": status,
                        "step": step,
                        "total_steps": total_steps,
                        "progress": progress,
                        "preview_b64": preview_b64,
                    }
                )

            await asyncio.sleep(0.35)

    return StreamingResponse(
        _event_stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ---------------------------------------------------------------------------
# ComfyUI Hub Generative Workflows (28 verified YAMLs + SSE streaming runner)
# ---------------------------------------------------------------------------

# Permanent isolated workflow runner service (no script/shim).
# Owner directive: comfy_hub workflow definitions are read from the DB
# (workflow_definitions, synced from YAML authoring sources by
# common_lib/scripts/sync_workflows_to_db.py) — never globbed from disk
# at runtime. The worker receives a transient JSON definition written
# from the DB row into the run's own outdir.
_ISOLATED_WORKER_MODULE = "common_lib.modules.workflows.services.isolated_runner"


def _normalize_comfy_hub_id(raw: str) -> str:
    """Normalize a comfy_hub workflow id or legacy filename to its DB id.

    Accepts ``comfy_hub_<name>`` and ``comfy_hub_<name>.workflow.yaml``.
    Rejects path separators/traversal and non-comfy_hub ids with HTTP 400.
    """
    import re

    value = (raw or "").strip()
    if (
        not value
        or "/" in value
        or "\\" in value
        or ".." in value
        or value.startswith("comfy_hub_.")
    ):
        raise HTTPException(
            status_code=400,
            detail="Only comfy_hub_<name> workflows are allowed",
        )
    if value.endswith(".workflow.yaml"):
        value = value[: -len(".workflow.yaml")]
    elif value.endswith((".yaml", ".yml", ".json")):
        raise HTTPException(
            status_code=400,
            detail="Only comfy_hub_<name> workflows are allowed",
        )
    if not value.startswith("comfy_hub_") or not re.fullmatch(
        r"comfy_hub_[A-Za-z0-9][A-Za-z0-9_-]*", value
    ):
        raise HTTPException(
            status_code=400,
            detail="Only comfy_hub_<name> workflows are allowed",
        )
    return value


def _fetch_comfy_hub_definitions(session: Any) -> List[Any]:
    """Return ACTIVE comfy_hub_* rows from ``workflow_definitions``, by id."""
    from sqlmodel import col, select

    from common_lib.modules.workflows.standard.models.definition import (
        WorkflowDefinitionRecord,
    )

    stmt = (
        select(WorkflowDefinitionRecord)
        .where(col(WorkflowDefinitionRecord.id).like("comfy_hub_%"))
        .where(WorkflowDefinitionRecord.status == "ACTIVE")
        .order_by(col(WorkflowDefinitionRecord.id))
    )
    return list(session.exec(stmt).all())


def _fetch_comfy_hub_definition(session: Any, workflow_id: str) -> Optional[Any]:
    """Return one ACTIVE comfy_hub row by id, or None (no disk fallback)."""
    from sqlmodel import select

    from common_lib.modules.workflows.standard.models.definition import (
        WorkflowDefinitionRecord,
    )

    stmt = select(WorkflowDefinitionRecord).where(
        WorkflowDefinitionRecord.id == workflow_id,
        WorkflowDefinitionRecord.status == "ACTIVE",
    )
    return session.exec(stmt).first()


def _coerce_definition(row: Any) -> Dict[str, Any]:
    definition = getattr(row, "definition", None)
    if isinstance(definition, str):
        try:
            parsed = json.loads(definition)
        except ValueError:
            parsed = {}
        return parsed if isinstance(parsed, dict) else {}
    return definition if isinstance(definition, dict) else {}


def _comfy_hub_list_item(row: Any) -> Dict[str, Any]:
    """Build the frontend list shape from one DB row (definition-first).

    Additive passthrough (2026-12-30): ``metadata``, ``edges``, ``outputs``
    and per-node ``inputs``/``properties`` are exposed alongside the original
    keys so checkpoint/HITL-capable workflows (metadata.hitl.supported) can
    drive a stage-strip UI. Existing fields/values are unchanged; generic
    workflows simply gain the extra keys (frontend ignores unknown fields).
    """
    data = _coerce_definition(row)
    workflow_id = str(getattr(row, "id", "") or data.get("id") or "")
    raw_nodes = data.get("nodes") or []
    node_list: List[Dict[str, Any]] = []
    for idx, n in enumerate(raw_nodes):
        if isinstance(n, dict):
            node_list.append(
                {
                    "id": str(n.get("id") or n.get("node_id") or f"step_{idx + 1}"),
                    "name": str(
                        n.get("name")
                        or n.get("title")
                        or n.get("id")
                        or f"Step {idx + 1}"
                    ),
                    "type": str(n.get("type") or n.get("node_type") or "node"),
                    "inputs": n.get("inputs") or {},
                    "properties": n.get("properties") or {},
                }
            )
    fallback_name = (
        workflow_id.removeprefix("comfy_hub_").replace("_", " ").title() or workflow_id
    )
    return {
        "id": workflow_id,
        "filename": f"{workflow_id}.workflow.yaml",
        "name": data.get("name") or getattr(row, "name", None) or fallback_name,
        "description": data.get("description")
        or getattr(row, "description", None)
        or "",
        "parameters": data.get("parameters")
        or getattr(row, "input_schema", None)
        or {},
        "node_count": len(raw_nodes),
        "nodes": node_list,
        "metadata": {
            **(data.get("metadata") or {}),
            **(
                {
                    "taxonomy": (getattr(row, "metadata_json", None) or {}).get(
                        "taxonomy"
                    )
                }
                if isinstance(getattr(row, "metadata_json", None), dict)
                and (getattr(row, "metadata_json", {}) or {}).get("taxonomy")
                is not None
                and not (data.get("metadata") or {}).get("taxonomy")
                else {}
            ),
        },
        "edges": data.get("edges") or [],
        "outputs": data.get("outputs") or {},
        # Taxonomy passthrough (2026-12-30): row columns, additive. The
        # frontend filter row derives domain/subject/collections from
        # metadata_json.taxonomy (merged into metadata below when the row
        # carries it and the definition itself has no metadata.taxonomy).
        "category": getattr(row, "category", None) or data.get("category") or None,
        "tags": getattr(row, "tags", None) or data.get("tags") or [],
    }


_GPU_LOCK_PATH = "/tmp/opencode/gpu_test.lock"


class ComfyHubRunRequest(BaseModel):
    workflow: str = Field(
        ..., description="Filename e.g. comfy_hub_zimage_t2i.workflow.yaml"
    )
    overrides: Dict[str, Any] = Field(default_factory=dict)
    force_break_lock: bool = Field(
        default=False,
        description="Terminate the previous lock holder and break /tmp/opencode/gpu_test.lock",
    )
    flags: List[str] = Field(
        default_factory=lambda: [
            "image_processing.checkpoint_bundle.enabled",
            "image_processing.zimage_comfy.enabled",
        ]
    )


@router.get("/generated-assets/{wf_folder}/{ts}/{filename}")
async def serve_generated_asset(wf_folder: str, ts: str, filename: str):
    """Serve any permanently saved generated image directly from disk (no restart needed)."""
    import os
    from fastapi.responses import FileResponse

    safe_wf = os.path.basename(wf_folder)
    safe_ts = os.path.basename(ts)
    safe_file = os.path.basename(filename)
    path = os.path.join(
        "/home/siddharth/Documents/Dev/agentic-platform/resources/generated_assets",
        safe_wf,
        safe_ts,
        safe_file,
    )
    if not os.path.isfile(path):
        raise HTTPException(status_code=404, detail="Generated asset not found")
    return FileResponse(path)


@router.get("/comfy-hub/image-models")
async def list_comfy_hub_image_models() -> Dict[str, Any]:
    """List image-generation models and families directly from DB ``model_definitions``."""
    from sqlmodel import select

    from common_lib.modules.ai_models.models import ModelDefinitionRecord
    from common_lib.modules.data_storage.database.connection import get_session

    with next(get_session()) as session:
        stmt = select(ModelDefinitionRecord).where(
            ModelDefinitionRecord.modality == "image_gen"
        )
        rows = list(session.exec(stmt).all())

    models: List[Dict[str, Any]] = []
    families: set[str] = set()
    for r in rows:
        fam = (r.display_group or "").strip() or None
        if fam:
            families.add(fam)
        arts = r.artifacts if isinstance(r.artifacts, dict) else {}
        models.append(
            {
                "id": r.id,
                "name": r.name or r.id,
                "family": fam,
                "local_path": arts.get("local_path"),
            }
        )
    models.sort(key=lambda m: (m["family"] or "", m["id"]))
    return {"families": sorted(families), "models": models}


@router.get("/comfy-hub/workflows")
async def list_comfy_hub_workflows() -> Dict[str, Any]:
    """List ACTIVE comfy_hub workflows from the DB (workflow_definitions).

    DB is the SSOT at runtime; YAML files under templates/workflows are
    only authoring/seed sources for the sync script.
    """
    from common_lib.modules.data_storage.database.connection import get_session

    with next(get_session()) as session:
        rows = _fetch_comfy_hub_definitions(session)
        workflows = [_comfy_hub_list_item(row) for row in rows]
    return {"count": len(workflows), "workflows": workflows}


_COMFY_HUB_SYNC_LOCK = threading.Lock()


@router.post("/comfy-hub/sync")
async def sync_comfy_hub_workflows() -> Dict[str, Any]:
    """Upsert on-disk comfy_hub YAMLs into ``workflow_definitions`` (DB SSOT).

    Thin delegate to the shared common_lib sync function; templates-dir
    resolution happens there. Non-blocking lock guard: 409 if a sync is
    already running.
    """
    if not _COMFY_HUB_SYNC_LOCK.acquire(blocking=False):
        raise HTTPException(status_code=409, detail="sync already in progress")
    try:
        from common_lib.modules.workflows.standard.registry.comfy_hub_sync import (
            sync_comfy_hub_definitions,
        )

        report = sync_comfy_hub_definitions()
    except HTTPException:
        raise
    except Exception as exc:  # noqa: BLE001
        logger.exception("comfy-hub sync failed")
        raise HTTPException(status_code=500, detail=f"sync failed: {exc}") from exc
    finally:
        _COMFY_HUB_SYNC_LOCK.release()
    return {
        "inserted": report["inserted"],
        "updated": report["updated"],
        "skipped": report["skipped"],
        "failed": report["failed"],
        "ids": report["ids"],
        "errors": report["errors"],
        "synced_at": datetime.now(timezone.utc).isoformat(),
    }


@router.post("/comfy-hub/run/stream")
async def run_comfy_hub_workflow_stream(
    body: ComfyHubRunRequest,
    raw_request: Request,
):
    """Run a comfy_hub workflow (DB-sourced) with live SSE progress & VRAM telemetry."""
    import asyncio
    import base64
    import os
    import subprocess
    import threading
    import time
    from fastapi.responses import StreamingResponse

    from common_lib.modules.data_storage.database.connection import get_session

    workflow_id = _normalize_comfy_hub_id(body.workflow)
    # Frontend/SSE compat: legacy filename form is preserved in events.
    fname = f"{workflow_id}.workflow.yaml"
    with next(get_session()) as session:
        row = _fetch_comfy_hub_definition(session, workflow_id)
        if row is None:
            raise HTTPException(
                status_code=404, detail=f"Workflow {workflow_id} not found"
            )
        definition_dict = _coerce_definition(row)
    if not definition_dict:
        raise HTTPException(
            status_code=404, detail=f"Workflow {workflow_id} has no definition in DB"
        )

    def _sse(payload: Dict[str, Any]) -> str:
        return f"data: {json.dumps(payload)}\n\n"

    def _vram() -> tuple[int, int]:
        try:
            out = (
                subprocess.run(
                    [
                        "nvidia-smi",
                        "--query-gpu=memory.used,memory.free",
                        "--format=csv,noheader,nounits",
                    ],
                    capture_output=True,
                    text=True,
                    timeout=5,
                )
                .stdout.strip()
                .splitlines()[0]
            )
            u, f = [x.strip() for x in out.split(",")]
            return int(u), int(f)
        except Exception:  # noqa: BLE001
            return -1, -1

    def _ram_mb() -> int:
        try:
            for ln in open("/proc/meminfo", encoding="utf-8"):
                if ln.startswith("MemAvailable:"):
                    return int(ln.split()[1]) // 1024
        except Exception:  # noqa: BLE001
            pass
        return -1

    async def _stream():
        os.makedirs(os.path.dirname(_GPU_LOCK_PATH), exist_ok=True)
        lock_acquired = False
        if os.path.exists(_GPU_LOCK_PATH) and not body.force_break_lock:
            lock_info = ""
            try:
                with open(_GPU_LOCK_PATH, encoding="utf-8") as lk:
                    lock_info = lk.read().strip()[:300]
            except OSError:
                pass
            yield _sse(
                {
                    "event": "lock_conflict",
                    "lock_info": lock_info,
                    "message": "GPU lock is currently held by another workflow run.",
                }
            )
            return

        if os.path.exists(_GPU_LOCK_PATH) and body.force_break_lock:
            import re as _re
            import signal as _signal

            try:
                with open(_GPU_LOCK_PATH, encoding="utf-8") as lk:
                    content = lk.read()
                m = _re.search(r"pid=(\d+)", content)
                if m:
                    old_pid = int(m.group(1))
                    if old_pid != os.getpid():
                        try:
                            os.kill(old_pid, _signal.SIGTERM)
                            yield _sse(
                                {
                                    "event": "log",
                                    "workflow": fname,
                                    "line": f"[lock] Sent SIGTERM to previous pid={old_pid}",
                                }
                            )
                        except OSError:
                            pass
            except OSError:
                pass
            try:
                os.remove(_GPU_LOCK_PATH)
                yield _sse(
                    {
                        "event": "log",
                        "workflow": fname,
                        "line": "[lock] Previous GPU lock broken",
                    }
                )
            except OSError:
                pass

        try:
            with open(_GPU_LOCK_PATH, "x", encoding="utf-8") as lk:
                lk.write(f"api-runner workflow={fname} started={time.time()}\n")
            lock_acquired = True
        except FileExistsError:
            yield _sse(
                {
                    "event": "lock_conflict",
                    "message": "GPU lock is currently held by another workflow run.",
                }
            )
            return

        # Checkpoint image->3D workflow: execution is the three_d checkpoint
        # session machinery, NOT the static isolated runner below. The YAML
        # is the card/parameter contract; session stages map 1:1 to YAML
        # node ids (cutout/shape/mesh_cleanup/detail/texture/texture_refine/
        # rig/animate). Modes (execution_mode override, default checkpointed):
        #   checkpointed -> run stage 1, emit terminal `hitl_paused`; the
        #     frontend then drives POST /three-d/pipeline/{id}/approve|redo.
        #   unified -> auto-approve loop server-side, SSE per stage.
        # GPU lock semantics above apply unchanged (lock held for the whole
        # stream; released in the finally below / outer finally).
        async def _checkpoint_stream():
            from common_lib.modules.three_d.checkpoint_pipeline import (
                approve_stage as _ck_approve,
            )
            from common_lib.modules.three_d.checkpoint_pipeline import (
                start_session as _ck_start,
            )

            ov = dict(body.overrides or {})
            image_path = str(ov.get("image_path") or "").strip()
            mode = str(ov.get("execution_mode") or "checkpointed").strip().lower()
            if not image_path:
                yield {
                    "event": "error",
                    "workflow": fname,
                    "message": "image_path override is required for the checkpoint pipeline",
                }
                return
            if mode not in ("checkpointed", "unified"):
                yield {
                    "event": "error",
                    "workflow": fname,
                    "message": f"unknown execution_mode {mode!r} (checkpointed|unified)",
                }
                return
            yield {
                "event": "started",
                "workflow": fname,
                "execution_mode": mode,
                "checkpoint": True,
            }
            params: Dict[str, Any] = {
                "subject_type": str(ov.get("subject_type") or "auto"),
            }
            try:
                sess = await asyncio.to_thread(_ck_start, image_path, params)
            except Exception as exc:  # noqa: BLE001
                yield {
                    "event": "error",
                    "workflow": fname,
                    "stage": "cutout",
                    "message": f"checkpoint start failed: {exc}",
                }
                return

            def _stage_line(s: Dict[str, Any]) -> Dict[str, Any]:
                return {
                    "id": s.get("id"),
                    "label": s.get("label"),
                    "status": s.get("status"),
                    "output_url": s.get("output_url"),
                }

            def _current(sdict: Dict[str, Any]):
                for s in sdict.get("stages") or []:
                    if s.get("id") == sdict.get("current_stage"):
                        return s
                return None

            cur = _current(sess)
            stage_index = next(
                (
                    i
                    for i, s in enumerate(sess.get("stages") or [])
                    if cur and s.get("id") == cur.get("id")
                ),
                0,
            )
            if cur is not None and cur.get("status") == "failed":
                yield {
                    "event": "error",
                    "workflow": fname,
                    "session_id": sess.get("session_id"),
                    "stage": cur.get("id"),
                    "message": str(cur.get("error") or "stage failed")[:800],
                }
                return
            yield {
                "event": "stage_completed",
                "workflow": fname,
                "session_id": sess.get("session_id"),
                "stage": (cur or {}).get("id"),
                "stage_index": stage_index,
                "output_url": sess.get("stage_output_url"),
                "output_path": (cur or {}).get("output_path"),
            }
            if mode == "checkpointed":
                yield {
                    "event": "hitl_paused",
                    "workflow": fname,
                    "session_id": sess.get("session_id"),
                    "stage": (cur or {}).get("id"),
                    "stage_index": stage_index,
                    "output_url": sess.get("stage_output_url"),
                    "stages": [_stage_line(s) for s in sess.get("stages") or []],
                    "metrics": (cur or {}).get("metrics"),
                    "execution_mode": mode,
                }
                return
            # unified: auto-approve loop over the same session machinery.
            for _ in range(20):
                if sess.get("status") == "complete":
                    break
                cur = _current(sess)
                if cur is None:
                    break
                cur_id = str(cur.get("id"))
                next_params: Dict[str, Any] = {}
                if cur_id == "mesh_cleanup":
                    next_params = {"enable_detail": bool(ov.get("enable_detail"))}
                elif cur_id == "rig":
                    next_params = {
                        "animate_enabled": bool(ov.get("enable_animation")),
                        "animate_mode": "procedural_walk",
                    }
                try:
                    sess = await asyncio.to_thread(
                        _ck_approve, sess.get("session_id"), cur_id, next_params or None
                    )
                except Exception as exc:  # noqa: BLE001
                    yield {
                        "event": "error",
                        "workflow": fname,
                        "session_id": sess.get("session_id"),
                        "stage": cur_id,
                        "message": f"approve failed at stage {cur_id}: {exc}",
                    }
                    return
                cur = _current(sess)
                if cur is not None and cur.get("status") == "failed":
                    yield {
                        "event": "error",
                        "workflow": fname,
                        "session_id": sess.get("session_id"),
                        "stage": cur.get("id"),
                        "message": str(cur.get("error") or "stage failed")[:800],
                    }
                    return
                yield {
                    "event": "stage_completed",
                    "workflow": fname,
                    "session_id": sess.get("session_id"),
                    "stage": cur_id,
                    "next_stage": (cur or {}).get("id"),
                    "output_url": sess.get("stage_output_url"),
                    "output_path": (cur or {}).get("output_path"),
                }
                if sess.get("status") == "complete":
                    break
            outputs = {
                str(s.get("id")): s.get("output_url")
                for s in sess.get("stages") or []
                if s.get("output_url")
            }
            final_url = (
                outputs.get("animate")
                or outputs.get("rig")
                or sess.get("stage_output_url")
            )
            yield {
                "event": "completed",
                "workflow": fname,
                "session_id": sess.get("session_id"),
                "execution_mode": mode,
                "outputs": outputs,
                "output_url": final_url,
                "output_path": (cur or {}).get("output_path"),
            }

        if workflow_id == "comfy_hub_image_to_3d_checkpoint":
            try:
                async for _payload in _checkpoint_stream():
                    yield _sse(_payload)
            finally:
                if lock_acquired:
                    try:
                        os.remove(_GPU_LOCK_PATH)
                    except OSError:
                        pass
            return

        result_box: Dict[str, Any] = {"done": False, "error": None, "image_b64": None}
        peak_vram = [0]
        t_start = time.time()

        def _resolve_worker_python(wf_name: str) -> str:
            import fnmatch
            import sys

            repo_root = "/home/siddharth/Documents/Dev/agentic-platform"
            cfg_path = os.path.join(repo_root, "resources", "workflow_venvs.json")
            if os.path.isfile(cfg_path):
                try:
                    with open(cfg_path, encoding="utf-8") as cf:
                        vcfg = json.load(cf)
                    raw_profiles = vcfg.get("profiles") or {}
                    profiles = {
                        k: (v if os.path.isabs(v) else os.path.join(repo_root, v))
                        for k, v in raw_profiles.items()
                        if isinstance(v, str)
                    }
                    model_overrides = vcfg.get("model_overrides") or {}
                    overrides = vcfg.get("workflow_overrides") or {}
                    chosen = None
                    req_overrides = body.overrides or {}
                    for mkey in ("bg_model", "cutout_generator", "model"):
                        mval = req_overrides.get(mkey)
                        if isinstance(mval, str) and mval:
                            for pat, target in model_overrides.items():
                                if fnmatch.fnmatch(mval, pat):
                                    chosen = profiles.get(target, target)
                                    break
                        if chosen:
                            break
                    if not chosen:
                        for pat, target in overrides.items():
                            if fnmatch.fnmatch(wf_name, pat):
                                chosen = profiles.get(target, target)
                                break
                    if not chosen:
                        default_key = vcfg.get("default")
                        chosen = profiles.get(default_key, default_key)
                    if chosen and os.path.isfile(chosen):
                        return chosen
                except Exception:  # noqa: BLE001
                    pass
            fallback = "/home/siddharth/Documents/Dev/agentic-platform/ComfyUI/.venv/bin/python"
            return fallback if os.path.isfile(fallback) else sys.executable

        worker_python = _resolve_worker_python(fname)

        wf_folder = fname.replace(".workflow.yaml", "")
        ts_folder = time.strftime("%Y%m%d_%H%M%S")
        outdir = os.path.join(
            "/home/siddharth/Documents/Dev/agentic-platform/resources/generated_assets",
            wf_folder,
            ts_folder,
        )
        os.makedirs(outdir, exist_ok=True)
        # Transient execution artifact generated from the DB row at request
        # time (not a source file) — the worker loads it by suffix.
        yaml_path = os.path.join(outdir, "workflow_definition.json")
        with open(yaml_path, "w", encoding="utf-8") as fh:
            json.dump(definition_dict, fh)

        from common_lib.modules.workflows.services.isolated_runner import (
            IsolatedRunConfig,
            IsolatedWorkflowDispatcher,
        )

        dispatcher = IsolatedWorkflowDispatcher(
            python_path="/home/siddharth/Documents/Dev/agentic-platform/Backend Monorepo/Python Libs/common_lib/src"
        )
        run_config = IsolatedRunConfig(
            yaml_path=yaml_path,
            outdir=outdir,
            flags=list(body.flags or []),
            overrides=dict(body.overrides or {}),
        )
        proc = dispatcher.spawn(run_config, python_executable=worker_python)

        import queue as _queue

        log_q: "_queue.Queue[str]" = _queue.Queue()

        def _drain_stdout():
            try:
                if proc.stdout is not None:
                    for raw_line in proc.stdout:
                        line = raw_line.rstrip("\r\n")
                        if line:
                            log_q.put(line)
            except Exception:  # noqa: BLE001
                pass

        stdout_thread = threading.Thread(target=_drain_stdout, daemon=True)
        stdout_thread.start()

        yield _sse({"event": "started", "workflow": fname, "python": worker_python})

        try:
            while proc.poll() is None or not log_q.empty():
                if await raw_request.is_disconnected():
                    proc.terminate()
                    try:
                        proc.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                    yield _sse({"event": "cancelled", "workflow": fname})
                    return
                emitted = 0
                while emitted < 25:
                    try:
                        line = log_q.get_nowait()
                        yield _sse({"event": "log", "workflow": fname, "line": line})
                        emitted += 1
                    except _queue.Empty:
                        break
                if proc.poll() is None:
                    u, f = _vram()
                    if u > peak_vram[0]:
                        peak_vram[0] = u
                    yield _sse(
                        {
                            "event": "progress",
                            "workflow": fname,
                            "elapsed_s": round(time.time() - t_start, 1),
                            "vram_used_mib": u,
                            "vram_free_mib": f,
                            "ram_avail_mb": _ram_mb(),
                        }
                    )
                    await asyncio.sleep(0.5)

            wall_s = round(time.time() - t_start, 1)
            meta_path = os.path.join(outdir, "metadata.json")
            out_png = os.path.join(outdir, "output.png")
            meta: Dict[str, Any] = {}
            if os.path.isfile(meta_path):
                try:
                    with open(meta_path, encoding="utf-8") as fh:
                        meta = json.load(fh)
                except Exception:  # noqa: BLE001
                    meta = {}

            if os.path.isfile(out_png):
                with open(out_png, "rb") as fh:
                    img_b64 = base64.b64encode(fh.read()).decode("ascii")
                output_url = f"/api/v1/vision/sota/generated-assets/{wf_folder}/{ts_folder}/output.png"
                yield _sse(
                    {
                        "event": "completed",
                        "workflow": fname,
                        "image_b64": img_b64,
                        "output_path": out_png,
                        "output_url": output_url,
                        "wall_s": meta.get("wall_s", wall_s),
                        "peak_vram_mib": meta.get("peak_vram_mib", peak_vram[0]),
                    }
                )
            else:
                err_msg = str(
                    meta.get("error")
                    or meta.get("status")
                    or f"Process exited with code {proc.returncode}"
                )
                yield _sse(
                    {
                        "event": "error",
                        "workflow": fname,
                        "message": err_msg[:800],
                        "wall_s": wall_s,
                    }
                )
        finally:
            if proc.poll() is None:
                proc.terminate()
            if lock_acquired:
                try:
                    os.remove(_GPU_LOCK_PATH)
                except OSError:
                    pass

    return StreamingResponse(
        _stream(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


__all__ = ["router"]
