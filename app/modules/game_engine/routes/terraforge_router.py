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

Wave 5a adds ``POST /generate/world`` (full ``SemanticWorld``; HTTP-only
``points`` cap 2500 via ``ResolutionCapError``, service stays uncapped)
and ``GET /catalogues`` (static tables assembled from the pure
``two_d`` catalogue functions — no new service method, no new ``@node``).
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
    ResolutionCapError,
    TerraForgeError,
)
from common_lib.modules.game_engine.terraforge.genai_layout import GenAILayoutService
from common_lib.modules.game_engine.terraforge.schemas import (
    BiomeCatalogEntry,
    CataloguesResponse,
    DagRunRequest,
    DagRunResponse,
    DevicesResponse,
    GenAILayoutRequest,
    GenAILayoutResult,
    GenerateWorldFullRequest,
    GenerateWorldRequest,
    GenerateWorldResponse,
    GoodCatalogSpec,
    HealthResponse,
    ProposeLandmarksRequest,
    ProposeLandmarksResult,
    SegmentLayoutRequest,
    SegmentLayoutResult,
    SemanticWorld,
    TemplateCatalogRow,
    TerrainCharacter,
    ValidationReport,
    ValidationRequest,
    WORLD_POINTS_HTTP_MAX,
)
from common_lib.modules.game_engine.terraforge.service import TerraForgeService
from common_lib.modules.game_engine.terraforge.two_d.catalogues import (
    BIOME_COLORS,
    BURG_ICONS,
    GOODS_CATALOG,
    GOOD_KINDS,
    MARKER_ICONS,
    template_catalog,
)
from common_lib.modules.game_engine.terraforge.two_d.biomes import biome_dict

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


@router.post("/generate/world", response_model=SemanticWorld)
def generate_world_full(request: GenerateWorldFullRequest) -> SemanticWorld:
    """Generate the full SemanticWorld (cells -> annotations).

    HTTP-only cap: ``points`` <= 2500 (typed ``ResolutionCapError`` ->
    400, checked before the service call like the preview cap; direct
    ``TerraForgeService.generate_semantic_world`` calls stay uncapped).
    Flag gate / count validation live in the service + pipeline and
    surface via ``_http_error`` (503 disabled, 400 invalid counts).
    """
    try:
        if request.points > WORLD_POINTS_HTTP_MAX:
            raise ResolutionCapError(
                field="points",
                requested=request.points,
                maximum=WORLD_POINTS_HTTP_MAX,
                what="semantic-world points",
            )
        return _service().generate_semantic_world(
            seed=request.seed,
            points=request.points,
            landmass_type=request.landmass_type,
            terrain_character=request.terrain_character,
            world_size_m=request.world_size_m,
            sea_level=request.sea_level_m,
            states_count=request.states_count,
            cultures_count=request.cultures_count,
            religions_count=request.religions_count,
            burg_count_target=request.burg_count_target,
            trade_routes=request.trade_routes,
            story_markers_count=request.story_markers_count,
            journeys_count=request.journeys_count,
            labels_enabled=request.labels_enabled,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/catalogues", response_model=CataloguesResponse)
def get_catalogues() -> CataloguesResponse:
    """Static catalogue tables for the UI editors (templates/goods/biomes/icons).

    Pure-data assembly from the existing Wave-4 catalogue functions —
    no service call, no flag gate (precedent: ``/devices`` registry
    data). Fresh copies per call; the SSOT dicts are never handed out.
    """
    try:
        return CataloguesResponse(
            templates=[TemplateCatalogRow(**row) for row in template_catalog()],
            goods={
                kind: GoodCatalogSpec(**spec) for kind, spec in GOODS_CATALOG.items()
            },
            goods_kinds=list(GOOD_KINDS),
            biomes={
                int(biome_id): BiomeCatalogEntry(**spec)
                for biome_id, spec in biome_dict().items()
            },
            biome_colors={
                int(biome_id): color for biome_id, color in BIOME_COLORS.items()
            },
            marker_icons=dict(MARKER_ICONS),
            burg_icons=dict(BURG_ICONS),
            terrain_characters=[character.value for character in TerrainCharacter],
        )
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
