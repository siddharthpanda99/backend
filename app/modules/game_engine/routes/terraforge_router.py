"""TerraForge Routes — thin HTTP transport over ``TerraForgeService``.

Rule 07 boundary: handlers only parse the request, call ONE service
method, and shape/translate the outcome. All request/response shapes
are imported from ``common_lib.modules.game_engine.terraforge.schemas`` (the
contract SSOT, rule 15 — the ``three_d`` route pattern); nothing is
re-declared here. Typed ``TerraForgeError`` subclasses are translated
at this boundary (rule 10): invalid/caps/cycle/missing-input -> 400,
feature-disabled/device-unavailable -> 503, project-schema -> 422,
anything else -> 500. Mounted at prefix ``/game-engine/terraforge`` by
``ROUTER_DEFINITIONS`` (effective path ``/api/v1/game-engine/terraforge``).
"""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException

from common_lib.modules.game_engine.exceptions import (
    DAGError,
    DeviceUnavailableError,
    FeatureDisabledError,
    GenAIBackendUnavailableError,
    InvalidArgumentError,
    ProjectValidationError,
    TerraForgeError,
)
from common_lib.modules.game_engine.terraforge.genai_layout import GenAILayoutService
from common_lib.modules.game_engine.terraforge.schemas import (
    DagRunRequest,
    DagRunResponse,
    DevicesResponse,
    GenAILayoutRequest,
    GenAILayoutResult,
    GenerateWorldRequest,
    GenerateWorldResponse,
    HealthResponse,
    ProposeLandmarksRequest,
    ProposeLandmarksResult,
    SegmentLayoutRequest,
    SegmentLayoutResult,
    ValidationReport,
    ValidationRequest,
)
from common_lib.modules.game_engine.terraforge.service import TerraForgeService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["GameEngine", "TerraForge"])


def _service() -> TerraForgeService:
    return TerraForgeService()


def _genai_service() -> GenAILayoutService:
    return GenAILayoutService()


def _http_error(exc: TerraForgeError) -> HTTPException:
    detail = {"error": exc.message, "details": exc.details}
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(exc, DeviceUnavailableError):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(exc, GenAIBackendUnavailableError):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(exc, ProjectValidationError):
        return HTTPException(status_code=422, detail=detail)
    if isinstance(exc, (InvalidArgumentError, DAGError)):
        return HTTPException(status_code=400, detail=detail)
    return HTTPException(status_code=500, detail=detail)


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    """Module health: version, feature flags, resolved default device."""
    try:
        return HealthResponse(**_service().health())
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/devices", response_model=DevicesResponse)
def list_devices() -> DevicesResponse:
    """List the registered DAG device types (incl. hydraulic_erosion)."""
    try:
        return DevicesResponse(**_service().list_devices())
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/generate", response_model=GenerateWorldResponse)
def generate_world(request: GenerateWorldRequest) -> GenerateWorldResponse:
    """Generate a synthetic world; <=256px flat preview + stats."""
    try:
        return GenerateWorldResponse(**_service().generate_world_preview(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/dag/run", response_model=DagRunResponse)
def run_dag(request: DagRunRequest) -> DagRunResponse:
    """Run a terrain DAG (<=1024px); downsampled final-node preview."""
    try:
        return DagRunResponse(**_service().run_dag_preview(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/validation/run", response_model=ValidationReport)
def run_validation(request: ValidationRequest) -> ValidationReport:
    """Analytical validation report (checks + landmark placements)."""
    try:
        return ValidationReport(**_service().validate_project(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/genai/layout", response_model=GenAILayoutResult)
def generate_layout(request: GenAILayoutRequest) -> GenAILayoutResult:
    """Generate a flat-palette layout, segment it, propose landmarks."""
    try:
        return GenAILayoutResult(
            **_genai_service().generate_layout(request).model_dump(mode="json")
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/genai/segment", response_model=SegmentLayoutResult)
def segment_layout(request: SegmentLayoutRequest) -> SegmentLayoutResult:
    """Palette-segment a layout image (path under the resources root)."""
    try:
        if request.method != "palette":
            raise InvalidArgumentError(
                f"segmentation method {request.method!r} is not available in "
                "Stage 0 (palette only; sam3 is ADR-0014 Stage 1)",
                field="method",
            )
        if not request.image_path:
            raise InvalidArgumentError(
                "image_path is required for palette segmentation", field="image_path"
            )
        result = _genai_service().segment_layout(
            request.image_path,
            strict=request.strict,
            tenant_id=request.tenant_id,
            min_area_fraction=request.min_area_fraction,
            distance_threshold=request.distance_threshold,
            palette_id=request.palette_id,
        )
        return SegmentLayoutResult(**result.model_dump(mode="json"))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/genai/propose-landmarks", response_model=ProposeLandmarksResult)
def propose_landmarks(request: ProposeLandmarksRequest) -> ProposeLandmarksResult:
    """Heuristic landmark proposals from a zones payload (no AI call)."""
    try:
        landmarks = _genai_service().propose_landmarks(
            request.zones,
            max_per_kind=request.max_per_kind,
            max_total=request.max_total,
            tenant_id=request.tenant_id,
        )
        return ProposeLandmarksResult(
            status="ok",
            landmarks=landmarks,
            count=len(landmarks),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


__all__ = ["router"]
