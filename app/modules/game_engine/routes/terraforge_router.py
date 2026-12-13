"""TerraForge Routes — thin HTTP transport over ``TerraForgeService``.

Rule 07 boundary: handlers only parse the request, call ONE service
method, and shape/translate the outcome. All request/response shapes
are imported from ``common_lib.modules.game_engine.terraforge.schemas`` (the
contract SSOT, rule 15 — the ``three_d`` route pattern); nothing is
re-declared here. Typed ``TerraForgeError`` subclasses are translated
at this boundary (rule 10): invalid/caps/cycle/missing-input -> 400,
feature-disabled/device-unavailable -> 503, project-schema -> 422,
anything else -> 500. Prefab-queue typed errors (local
``PrefabJobError`` hierarchy in common_lib) map: approval-required ->
403, invalid-argument -> 400, unknown-job -> 404, already-executed ->
409, backend-unavailable -> 503, feature-disabled -> 503. Mounted at
prefix ``/game-engine/terraforge`` by
``ROUTER_DEFINITIONS`` (effective path ``/api/v1/game-engine/terraforge``).

Wave 5a adds ``POST /generate/world`` (full ``SemanticWorld``; HTTP-only
``points`` cap 2500 via ``ResolutionCapError``, service stays uncapped)
and ``GET /catalogues`` (static tables assembled from the pure
``two_d`` catalogue functions — no new service method, no new ``@node``).
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from fastapi.responses import PlainTextResponse, Response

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
from common_lib.modules.game_engine.terraforge.assets.job_schemas import (
    CompoundRecipe,
    PrefabJobSpec,
    QueueCompoundRequest,
    QueuePrefabRequest,
)
from common_lib.modules.game_engine.terraforge.assets.prefab_jobs import (
    PrefabApprovalRequiredError,
    PrefabBackendUnavailableError,
    PrefabInvalidArgumentError,
    PrefabJobAlreadyExecutedError,
    PrefabJobError,
    PrefabJobNotFoundError,
    PrefabJobService,
    get_prefab_job_service,
)
from common_lib.modules.game_engine.terraforge.genai_layout import GenAILayoutService
from common_lib.modules.game_engine.terraforge.schemas import (
    BiomeCatalogEntry,
    CataloguesResponse,
    DagRunRequest,
    DagRunResponse,
    DevicesResponse,
    EXPORT_HTTP_POINTS_MAX,
    GenAILayoutRequest,
    GenAILayoutResult,
    GenerateWorldFullRequest,
    GenerateWorldRequest,
    GenerateWorldResponse,
    GoodCatalogSpec,
    HealthResponse,
    LandmassType,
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


def _prefab_service() -> PrefabJobService:
    # Process-wide singleton in common_lib (persisted store reloads on
    # first construction); tests monkeypatch this factory — the
    # established _genai_service pattern — to inject a fake three_d
    # seam + tmp manifest dir.
    return get_prefab_job_service()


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


def _prefab_http_error(exc: Exception) -> HTTPException:
    """Translate typed prefab errors (rule 10), detail carries error_type.

    Mapping (documented in the module docstring): FeatureDisabledError
    -> 503 (via ``_http_error``), PrefabApprovalRequiredError -> 403,
    PrefabInvalidArgumentError -> 400, PrefabJobNotFoundError -> 404,
    PrefabJobAlreadyExecutedError -> 409, PrefabBackendUnavailableError
    -> 503, any other PrefabJobError -> 500. Non-prefab TerraForgeError
    falls through to ``_http_error`` unchanged.
    """
    if isinstance(exc, TerraForgeError):
        return _http_error(exc)
    if isinstance(exc, PrefabJobError):
        detail = {
            "error": exc.message,
            "details": exc.details,
            "error_type": type(exc).__name__,
        }
        if isinstance(exc, PrefabApprovalRequiredError):
            return HTTPException(status_code=403, detail=detail)
        if isinstance(exc, PrefabInvalidArgumentError):
            return HTTPException(status_code=400, detail=detail)
        if isinstance(exc, PrefabJobNotFoundError):
            return HTTPException(status_code=404, detail=detail)
        if isinstance(exc, PrefabJobAlreadyExecutedError):
            return HTTPException(status_code=409, detail=detail)
        if isinstance(exc, PrefabBackendUnavailableError):
            return HTTPException(status_code=503, detail=detail)
        return HTTPException(status_code=500, detail=detail)
    return HTTPException(status_code=500, detail={"error": str(exc)})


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
    """Run a terrain DAG (<=1024px); downsampled preview.

    DAG-1: ``output_node`` previews that node's primary output instead
    of the final node's (``preview_kind``/``node_stats`` echo the
    resolution; non-raster outputs are stats-only). Unknown node -> 400
    typed (``field=output_node``).
    """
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


# ----------------------------------------------------------------------
# ADR-0014 Stage 2 prefab queue (thin; queue/execute/status over the
# PrefabJobService singleton — request/response SSOT is
# common_lib .../assets/job_schemas, rule 15)
# ----------------------------------------------------------------------


@router.post("/genai/prefabs", response_model=PrefabJobSpec, status_code=202)
def queue_prefab(request: QueuePrefabRequest) -> PrefabJobSpec:
    """Queue one prefab job (202; queue only — execution is separate).

    Jobs-service registration happens inside the service at queue time
    (best-effort). Unapproved spend -> 403 (typed approval error, no
    job created); invalid prompt -> 400; GENAI_PREFABS/TERRAFORGE flag
    off -> 503.
    """
    try:
        return _prefab_service().queue_prefab(
            request.prompt,
            landmark_id=request.landmark_id,
            approved=request.approved,
            image_path=request.image_path,
            tenant_id=request.tenant_id,
        )
    except (TerraForgeError, PrefabJobError) as exc:
        raise _prefab_http_error(exc) from exc


@router.post("/genai/prefabs/compound", response_model=PrefabJobSpec, status_code=202)
def queue_prefab_compound(request: QueueCompoundRequest) -> PrefabJobSpec:
    """Queue a compound kit: child jobs + assembly parent (202 parent).

    Children are queued locally without individual jobs-service
    submissions; only the parent is submitted there, and executing the
    parent runs the children sequentially then writes the manifest.
    """
    try:
        recipe = CompoundRecipe(
            parent_prompt=request.parent_prompt, children=request.children
        )
        return _prefab_service().queue_compound(
            recipe,
            landmark_id=request.landmark_id,
            approved=request.approved,
            tenant_id=request.tenant_id,
        )
    except (TerraForgeError, PrefabJobError) as exc:
        raise _prefab_http_error(exc) from exc


@router.get("/genai/prefabs/{job_id}", response_model=PrefabJobSpec)
def get_prefab(job_id: str) -> PrefabJobSpec:
    """Return one prefab job by id, or a typed 404 for unknown ids."""
    try:
        return _prefab_service().get_job(job_id)
    except (TerraForgeError, PrefabJobError) as exc:
        raise _prefab_http_error(exc) from exc


@router.post("/genai/prefabs/{job_id}/execute", response_model=PrefabJobSpec)
def execute_prefab(job_id: str) -> PrefabJobSpec:
    """Execute one queued job synchronously (dev/manual path); final job.

    Backend failures are recorded on the job (status=failed + error)
    by the service and returned as the final job dict, not raised.
    Unknown id -> 404; already-executed -> 409; flag off -> 503.
    """
    try:
        return _prefab_service().execute_job(job_id)
    except (TerraForgeError, PrefabJobError) as exc:
        raise _prefab_http_error(exc) from exc


# ----------------------------------------------------------------------
# Wave 6 exports (thin; fresh world per request, points <= 800 typed)
# ----------------------------------------------------------------------
#
# Stateless: every handler generates a fresh world from the query
# params via ONE service export method (the generation cost is paid
# per request — the reason for the tighter 800-point HTTP export cap
# vs the 2500 ``@node``/world-generation caps; typed
# ``ResolutionCapError`` -> 400, checked before the service call like
# the preview cap). Flag-off -> 503 via ``_http_error``. Heightmap
# ``res`` is capped at 1024 in ``io_export`` (typed -> 400).


def _check_export_points(points: int) -> None:
    if points > EXPORT_HTTP_POINTS_MAX:
        raise ResolutionCapError(
            field="points",
            requested=points,
            maximum=EXPORT_HTTP_POINTS_MAX,
            what="semantic-world export points",
        )


def _attachment(filename: str) -> dict[str, str]:
    return {"Content-Disposition": f'attachment; filename="{filename}"'}


@router.get("/export/world.json")
def export_world_json(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
) -> dict[str, Any]:
    """Full SemanticWorld JSON export (points <= 800)."""
    try:
        _check_export_points(points)
        return _service().export_world_json(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/world.geojson")
def export_world_geojson(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
) -> dict[str, Any]:
    """GeoJSON FeatureCollection export (points <= 800)."""
    try:
        _check_export_points(points)
        return _service().export_geojson(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/burgs.csv")
def export_burgs_csv(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
) -> PlainTextResponse:
    """``burgs.csv`` export (points <= 800)."""
    try:
        _check_export_points(points)
        csvs = _service().export_csvs(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
        )
        return PlainTextResponse(
            csvs["burgs.csv"],
            media_type="text/csv",
            headers=_attachment(f"terraforge-seed{seed}-burgs.csv"),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/cells.csv")
def export_cells_csv(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
) -> PlainTextResponse:
    """``cells.csv`` export (points <= 800)."""
    try:
        _check_export_points(points)
        csvs = _service().export_csvs(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
        )
        return PlainTextResponse(
            csvs["cells.csv"],
            media_type="text/csv",
            headers=_attachment(f"terraforge-seed{seed}-cells.csv"),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/map.fmg.json")
def export_map_fmg(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
) -> dict[str, Any]:
    """FMG ``.map`` LITE dict export (points <= 800; see io_export)."""
    try:
        _check_export_points(points)
        return _service().export_map_fmg(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/map.svg")
def export_map_svg(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
) -> Response:
    """Lite SVG map export (points <= 800)."""
    try:
        _check_export_points(points)
        svg = _service().export_svg(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
        )
        return Response(
            content=svg,
            media_type="image/svg+xml",
            headers=_attachment(f"terraforge-seed{seed}-map.svg"),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/heightmap.png")
def export_heightmap_png(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
    res: int = 512,
) -> Response:
    """16-bit heightmap PNG export (points <= 800, res <= 1024)."""
    try:
        _check_export_points(points)
        data = _service().export_heightmap_png(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
            res=res,
        )
        return Response(
            content=data,
            media_type="image/png",
            headers=_attachment(f"terraforge-seed{seed}-heightmap.png"),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/heightmap.r16")
def export_heightmap_r16(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
    res: int = 512,
) -> Response:
    """Raw uint16-LE heightmap export (points <= 800, res <= 1024)."""
    try:
        _check_export_points(points)
        data = _service().export_heightmap_r16(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
            res=res,
        )
        return Response(
            content=data,
            media_type="application/octet-stream",
            headers=_attachment(f"terraforge-seed{seed}-heightmap.r16"),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/export/heightmap.exr")
def export_heightmap_exr(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
    res: int = 512,
) -> Response:
    """EXR-lite heightmap export (UNVERIFIED lite; points <= 800, res <= 1024)."""
    try:
        _check_export_points(points)
        data = _service().export_heightmap_exr_lite(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
            res=res,
        )
        return Response(
            content=data,
            media_type="application/octet-stream",
            headers=_attachment(f"terraforge-seed{seed}-heightmap.exr"),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


__all__ = ["router"]
