"""
Background Removal routes for local ONNX model inference.

Thin transport layer — delegates to common_lib image_processing.background_removal service.
"""

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
import time

# No APIRouter prefix here: ROUTER_DEFINITIONS mounts this router at
# "/image-processing/background-removal" (app/core/routers.py), so a prefix
# here double-mounts to .../background-removal/background-removal/remove
# while the frontend calls /api/v1/image-processing/background-removal/remove.
router = APIRouter(tags=["Background Removal"])


# Request/Response Schemas (mirror common_lib schemas)
class BackgroundRemovalOptions(BaseModel):
    return_mask: bool = Field(
        default=True, description="Return grayscale mask as base64"
    )
    return_rgba: bool = Field(
        default=True, description="Return RGBA with transparent background"
    )
    return_foreground_only: bool = Field(
        default=False, description="Return RGB foreground only"
    )
    feather_px: int = Field(
        default=2, ge=0, le=20, description="Feathering pixels for mask edge"
    )
    output_format: str = Field(default="png", pattern="^(png|webp)$")
    threshold: float = Field(
        default=0.5, ge=0.0, le=1.0, description="Segmentation threshold"
    )
    background_color: Optional[str] = Field(default=None, pattern=r"^#[0-9A-Fa-f]{6}$")
    refine_foreground: bool = Field(
        default=False, description="Apply foreground refinement"
    )


class BackgroundRemovalRequest(BaseModel):
    image: str = Field(
        ..., description="Input image as base64 data URI or file path", min_length=1
    )
    model_id: str = Field(default="birefnet-general-lite", min_length=1)
    options: BackgroundRemovalOptions = Field(default_factory=BackgroundRemovalOptions)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None


class BackgroundRemovalResponse(BaseModel):
    success: bool
    model_id: str
    processing_time_ms: float
    rgba_image: Optional[str] = None
    mask: Optional[str] = None
    foreground_rgb: Optional[str] = None
    input_width: int
    input_height: int
    output_width: int
    output_height: int
    file_size_bytes: int
    output_path: Optional[str] = None
    mask_path: Optional[str] = None
    error: Optional[str] = None


class BatchBackgroundRemovalRequest(BaseModel):
    images: List[str] = Field(..., min_length=1, max_length=50)
    model_id: str = Field(default="birefnet-general-lite", min_length=1)
    options: BackgroundRemovalOptions = Field(default_factory=BackgroundRemovalOptions)
    tenant_id: Optional[str] = None
    user_id: Optional[str] = None


class BatchBackgroundRemovalResponse(BaseModel):
    success: bool
    model_id: str
    total_processing_time_ms: float
    results: List[BackgroundRemovalResponse]
    successful_count: int
    failed_count: int


class ModelInfo(BaseModel):
    model_id: str
    name: str
    display_group: str
    version: str
    tasks: List[str]
    repo_id: str
    file_path: str
    description: str
    tags: List[str]
    size_bytes: int
    min_vram_gb: float
    metadata: Dict[str, Any]
    usernotes: Dict[str, Any]
    is_local: bool
    license: str


class ModelListResponse(BaseModel):
    models: List[ModelInfo]
    total: int
    available_count: int


@router.get("/models", response_model=ModelListResponse)
async def list_models():
    """List all available background removal models with metadata."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )

    service = get_background_removal_service()
    return service.list_models()


@router.get("/models/{model_id}", response_model=ModelInfo)
async def get_model_info(model_id: str):
    """Get detailed information for a specific model."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )

    service = get_background_removal_service()
    info = service.get_model_info(model_id)

    if info is None:
        raise HTTPException(status_code=404, detail=f"Model '{model_id}' not found")

    return info


@router.post("/remove", response_model=BackgroundRemovalResponse)
async def remove_background(request: BackgroundRemovalRequest):
    """Remove background from a single image using local ONNX model."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )
    from common_lib.modules.image_processing.background_removal.exceptions import (
        BackgroundRemovalError,
        ModelNotFoundError,
        ModelNotEnabledError,
        ModelLoadError,
        InferenceError,
        InvalidInputError,
    )

    service = get_background_removal_service()

    try:
        response = service.remove_background(request)
        if not response.success:
            raise HTTPException(
                status_code=500, detail=response.error or "Background removal failed"
            )
        return response

    except ModelNotFoundError as e:
        raise HTTPException(status_code=404, detail=e.message)
    except ModelNotEnabledError as e:
        raise HTTPException(status_code=403, detail=e.message)
    except ModelLoadError as e:
        raise HTTPException(status_code=503, detail=e.message)
    except InvalidInputError as e:
        raise HTTPException(status_code=400, detail=e.message)
    except InferenceError as e:
        raise HTTPException(status_code=500, detail=e.message)
    except BackgroundRemovalError as e:
        raise HTTPException(status_code=500, detail=e.message)


@router.post("/batch", response_model=BatchBackgroundRemovalResponse)
async def remove_background_batch(request: BatchBackgroundRemovalRequest):
    """Remove background from multiple images in a single call."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )
    from common_lib.modules.image_processing.background_removal.exceptions import (
        BackgroundRemovalError,
        BatchProcessingError,
    )

    service = get_background_removal_service()

    try:
        response = service.remove_background_batch(request)
        if not response.success and response.failed_count == len(request.images):
            raise HTTPException(
                status_code=500,
                detail=f"All {response.failed_count} batch items failed",
            )
        return response

    except BatchProcessingError as e:
        raise HTTPException(status_code=500, detail=e.message)
    except BackgroundRemovalError as e:
        raise HTTPException(status_code=500, detail=e.message)


@router.post("/warmup/{model_id}")
async def warmup_model(model_id: str):
    """Pre-load a model into memory (warmup) to reduce first-request latency."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )
    from common_lib.modules.image_processing.background_removal.exceptions import (
        BackgroundRemovalError,
    )

    service = get_background_removal_service()

    try:
        success = service.warmup_model(model_id)
        return {
            "success": success,
            "model_id": model_id,
            "message": "Warmed up successfully" if success else "Warmup failed",
        }
    except BackgroundRemovalError as e:
        raise HTTPException(status_code=500, detail=e.message)


@router.post("/unload/{model_id}")
async def unload_model(model_id: str):
    """Unload a model from memory cache."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )

    service = get_background_removal_service()
    success = service.unload_model(model_id)
    return {
        "success": success,
        "model_id": model_id,
        "message": "Unloaded" if success else "Not in cache",
    }


@router.post("/unload-all")
async def unload_all_models():
    """Unload all models from memory cache."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )

    service = get_background_removal_service()
    service.unload_all()
    return {"success": True, "message": "All models unloaded"}


@router.get("/health")
async def health_check():
    """Health check endpoint for background removal service."""
    from common_lib.modules.image_processing.background_removal.service import (
        get_background_removal_service,
    )
    from common_lib.modules.image_processing.background_removal.config import (
        get_background_removal_settings,
    )

    settings = get_background_removal_settings()
    service = get_background_removal_service()

    # Check how many models are cached
    cached_count = len(service._sessions)

    return {
        "status": "healthy" if settings.enabled else "disabled",
        "master_enabled": settings.enabled,
        "cached_models": cached_count,
        "feature_flags": {
            "birefnet": settings.birefnet_enabled,
            "feynobg": settings.feynobg_enabled,
            "ben2": settings.ben2_enabled,
            "bria": settings.bria_enabled,
        },
        "default_model": settings.default_model,
    }
