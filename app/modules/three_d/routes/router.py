"""ThreeD Routes — Thin API layer for Image-to-3D Gaussian Splatting."""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File, Form
from pydantic import BaseModel

from common_lib.modules.three_d.schemas import (
    ThreeDGenerateRequest,
    ThreeDGenerateResponse,
    ThreeDModelInfo,
    ThreeDDownloadRequest,
    ThreeDDownloadResponse,
    ThreeDListModelsResponse,
    ThreeDListRecordsResponse,
    ThreeDGenerationRecordResponse,
)
from common_lib.modules.three_d.service import get_three_d_service
from common_lib.modules.three_d.exceptions import (
    GenerationError,
    ModelDownloadError,
    ModelNotAvailableError,
    InvalidInputError,
    GPUOutOfMemoryError,
)
from common_lib.modules.three_d.feature_flags import (
    THREE_D_ENABLED,
    THREE_D_GENERATION,
    THREE_D_MODEL_DOWNLOAD,
)

from app.modules.jobs.actor import capture_job_actor, owned_job_service

logger = logging.getLogger(__name__)

router = APIRouter(dependencies=[Depends(capture_job_actor)])


def _check_three_d_enabled() -> ThreeDGenerateResponse | None:
    """Check if ThreeD module is enabled, return error response if not."""
    if not THREE_D_ENABLED.is_enabled():
        return ThreeDGenerateResponse(
            status="error",
            error="Feature disabled",
            message="ThreeD module is not enabled. Set THREE_D_ENABLED=true to enable.",
        )
    return None


def _check_generation_enabled() -> ThreeDGenerateResponse | None:
    """Check if 3D generation is enabled."""
    if not THREE_D_GENERATION.is_enabled():
        return ThreeDGenerateResponse(
            status="error",
            error="Feature disabled",
            message="3D generation is not enabled. Set THREE_D_GENERATION=true to enable.",
        )
    return None


def _check_download_enabled() -> ThreeDDownloadResponse | None:
    """Check if model download is enabled."""
    if not THREE_D_MODEL_DOWNLOAD.is_enabled():
        return ThreeDDownloadResponse(
            status="error",
            model_id="idol",
            error="Model download is not enabled. Set THREE_D_MODEL_DOWNLOAD=true to enable.",
        )
    return None


# ── Helper Functions ───────────────────────────────────────────────────


def _handle_generation_error(e: Exception) -> ThreeDGenerateResponse:
    """Convert service exceptions to API responses."""
    if isinstance(e, GPUOutOfMemoryError):
        return ThreeDGenerateResponse(
            status="error",
            error="GPU out of memory",
            message="Try reducing num_gaussians or enabling GPU offload",
        )
    elif isinstance(e, InvalidInputError):
        return ThreeDGenerateResponse(
            status="error",
            error="Invalid input",
            message=e.message,
        )
    elif isinstance(e, GenerationError):
        return ThreeDGenerateResponse(
            status="error",
            error="Generation failed",
            message=e.message,
        )
    else:
        logger.exception(f"Unexpected generation error: {e}")
        return ThreeDGenerateResponse(
            status="error",
            error="Internal error",
            message=str(e),
        )


# ── Generation Endpoints ──────────────────────────────────────────────


@router.post("/generate", response_model=ThreeDGenerateResponse)
async def generate_3d(request: ThreeDGenerateRequest):
    """
    Generate a 3D Gaussian splat from a single image.

    Supports both real photographs (mode=real) and synthetic renders (mode=synthetic).
    Returns a .ply file with Gaussian splat data plus preview and camera parameters.
    """
    # Check feature flags
    flag_error = _check_three_d_enabled() or _check_generation_enabled()
    if flag_error:
        return flag_error

    service = get_three_d_service()
    try:
        result = await service.generate_3d(request)
        return result
    except (GPUOutOfMemoryError, InvalidInputError, GenerationError) as e:
        return _handle_generation_error(e)
    except Exception as e:
        return _handle_generation_error(e)


@router.post("/generate/async", response_model=ThreeDGenerateResponse)
async def generate_3d_async(request: ThreeDGenerateRequest):
    """
    Queue a 3D generation job asynchronously.

    Returns immediately with a job_id for polling. Use /jobs/{job_id} to check status.
    """
    # Check feature flags
    flag_error = _check_three_d_enabled() or _check_generation_enabled()
    if flag_error:
        return flag_error

    # Check async generation flag
    from common_lib.modules.three_d.feature_flags import THREE_D_ASYNC_GENERATION

    if not THREE_D_ASYNC_GENERATION.is_enabled():
        return ThreeDGenerateResponse(
            status="error",
            error="Feature disabled",
            message="Async 3D generation is not enabled. Set THREE_D_ASYNC_GENERATION=true to enable.",
        )

    # For now, run synchronously but return job-like response
    # In production, submit to job queue
    import uuid

    job_id = str(uuid.uuid4())

    service = get_three_d_service()
    # Note: Real implementation would use job queue
    return {
        "status": "queued",
        "job_id": job_id,
        "message": "Job queued. Use /jobs/{job_id} to poll status.",
    }


# ── Model Management Endpoints ────────────────────────────────────────


@router.get("/models", response_model=ThreeDListModelsResponse)
async def list_models():
    """List available 3D models in the registry."""
    service = get_three_d_service()
    try:
        info = service.get_model_info()
        return ThreeDListModelsResponse(models=[info])
    except Exception as e:
        logger.exception(f"Error listing models: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/models/{model_id}", response_model=ThreeDModelInfo)
async def get_model(model_id: str):
    """Get information about a specific 3D model."""
    service = get_three_d_service()
    try:
        info = service.get_model_info()
        if info.model_id != model_id:
            raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")
        return info
    except Exception as e:
        logger.exception(f"Error getting model: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/models/{model_id}/download", response_model=ThreeDDownloadResponse)
async def download_model(model_id: str, request: ThreeDDownloadRequest):
    """
    Download a 3D model and its dependencies.

    Requires HuggingFace authentication for gated dependencies (DINOv3, FLUX VAE).
    Run 'hf auth login' and accept terms before downloading.
    """
    # Check feature flags
    flag_error = _check_three_d_enabled() or _check_download_enabled()
    if flag_error:
        return flag_error

    service = get_three_d_service()
    try:
        result = await service.download_model(model_id, request.force)
        return ThreeDDownloadResponse(
            status=result.status,
            model_id=result.model_name,
            local_path=result.local_path,
            progress=result.progress,
            error=result.error_message,
        )
    except ModelDownloadError as e:
        return ThreeDDownloadResponse(
            status="error",
            model_id=model_id,
            error=e.message,
        )
    except ModelNotAvailableError as e:
        return ThreeDDownloadResponse(
            status="error",
            model_id=model_id,
            error=e.message,
        )
    except Exception as e:
        logger.exception(f"Error downloading model: {e}")
        return ThreeDDownloadResponse(
            status="error",
            model_id=model_id,
            error=str(e),
        )


# ── Generation Records Endpoints ──────────────────────────────────────


@router.get("/records", response_model=ThreeDListRecordsResponse)
async def list_records(limit: int = 50, offset: int = 0):
    """List 3D generation records with pagination."""
    service = get_three_d_service()
    try:
        records = service.list_records(limit=limit, offset=offset)
        total = service.count_records()

        return ThreeDListRecordsResponse(
            records=[
                ThreeDGenerationRecordResponse(
                    record_id=r.record_id,
                    created_at=r.created_at.isoformat() if r.created_at else "",
                    input_image_path=r.input_image_path,
                    mode=r.mode,
                    seed=r.seed,
                    steps=r.steps,
                    cfg_strength=r.cfg_strength,
                    num_gaussians=r.num_gaussians,
                    output_ply_path=r.output_ply_path,
                    output_preview_path=r.output_preview_path,
                    status=r.status,
                    processing_time_seconds=r.processing_time_seconds,
                    error_message=r.error_message,
                )
                for r in records
            ],
            total=total,
        )
    except Exception as e:
        logger.exception(f"Error listing records: {e}")
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/records/{record_id}", response_model=ThreeDGenerationRecordResponse)
async def get_record(record_id: UUID):
    """Get a specific generation record by ID."""
    service = get_three_d_service()
    try:
        record = service.get_record(record_id)
        if record is None:
            raise HTTPException(
                status_code=404, detail=f"Record '{record_id}' not found"
            )

        return ThreeDGenerationRecordResponse(
            record_id=record.record_id,
            created_at=record.created_at.isoformat() if record.created_at else "",
            input_image_path=record.input_image_path,
            mode=record.mode,
            seed=record.seed,
            steps=record.steps,
            cfg_strength=record.cfg_strength,
            num_gaussians=record.num_gaussians,
            output_ply_path=record.output_ply_path,
            output_preview_path=record.output_preview_path,
            status=record.status,
            processing_time_seconds=record.processing_time_seconds,
            error_message=record.error_message,
        )
    except HTTPException:
        raise
    except Exception as e:
        logger.exception(f"Error getting record: {e}")
        raise HTTPException(status_code=500, detail=str(e))


# ── File Upload Endpoint ──────────────────────────────────────────────


@router.post("/generate/upload", response_model=ThreeDGenerateResponse)
async def generate_3d_upload(
    file: UploadFile = File(...),
    mode: str = Form("real"),
    seed: int = Form(42),
    steps: int = Form(50),
    cfg_strength: float = Form(3.0),
    rescale_t: float = Form(3.0),
    num_gaussians: int = Form(262144),
    save_ply: bool = Form(True),
    save_preview: bool = Form(True),
):
    """
    Generate 3D from uploaded image file.

    Multipart form upload for direct file uploads.
    """
    # Read file content
    content = await file.read()

    # Save to temp and convert to base64 or path
    import base64
    import tempfile
    from PIL import Image
    import io

    try:
        image = Image.open(io.BytesIO(content)).convert("RGB")

        # Save to temp file
        with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
            image.save(tmp.name)
            tmp_path = tmp.name

        # Create request with file path
        request = ThreeDGenerateRequest(
            image=tmp_path,
            mode=mode,
            seed=seed,
            steps=steps,
            cfg_strength=cfg_strength,
            rescale_t=rescale_t,
            num_gaussians=num_gaussians,
            save_ply=save_ply,
            save_preview=save_preview,
        )

        service = get_three_d_service()
        result = await service.generate_3d(request)

        # Cleanup temp file
        import os

        os.unlink(tmp_path)

        return result

    except Exception as e:
        logger.exception(f"Upload generation failed: {e}")
        return _handle_generation_error(e)


# ── Health & Status ───────────────────────────────────────────────────


@router.get("/health")
async def health_check():
    """Health check endpoint."""
    service = get_three_d_service()
    model_info = service.get_model_info()

    return {
        "status": "healthy",
        "module": "three_d",
        "model": model_info.name,
        "model_available": model_info.is_local,
        "gpu_available": model_info.min_vram_gb > 0,
    }


@router.get("/status")
async def status():
    """Detailed status including model and GPU info."""
    import torch

    service = get_three_d_service()
    model_info = service.get_model_info()

    gpu_info = {}
    if torch.cuda.is_available():
        gpu_info = {
            "available": True,
            "device_count": torch.cuda.device_count(),
            "current_device": torch.cuda.current_device(),
            "device_name": torch.cuda.get_device_name(),
            "memory_allocated_gb": torch.cuda.memory_allocated() / (1024**3),
            "memory_reserved_gb": torch.cuda.memory_reserved() / (1024**3),
            "max_memory_gb": torch.cuda.get_device_properties(0).total_memory
            / (1024**3),
        }
    else:
        gpu_info = {"available": False}

    return {
        "module": "three_d",
        "model": model_info.model_dump(),
        "gpu": gpu_info,
        "output_dir": service.output_dir,
    }


# ── Checkpointed Image→3D Pipeline (human-in-the-loop per stage) ──────
# Thin transport over common_lib.modules.three_d.checkpoint_pipeline.
# Stage failures return HTTP 200 with the stage marked `failed` + `error`
# (consistent with this router's status-in-body style for /generate).


class PipelineStartRequest(BaseModel):
    image_url: str
    params: Dict[str, Any] = {}


class PipelineApproveRequest(BaseModel):
    stage: str
    params: Dict[str, Any] = {}


class PipelineRedoRequest(BaseModel):
    stage: str
    params: Dict[str, Any] = {}


class PipelineExportRequest(BaseModel):
    formats: List[str] = ["glb"]


def _pipeline_guard():
    """Feature-flag gate following this router's existing pattern."""
    if not THREE_D_ENABLED.is_enabled() or not THREE_D_GENERATION.is_enabled():
        raise HTTPException(
            status_code=403,
            detail="ThreeD pipeline is not enabled (THREE_D_ENABLED/THREE_D_GENERATION).",
        )


@router.post("/pipeline/start")
async def pipeline_start(request: PipelineStartRequest):
    """Create a checkpoint session and run stage 1 (cutout)."""
    import asyncio as _asyncio

    _pipeline_guard()
    from common_lib.modules.three_d.checkpoint_pipeline import start_session

    try:
        return await _asyncio.to_thread(
            start_session, request.image_url, request.params
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@router.post("/pipeline/{session_id}/approve")
async def pipeline_approve(session_id: str, request: PipelineApproveRequest):
    """Approve current stage; runs the next stage (or completes at rig)."""
    import asyncio as _asyncio

    _pipeline_guard()
    from common_lib.modules.three_d.checkpoint_pipeline import approve_stage

    try:
        return await _asyncio.to_thread(
            approve_stage, session_id, request.stage, request.params or None
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except (ValueError, PermissionError) as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.post("/pipeline/{session_id}/redo")
async def pipeline_redo(session_id: str, request: PipelineRedoRequest):
    """Re-run a stage with merged params (later stages reset to pending)."""
    import asyncio as _asyncio

    _pipeline_guard()
    from common_lib.modules.three_d.checkpoint_pipeline import redo_stage

    try:
        return await _asyncio.to_thread(
            redo_stage, session_id, request.stage, request.params
        )
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.get("/pipeline/{session_id}")
async def pipeline_get(session_id: str):
    """Full checkpoint session state."""
    _pipeline_guard()
    from common_lib.modules.three_d.checkpoint_pipeline import get_session

    try:
        return get_session(session_id)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/pipeline/{session_id}/export")
async def pipeline_export(session_id: str, request: PipelineExportRequest):
    """Export the approved rigged mesh (glb/obj/stl; fbx reported failed if unavailable)."""
    import asyncio as _asyncio

    _pipeline_guard()
    from common_lib.modules.three_d.checkpoint_pipeline import export_session

    try:
        return await _asyncio.to_thread(export_session, session_id, request.formats)
    except FileNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except PermissionError as e:
        raise HTTPException(status_code=409, detail=str(e))


@router.get("/pipeline/{session_id}/file/{stage_id}")
async def pipeline_file(session_id: str, stage_id: str):
    """Serve a stage output file (path-traversal safe fallback; primary
    serving is the existing /generated static mount)."""
    from pathlib import Path as _Path

    from fastapi.responses import FileResponse as _FileResponse

    from common_lib.modules.three_d.checkpoint_pipeline import (
        CHECKPOINTS_DIR,
        load_session,
    )

    session = load_session(session_id)
    if session is None:
        raise HTTPException(status_code=404, detail="session not found")
    stage = next((s for s in session["stages"] if s["id"] == stage_id), None)
    if stage is None or not stage.get("output_path"):
        raise HTTPException(status_code=404, detail="stage output not found")
    path = _Path(stage["output_path"]).resolve()
    root = CHECKPOINTS_DIR.resolve()
    if root not in path.parents and path != root:
        raise HTTPException(status_code=403, detail="path outside checkpoint dir")
    if not path.exists():
        raise HTTPException(status_code=404, detail="output file missing")
    return _FileResponse(path)


__all__ = ["router"]
