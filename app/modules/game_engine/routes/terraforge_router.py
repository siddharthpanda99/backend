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
``points`` cap 10000 via ``ResolutionCapError``, service stays uncapped)
and ``GET /catalogues`` (static tables assembled from the pure
``two_d`` catalogue functions — no new service method, no new ``@node``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import time
from pathlib import Path
from typing import Any, Literal
from urllib.parse import unquote

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, PlainTextResponse, Response
from pydantic import BaseModel, ConfigDict, Field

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
from common_lib.modules.game_engine.feature_flags import TERRAFORGE_TILED_BAKE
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
    BuildExtent,
    CataloguesResponse,
    DagRunRequest,
    DagRunResponse,
    DevicesResponse,
    EXPORT_HTTP_POINTS_MAX,
    GenAILayoutRequest,
    GenAILayoutResult,
    GENERATE_WORLD_HTTP_POINTS_MAX,
    GenerateWorldFullRequest,
    GenerateWorldRequest,
    GenerateWorldResponse,
    GoodCatalogSpec,
    HealthResponse,
    LandscapeIslandRequest,
    LandscapeIslandResponse,
    LandmassType,
    LayerCreateRequest,
    LayerCrudResponse,
    LayerDeleteRequest,
    LayerEntryCellsAssignRequest,
    LayerEntryCreateRequest,
    LayerEntryDeleteRequest,
    LayerMappingUpdateRequest,
    LayerMappingUpdateResponse,
    LayerOverlapAnalyzeRequest,
    LayerTacticalGridRequest,
    LayerTacticalPathRequest,
    LayerInfluenceRequest,
    LayerTacticalSpawnsRequest,
    LayerEncounterTableRequest,
    LayerTacticsValidateRequest,
    NetworkLayersRequest,
    NetworkDistributionRequest,
    NetworkInteractionsRequest,
    NetworkResolveRequest,
    NetworkRoutePlanRequest,
    NetworkValidateRequest,
    LayerReorderRequest,
    LayerUpdateRequest,
    ArtefactCloudRequest,
    ArtefactTriggerRequest,
    EncounterRequest,
    RpgSystemRequest,
    RpgFeatureResolveRequest,
    RpgRuntimeRequest,
    RpgStateLoadRequest,
    RpgStateSaveRequest,
    OverlapRuleDeleteRequest,
    OverlapRuleUpsertRequest,
    ProjectFile,
    ProjectSaveResponse,
    ProjectsListResponse,
    ProposeLandmarksRequest,
    ProposeLandmarksResult,
    ResolveCellRuntimeRequest,
    SegmentLayoutRequest,
    SegmentLayoutResult,
    SsotBiomeOverrideRequest,
    SsotBiomeOverrideResponse,
    SsotBuildingsRequest,
    SsotCaveRequest,
    SsotCrossingsRequest,
    SsotDungeonRequest,
    SsotFloodRequest,
    SsotFloodResponse,
    SsotFloorplanRequest,
    SSOT_HTTP_POINTS_MAX,
    SsotInteriorRequest,
    SsotMineRequest,
    SsotPackageRequest,
    SsotPackageResponse,
    SsotPartitionRequest,
    SsotPreflightRequest,
    SsotQualityRequest,
    SsotSeasonalRequest,
    SsotSeasonalResponse,
    SsotTraversalResponse,
    SsotVegetationResponse,
    SsotWorldRequest,
    SemanticWorld,
    TemplateCatalogRow,
    TerrainCharacter,
    TerrainDAG,
    ValidationReport,
    ValidationRequest,
    VoxelDeformRequest,
    VoxelTerrainRequest,
    WorldSpawnPlanRequest,
)
from common_lib.modules.game_engine.terraforge.projects_store import (
    ProjectNotFoundError,
)
from common_lib.modules.game_engine.terraforge.projects_versioning import (
    branch as _core_branch,
    diff_projects as _core_diff_projects,
    list_versions as _core_list_versions,
    snapshot as _core_snapshot,
    three_way_check as _core_three_way_check,
)
from common_lib.modules.game_engine.terraforge.projects_versioning_store import (
    ProjectVersioningStore,
    encode_missing,
    get_project_versioning_store,
)
from common_lib.modules.game_engine.terraforge.runtime.service_api import (
    BuildGraphRequest,
    ExecutePartialRequest,
    ExecutePlanRequest,
    GenerationGraphMechanicsService,
    PartialRegenerationPlanRequest,
    RequestPartialRegenerationRequest,
    SetStageLockRequest,
)
from common_lib.modules.game_engine.terraforge.hydrology_fill_service import (
    FillDepressionsRequest,
    HydrologyFillMechanicsService,
    LakeVolumeAtLevelRequest,
)
from common_lib.modules.game_engine.terraforge.networks.journeys_service import (
    BuildJourneyRequest,
    JourneysMechanicsService,
    SummarizeJourneyRequest,
)
from common_lib.modules.game_engine.terraforge.networks.service_api import (
    JunctionGeometryRequest,
    NetworksMechanicsService,
)
from common_lib.modules.game_engine.terraforge.navmesh_service import (
    BuildNavmeshRequest,
    FindPathRequest,
    NavmeshMechanicsService,
)
from common_lib.modules.game_engine.terraforge.networks.navmesh_journeys_service import (
    NavmeshJourneyFromPathRequest,
    NavmeshJourneysMechanicsService,
    NavmeshRouteJourneyRequest,
)
from common_lib.modules.game_engine.terraforge.service import (
    TerraForgeService,
    WorldEditNotFoundError,
)
from common_lib.modules.game_engine.terraforge.spatial_service import (
    BuildAndSearchRequest,
    BuildIndexRequest,
    SpatialMechanicsService,
)
from common_lib.modules.game_engine.terraforge.tectonics_service import (
    AdvanceTectonicsRequest,
    AssignPlatesGridRequest,
    ClassifyBoundaryRequest,
    ElevationAfterRequest,
    TectonicsMechanicsService,
)
from common_lib.modules.game_engine.terraforge.two_d.snowpack_service import (
    SnowAccumulateRequest,
    SnowMeltStepRequest,
    SnowSimulateSeasonRequest,
    SnowpackMechanicsService,
)
from common_lib.modules.game_engine.terraforge.voxel.mesh_service import (
    VoxelExtractMeshRequest,
    VoxelMeshObjRequest,
    VoxelMeshService,
    VoxelMeshStlRequest,
    VoxelOctreeMeshRequest,
    VoxelOctreeStatsRequest,
)
from common_lib.modules.game_engine.terraforge.voxel.sculpt_service import (
    VoxelSculptFlattenRequest,
    VoxelSculptLowerRequest,
    VoxelSculptRaiseRequest,
    VoxelSculptService,
    VoxelSculptSmoothRequest,
)
from common_lib.modules.game_engine.terraforge.voxel.deform_service import (
    VoxelDeformService,
)
from common_lib.modules.game_engine.terraforge.landscape_service import (
    TerraForgeLandscapeService,
)
from common_lib.modules.game_engine.terraforge.three_d.tiling import extent_pixels
from common_lib.modules.game_engine.terraforge.runtime.tile_stream import (
    TileManifestIndex,
)
from common_lib.modules.game_engine.terraforge.runtime.tile_stream_service import (
    TileCoverageRequest,
    TileListRequest,
    TileSampleHeightRequest,
    TileStreamMechanicsService,
)
from common_lib.modules.game_engine.terraforge.tiled_bake import TiledBakeService
from common_lib.modules.game_engine.terraforge.two_d.civilization_service import (
    CampaignTickRequest,
    CivDeleteRequest,
    CivSnapshotRequest,
    CivilizationMechanicsService,
    ComposeEmblemSvgRequest,
    DiplomacyRelationRequest,
    DiplomacyResolveRequest,
    LoadCampaignRequest,
    LoadDiplomacyRequest,
    RandomizeEmblemRequest,
    SaveCampaignRequest,
    SaveDiplomacyRequest,
    ValidateEmblemRequest,
)
from common_lib.modules.game_engine.terraforge.two_d.catalogues import (
    BIOME_COLORS,
    BURG_ICONS,
    GOODS_CATALOG,
    GOOD_KINDS,
    MARKER_ICONS,
    template_catalog,
)
from common_lib.modules.game_engine.terraforge.two_d.biomes import (
    biome_dict,
    biome_materials_catalogue,
)
from common_lib.modules.game_engine.terraforge.two_d.globe_texture import (
    GLOBE_TEXTURE_WIDTH_MAX,
)
from common_lib.paths import GENERATED_CONTENT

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
    if isinstance(exc, ProjectNotFoundError):
        return HTTPException(status_code=404, detail=detail)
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

    HTTP-only cap: ``points`` <= 10000 (typed ``ResolutionCapError`` ->
    400, checked before the service call like the preview cap; direct
    ``TerraForgeService.generate_semantic_world`` calls stay uncapped).
    Flag gate / count validation live in the service + pipeline and
    surface via ``_http_error`` (503 disabled, 400 invalid counts).
    """
    try:
        if request.points > GENERATE_WORLD_HTTP_POINTS_MAX:
            raise ResolutionCapError(
                field="points",
                requested=request.points,
                maximum=GENERATE_WORLD_HTTP_POINTS_MAX,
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
            biome_materials=biome_materials_catalogue(),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


class _DagRunRequest(DagRunRequest):
    """``DagRunRequest`` + TF-44o additive ``handler_mode`` (rule 13/G4).

    Router-local additive subclass (schemas.py stays the contract SSOT;
    the field defaults to ``"legacy"`` so every pre-TF-44o payload —
    which has no ``handler_mode`` key — parses and behaves exactly as
    before). ``"executor"`` opts this one request into the TF-44
    generation-executor dispatch (see :func:`_run_dag_executor_mode`);
    it is a per-request mode, not a server-side flag flip.
    """

    handler_mode: Literal["legacy", "executor"] = "legacy"


def _run_dag_executor_mode(request: _DagRunRequest) -> DagRunResponse:
    """TF-44o: ``POST /dag/run`` via the TF-44 generation executor.

    Router-only adaptation layer (no ``three_d/dag.py`` edit): the
    seam investigation found ``TerrainDAGExecutor(devices=...)`` is a
    registry swap, but the TF-44 handlers speak the executor's
    ``(stage_dict, inputs_by_dep)`` envelope contract, not the DAG
    adapter ``(inputs, params, ctx) -> ports`` contract — bridging
    that inside ``dag.py`` would need per-node edge/port translation
    (``ctx["node_id"]`` + edge maps), i.e. internals beyond the swap.
    The bake precedent (TF-44i, ``tiled_bake._execute_tile_executor``)
    instead dispatches through ``runtime.executor.execute_plan`` +
    ``default_handler_registry()`` at the call site; this helper does
    the same for the single-raster preview route, translating the
    legacy ``TerrainDAGExecutor.execute`` ctx (width/height, origin
    0/0, ``semantic_world``, request ``device`` passthrough) into
    stage params exactly as the bake translations do (generator
    ``width``/``height``, ``origin_x/y`` via ``setdefault``, azgaar
    ``params.world``, edge-derived blend ``port_map``, splat/poisson
    dependency ordering, legacy Kahn order for final-node selection).
    That translation is duplicated locally by design (the bake helper
    lives in ``tiled_bake.py``, outside this slice's owned files);
    if the bake translation changes, this copy must be re-synced —
    pinned by ``test_dag_run_executor_mode.py`` equivalence tests.

    Fail-loud typed semantics (never a silent legacy fallback):
    unknown/unbound kinds get ``execute_plan``'s preflight
    ``InvalidArgumentError`` (``field="handlers"``, stage kind/id in
    details) before any handler runs; handler-raised typed errors are
    unwrapped from ``ExecutorStageError`` preserving their class +
    details (plus stage kind/id); ``bypass`` nodes and edges consuming
    a non-primary ``source_port`` (other than ``output``) are refused
    typed, mirroring TF-44i (the envelope exposes only the primary
    port as ``grid``). Known divergences from legacy mode, all
    executor-mode-only: TF-44c builtin kinds (``constant``/``add``/
    ``concat``) are accepted; ``azgaar_bridge`` requires
    ``semantic_world`` (no synthetic-world fallback); ``cache_hits``
    is always 0 and ``cache_misses`` counts executed stages (the
    legacy HTTP path also builds a fresh executor per request, so
    its hits are 0 too). Flags/caps/output_node validation and the
    preview shaping (raster/color/stats kinds) replicate
    ``TerraForgeService.run_dag_preview`` so the response contract is
    unchanged; grid values never enter logs (dims/kind/counts only).
    """
    import copy
    import heapq

    import numpy as np

    from common_lib.modules.game_engine.exceptions import (
        DAGCycleError,
        DAGMissingInputError,
        DagResolutionExceededError,
    )
    from common_lib.modules.game_engine.feature_flags import (
        TERRAFORGE_DEVICES,
        TERRAFORGE_ENABLED,
    )
    from common_lib.modules.game_engine.terraforge.runtime.executor import (
        ExecutorStageError,
        execute_plan,
    )
    from common_lib.modules.game_engine.terraforge.runtime.executor_handlers import (
        default_handler_registry,
    )
    from common_lib.modules.game_engine.terraforge.schemas import (
        DAG_MAX_RES,
        PREVIEW_MAX_RES,
        RasterStats,
    )
    from common_lib.modules.game_engine.terraforge.service import (
        _color_preview_rgba,
        _raster_stats,
    )
    from common_lib.modules.game_engine.terraforge.three_d import devices as devices_mod
    from common_lib.modules.game_engine.terraforge.three_d.dag import (
        PRIMARY_PORT,
        REQUIRED_GROUPS,
    )
    from common_lib.modules.game_engine.terraforge.three_d.validation import (
        downsample_flat,
    )

    for fname, value in (("width", request.width), ("height", request.height)):
        if value < 1:
            raise InvalidArgumentError(f"{fname} must be >= 1", field=fname)
        if value > DAG_MAX_RES:
            raise DagResolutionExceededError(fname, value)
    if not TERRAFORGE_ENABLED.is_enabled(
        request.tenant_id
    ) or not TERRAFORGE_DEVICES.is_enabled(request.tenant_id):
        raise FeatureDisabledError(TERRAFORGE_DEVICES.name)

    dag_obj = request.dag.model_copy(deep=True)
    if request.output_node is not None and request.output_node not in {
        n.id for n in dag_obj.nodes
    }:
        raise InvalidArgumentError(
            f"output_node {request.output_node!r} is not a node in this DAG",
            field="output_node",
            details={"node_id": request.output_node},
        )
    if request.device is not None:
        devices_mod.resolve_device(request.device)
        for node in dag_obj.nodes:
            node.params = dict(node.params)
            node.params.setdefault("device", request.device)

    def _fail(message: str, *, field: str, details: dict[str, Any]) -> None:
        raise InvalidArgumentError(message, field=field, details=details)

    nodes_by_id: dict[str, Any] = {}
    index_of: dict[str, int] = {}
    for index, node in enumerate(dag_obj.nodes):
        if node.id in nodes_by_id:
            _fail(
                f"duplicate DAG node id {node.id!r}",
                field="nodes",
                details={"stage_id": node.id, "kind": node.device_type},
            )
        if node.bypass:
            _fail(
                f"executor mode: node {node.id!r} (kind {node.device_type!r}) is "
                "bypassed; executor handlers run their device unconditionally "
                "and cannot honour bypass — refusing rather than silently "
                "un-bypassing it (TF-44i bake parity)",
                field="nodes",
                details={
                    "stage_id": node.id,
                    "kind": node.device_type,
                    "reason": "bypass_unsupported",
                },
            )
        nodes_by_id[node.id] = node
        index_of[node.id] = index

    edges_by_target: dict[str, list[Any]] = {nid: [] for nid in nodes_by_id}
    for edge in dag_obj.edges:
        if edge.source_node not in nodes_by_id or edge.target_node not in nodes_by_id:
            raise DAGMissingInputError(
                edge.target_node,
                edge.target_port,
                source_node=edge.source_node,
                source_port=edge.source_port,
            )
        src_kind = nodes_by_id[edge.source_node].device_type
        primary = PRIMARY_PORT.get(src_kind)
        if primary is not None and edge.source_port not in (primary, "output"):
            _fail(
                f"executor mode: edge {edge.id!r} consumes source_port "
                f"{edge.source_port!r} of node {edge.source_node!r} "
                f"(kind {src_kind!r}); executor handlers expose only the "
                f"primary port {primary!r} as their grid payload, so this "
                "edge would silently feed the wrong grid — refusing",
                field="source_port",
                details={
                    "stage_id": edge.target_node,
                    "kind": src_kind,
                    "edge_id": edge.id,
                    "source_node": edge.source_node,
                    "source_port": edge.source_port,
                    "target_port": edge.target_port,
                    "primary_port": primary,
                    "reason": "non_primary_source_port",
                },
            )
        edges_by_target[edge.target_node].append(edge)

    # Legacy-order Kahn (node-list index tie-break, as in
    # TerrainDAGExecutor.execute + the TF-44i bake) for the echoed
    # `order` and final-node selection; execute_plan's own
    # lexicographic order only affects execution scheduling.
    indegree = {nid: 0 for nid in nodes_by_id}
    successors: dict[str, list[str]] = {nid: [] for nid in nodes_by_id}
    for edge in dag_obj.edges:
        successors[edge.source_node].append(edge.target_node)
        indegree[edge.target_node] += 1
    heap: list[tuple[int, str]] = [
        (index_of[nid], nid) for nid, deg in indegree.items() if deg == 0
    ]
    heapq.heapify(heap)
    remaining = dict(indegree)
    legacy_order: list[str] = []
    while heap:
        _idx, nid = heapq.heappop(heap)
        legacy_order.append(nid)
        for succ in successors[nid]:
            remaining[succ] -= 1
            if remaining[succ] == 0:
                heapq.heappush(heap, (index_of[succ], succ))
    if len(legacy_order) != len(nodes_by_id):
        cyclic = [n.id for n in dag_obj.nodes if n.id not in set(legacy_order)]
        raise DAGCycleError(cyclic)

    blend_aliases = {
        "a": "a",
        "height": "a",
        "input": "a",
        "b": "b",
        "other": "b",
        "second": "b",
        "mask": "mask",
        "m": "mask",
    }
    poisson_priority = {
        "mask": 0,
        "density": 1,
        "density_mask": 2,
        "input": 3,
        "height": 4,
    }

    def _splat_index(target_port: str) -> int | None:
        if target_port in ("mask", "height", "input", "a"):
            return 0
        digits = target_port[4:] if target_port.startswith("mask") else ""
        if not digits and target_port.startswith("m"):
            digits = target_port[1:]
        return int(digits) if digits.isdigit() else None

    stages: list[dict[str, Any]] = []
    for node in dag_obj.nodes:
        kind = node.device_type
        node_edges = edges_by_target[node.id]
        port_map: dict[str, str] = {}
        if kind == "blend":
            for edge in node_edges:
                canon = blend_aliases.get(edge.target_port)
                if canon is None:
                    _fail(
                        f"executor mode: blend node {node.id!r} edge {edge.id!r} "
                        f"targets unknown port {edge.target_port!r} (a/b/mask)",
                        field="target_port",
                        details={
                            "stage_id": node.id,
                            "kind": kind,
                            "edge_id": edge.id,
                            "target_port": edge.target_port,
                        },
                    )
                if canon in port_map and port_map[canon] != edge.source_node:
                    _fail(
                        f"executor mode: blend node {node.id!r} port {canon!r} is "
                        f"fed by both {port_map[canon]!r} and {edge.source_node!r}",
                        field="target_port",
                        details={"stage_id": node.id, "kind": kind, "port": canon},
                    )
                port_map[canon] = edge.source_node
            ordered_edges = list(node_edges)
        elif kind == "splatmap_packer":
            seen_channels: dict[int, str] = {}
            keyed: list[tuple[int, int, Any]] = []
            for position, edge in enumerate(node_edges):
                channel = _splat_index(edge.target_port)
                if channel is None:
                    _fail(
                        f"executor mode: splatmap node {node.id!r} edge {edge.id!r} "
                        f"targets unparseable channel port {edge.target_port!r}",
                        field="target_port",
                        details={
                            "stage_id": node.id,
                            "kind": kind,
                            "edge_id": edge.id,
                            "target_port": edge.target_port,
                        },
                    )
                if (
                    channel in seen_channels
                    and seen_channels[channel] != edge.source_node
                ):
                    _fail(
                        f"executor mode: splatmap node {node.id!r} channel "
                        f"mask{channel} is fed by both {seen_channels[channel]!r} "
                        f"and {edge.source_node!r}",
                        field="target_port",
                        details={
                            "stage_id": node.id,
                            "kind": kind,
                            "channel": channel,
                        },
                    )
                seen_channels[channel] = edge.source_node
                keyed.append((channel, position, edge))
            ordered_edges = [edge for _ch, _pos, edge in sorted(keyed)]
        elif kind == "poisson_scatter":
            ordered_edges = [
                edge
                for _prio, _pos, edge in sorted(
                    (
                        poisson_priority.get(edge.target_port, 99),
                        position,
                        edge,
                    )
                    for position, edge in enumerate(node_edges)
                )
            ]
        else:
            ordered_edges = list(node_edges)
        depends_on: list[str] = []
        for edge in ordered_edges:
            if edge.source_node not in depends_on:
                depends_on.append(edge.source_node)

        params = copy.deepcopy(node.params or {})
        # Handler ctx origin comes from params; setdefault keeps an
        # explicit node origin winning, exactly as the legacy
        # adapters' params.get("origin_x", ctx) does (ctx origin here
        # is the single-raster 0.0 the legacy execute call passes).
        params.setdefault("origin_x", 0.0)
        params.setdefault("origin_y", 0.0)
        if not REQUIRED_GROUPS.get(kind):
            # Generator/world-source kinds: handler takes dims from
            # params (else a dep grid); legacy ctx dims are the raster.
            params["width"] = int(request.width)
            params["height"] = int(request.height)
        if kind == "azgaar_bridge":
            params["world"] = request.semantic_world
        if kind == "blend":
            params["port_map"] = dict(port_map)
        stages.append(
            {"id": node.id, "kind": kind, "params": params, "depends_on": depends_on}
        )

    logger.info(
        "terraforge.dag_run.executor.started stages=%s width=%s height=%s",
        len(stages),
        int(request.width),
        int(request.height),
    )
    try:
        result = execute_plan(
            stages,
            [stage["id"] for stage in stages],
            default_handler_registry(),
            {},
        )
    except ExecutorStageError as exc:
        cause = exc.__cause__ or exc
        stage_details = {
            "stage_id": exc.stage_id,
            "kind": exc.kind,
            "error_class": type(cause).__name__,
        }
        if isinstance(cause, InvalidArgumentError):
            raise InvalidArgumentError(
                str(cause),
                field=cause.details.get("field"),
                details={**cause.details, **stage_details},
            ) from exc
        if isinstance(cause, TerraForgeError):
            raise cause from exc
        raise InvalidArgumentError(
            f"executor stage {exc.stage_id!r} (kind {exc.kind!r}) failed: {cause}",
            field="executor",
            details=stage_details,
        ) from exc

    executed: list[str] = list(result["executed"])
    raw_outputs: dict[str, Any] = result["outputs"]
    outputs: dict[str, dict[str, Any]] = {}
    for nid in legacy_order:
        kind = nodes_by_id[nid].device_type
        primary = PRIMARY_PORT.get(kind)
        envelope = raw_outputs.get(nid)
        if (
            kind == "poisson_scatter"
            and isinstance(envelope, dict)
            and "points" in envelope
        ):
            points = np.asarray(envelope["points"])
            outputs[nid] = {"positions": points, "output": points}
        elif isinstance(envelope, dict) and "grid" in envelope:
            grid = np.asarray(envelope["grid"])
            converted: dict[str, Any] = {}
            if primary is not None:
                converted[primary] = grid
            converted["output"] = grid
            for port_name, port_value in (envelope.get("ports") or {}).items():
                converted[str(port_name)] = np.asarray(port_value)
            outputs[nid] = converted
        elif envelope is None:
            outputs[nid] = {}
        else:
            # TF-44c builtin raw-value output (executor mode only).
            outputs[nid] = {"output": np.asarray(envelope)}

    def _safe_stats(arr: Any) -> dict[str, Any]:
        """Legacy ``_stats`` shape, safe for scalar builtin outputs."""
        a = np.asarray(arr)
        if a.ndim >= 2:
            shape = [int(a.shape[0]), int(a.shape[1])]
        elif a.ndim == 1:
            shape = [int(a.shape[0])]
        else:
            shape = []
        if a.dtype.kind in "fiu" and a.size:
            return {
                "shape": shape,
                "min": float(a.min()),
                "max": float(a.max()),
                "mean": float(a.mean()),
                "finite": bool(np.isfinite(a).all()),
            }
        return {
            "shape": shape,
            "min": 0.0,
            "max": 0.0,
            "mean": 0.0,
            "finite": bool(a.size == 0),
        }

    nodes_summary: dict[str, Any] = {}
    for nid in legacy_order:
        nodes_summary[nid] = {
            "device_type": nodes_by_id[nid].device_type,
            "status": "computed" if nid in executed else "",
            "outputs": {port: _safe_stats(arr) for port, arr in outputs[nid].items()},
        }

    # Preview selection replicates run_dag_preview over the converted
    # legacy-shaped outputs (primary port, "output" fallback,
    # output_node echo only when requested).
    final_id = legacy_order[-1] if legacy_order else None
    preview: list[float] = []
    preview_rgba: list[int] = []
    preview_w = preview_h = 0
    stats: dict[str, Any] | None = None
    preview_kind = "none"
    output_port: str | None = None
    node_stats: dict[str, Any] | None = None
    target_id = request.output_node if request.output_node is not None else final_id
    if target_id is not None:
        device_type = nodes_by_id[target_id].device_type
        primary = PRIMARY_PORT.get(device_type, "output")
        node_out = outputs.get(target_id, {})
        arr = node_out.get(primary)
        if arr is None and "output" in node_out:
            arr = node_out["output"]
            output_port = "output"
        elif arr is not None:
            output_port = primary
        if request.output_node is not None:
            node_stats = {
                "node_id": target_id,
                "device_type": device_type,
                "cache_hit": False,
            }
            if arr is None:
                raise DAGMissingInputError(target_id, primary)
        if arr is not None:
            arr_np = np.asarray(arr)
            if output_port == "positions" or primary == "positions":
                preview_kind = "stats"
                stats = _raster_stats(arr_np)
            elif arr_np.ndim == 3 and arr_np.shape[2] in (3, 4):
                preview_rgba, preview_w, preview_h = _color_preview_rgba(
                    arr_np, max_res=PREVIEW_MAX_RES
                )
                stats = _raster_stats(arr_np)
                preview_kind = "color"
            else:
                arr2d = arr_np
                if arr2d.ndim == 3:
                    arr2d = arr2d[:, :, 0]
                if arr2d.ndim != 2:
                    raise InvalidArgumentError(
                        f"executor mode: final node {target_id!r}:{output_port!r} "
                        f"output has shape {tuple(arr_np.shape)}, expected a "
                        "2-D raster (or HxWx3/HxWx4 color / Nx2 positions)",
                        field="output_port",
                        details={
                            "node_id": target_id,
                            "output_port": output_port,
                            "shape": [int(s) for s in arr_np.shape],
                        },
                    )
                preview, preview_w, preview_h = downsample_flat(
                    arr2d, max_res=PREVIEW_MAX_RES
                )
                stats = _raster_stats(arr2d)
                preview_kind = "raster"

    logger.info(
        "terraforge.dag_run.executor.completed executed=%s preview_kind=%s",
        len(executed),
        preview_kind,
    )
    return DagRunResponse(
        status="ok",
        width=int(request.width),
        height=int(request.height),
        order=legacy_order,
        cache_hits=0,
        cache_misses=len(executed),
        nodes=nodes_summary,
        preview=preview,
        preview_rgba=preview_rgba,
        preview_width=preview_w,
        preview_height=preview_h,
        stats=RasterStats(**stats) if stats is not None else None,
        preview_kind=preview_kind,
        output_node=request.output_node,
        output_port=output_port if request.output_node is not None else None,
        node_stats=node_stats,
    )


@router.post("/dag/run", response_model=DagRunResponse)
def run_dag(request: _DagRunRequest) -> DagRunResponse:
    """Run a terrain DAG (<=1024px); downsampled preview.

    DAG-1: ``output_node`` previews that node's primary output instead
    of the final node's (``preview_kind``/``node_stats`` echo the
    resolution; non-raster outputs are stats-only). Unknown node -> 400
    typed (``field=output_node``).

    TF-44o additive: ``handler_mode`` (``"legacy"`` default — the
    pre-existing ``TerrainDAGExecutor`` dispatch, byte-identical — or
    ``"executor"`` — the TF-44 generation-executor dispatch via
    ``execute_plan`` + ``default_handler_registry()``, fail-loud typed
    on unbound kinds/shapes with no silent legacy fallback; see
    :func:`_run_dag_executor_mode` for the translation + divergences).
    """
    try:
        if request.handler_mode == "executor":
            return _run_dag_executor_mode(request)
        return DagRunResponse(**_service().run_dag_preview(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# EXP-P2-45 DAG device gallery (thin; no-arg audit over the registry)
# ----------------------------------------------------------------------


class DagDeviceGalleryRequest(BaseModel):
    """Route-local no-arg request for ``POST /dag/device-gallery``.

    ``TerraForgeService.dag_device_gallery`` takes no arguments
    (``terraforge/service.py``, EXP-P2-45) and ``terraforge/schemas``
    defines no request model for it, so this empty model — the
    ``DagBakeRequest`` route-local precedent (rule 07) — exists only
    to keep the POST body uniform with the other terraforge POSTs
    (``json={}``). Extra keys are refused (FastAPI 422) rather than
    silently ignored; there is no field for the handler to validate
    because the service audit takes no input (hence no typed-400
    path: flag-off is its only typed error).
    """

    model_config = ConfigDict(extra="forbid")


@router.post("/dag/device-gallery")
def dag_device_gallery(request: DagDeviceGalleryRequest) -> dict[str, Any]:
    """Audit DAG device gallery completeness (EXP-TF-04 / EXP-P2-45).

    Thin handler: calls ONE service method via the existing
    ``_service()`` factory (a fresh, stateless ``TerraForgeService``
    per call — the ``/dag/run`` / ``/devices`` precedent in this
    file; no singleton) and returns its report dict unchanged (no
    ``response_model`` — the ``/dag/bake`` dict pass-through
    precedent; the ``@node terraforge.dag_device_gallery`` output
    schema documents the shape). Read-only: nothing is executed.
    The flag gate is service-side ``TERRAFORGE_ENABLED`` (as-read in
    ``dag_device_gallery``; no ``TERRAFORGE_DEVICES`` check here, so
    HTTP mirrors the ``@node``) -> typed ``FeatureDisabledError``
    -> 503 via ``_http_error``.
    """
    try:
        return _service().dag_device_gallery()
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


# ----------------------------------------------------------------------
# TF-3D-08 globe texture export (thin; fresh world per request)
# ----------------------------------------------------------------------
#
# Equirectangular planet texture (No Man's Sky-style full-globe view
# in addition to the flat walkthrough): stateless like the Wave-6
# exports — a fresh world per request via ONE service method — but
# generation goes through ``generate_semantic_world`` (points cap
# 10000 typed ``ResolutionCapError`` -> 400, checked before the
# service call like the generate/world cap; the tighter 800 export
# cap does not apply here). ``width`` is likewise capped before the
# service call (2048 typed -> 400; the service re-validates). The
# texture is deterministic per (seed, points, width), so the
# response carries a quoted SHA-256 ``ETag`` (no sibling route sets
# one today — additive here for cacheability of an immutable,
# content-addressed image) plus the same digest in
# ``X-Terraforge-Globe-Sha256``. Flag-off -> 503 via ``_http_error``.


@router.get("/globe/texture")
def export_globe_texture_png(
    seed: int = 42,
    points: int = 800,
    landmass_type: LandmassType = LandmassType.CONTINENT,
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH,
    width: int = 1024,
) -> Response:
    """Equirectangular globe texture PNG (points <= 10000, width <= 2048)."""
    try:
        if points > GENERATE_WORLD_HTTP_POINTS_MAX:
            raise ResolutionCapError(
                field="points",
                requested=points,
                maximum=GENERATE_WORLD_HTTP_POINTS_MAX,
                what="globe texture points",
            )
        if width > GLOBE_TEXTURE_WIDTH_MAX:
            raise ResolutionCapError(
                field="width",
                requested=width,
                maximum=GLOBE_TEXTURE_WIDTH_MAX,
                what="globe texture",
            )
        data = _service().export_globe_texture_png(
            seed=seed,
            points=points,
            landmass_type=landmass_type,
            terrain_character=terrain_character,
            width=width,
        )
        digest = hashlib.sha256(data).hexdigest()
        return Response(
            content=data,
            media_type="image/png",
            headers={
                **_attachment(f"terraforge-seed{seed}-globe.png"),
                "ETag": f'"{digest}"',
                "X-Terraforge-Globe-Sha256": digest,
            },
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# SSOT A-F wiring (SSOT-INT1; thin /ssot/* handlers, one service call each)
# ----------------------------------------------------------------------
#
# Stateless like the exports: world endpoints generate a fresh world
# from seed/points per request (points <= 800 typed 400 via
# ``_check_ssot_points`` — checked before the service call like the
# export cap), then apply ONE TerraForgeService SSOT method. Flag-off
# -> 503 via ``_http_error``; subpackage ValueErrors arrive already
# translated to typed ``InvalidArgumentError`` by the service -> 400.
# Seasonal/vegetation/traversal routes pass ``include_arrays=True``
# (full per-cell lists, <=800 cells); flood returns the downsampled
# mask preview; package-manifest writes only under the bounded
# ``GENERATED_CONTENT/terraforge_packages/<stable_id>`` directory
# (the service owns the path — no caller path is accepted here).


def _check_ssot_points(points: int) -> None:
    if points > SSOT_HTTP_POINTS_MAX:
        raise ResolutionCapError(
            field="points",
            requested=points,
            maximum=SSOT_HTTP_POINTS_MAX,
            what="semantic-world SSOT points",
        )


def _ssot_world_kwargs(request: SsotWorldRequest) -> dict[str, Any]:
    return {
        "seed": request.seed,
        "points": request.points,
        "landmass_type": request.landmass_type,
        "terrain_character": request.terrain_character,
        "tenant_id": request.tenant_id,
    }


@router.post("/ssot/macro")
def ssot_macro(request: SsotWorldRequest) -> dict[str, Any]:
    """Measured world-form classification for a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().analyze_macro(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/geology")
def ssot_geology(request: SsotWorldRequest) -> dict[str, Any]:
    """Per-cell geological layer assignment for a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().assign_geology(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/flood", response_model=SsotFloodResponse)
def ssot_flood(request: SsotFloodRequest) -> SsotFloodResponse:
    """Flood variant stats + downsampled mask preview."""
    try:
        _check_ssot_points(request.points)
        return SsotFloodResponse(
            **_service().flood_variant_endpoint(
                None, request.level_offset, **_ssot_world_kwargs(request)
            )
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/seasonal", response_model=SsotSeasonalResponse)
def ssot_seasonal(request: SsotSeasonalRequest) -> SsotSeasonalResponse:
    """Seasonal climate/biomes with full per-cell arrays (<=800)."""
    try:
        _check_ssot_points(request.points)
        return SsotSeasonalResponse(
            **_service().seasonal_climate(
                None, request.season, include_arrays=True, **_ssot_world_kwargs(request)
            )
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/biome-override", response_model=SsotBiomeOverrideResponse)
def ssot_biome_override(request: SsotBiomeOverrideRequest) -> SsotBiomeOverrideResponse:
    """Force a biome on cells; returns before/after counts summary."""
    try:
        _check_ssot_points(request.points)
        return SsotBiomeOverrideResponse(
            **_service().biome_override(
                None,
                request.cell_ids,
                request.biome_id,
                **_ssot_world_kwargs(request),
            )
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/vegetation", response_model=SsotVegetationResponse)
def ssot_vegetation(request: SsotWorldRequest) -> SsotVegetationResponse:
    """Vegetation summary + stands + full density arrays (<=800)."""
    try:
        _check_ssot_points(request.points)
        return SsotVegetationResponse(
            **_service().vegetation_density(
                include_arrays=True, **_ssot_world_kwargs(request)
            )
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/landmarks")
def ssot_landmarks(request: SsotWorldRequest) -> dict[str, Any]:
    """Explorable natural-landmark catalogue for a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().natural_landmarks(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/network")
def ssot_network(request: SsotWorldRequest) -> dict[str, Any]:
    """Burg transport-network connectivity report."""
    try:
        _check_ssot_points(request.points)
        return _service().transport_network(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/railways")
def ssot_railways(request: SsotWorldRequest) -> dict[str, Any]:
    """Rail specs between burgs of a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().plan_railways(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/canals")
def ssot_canals(request: SsotWorldRequest) -> dict[str, Any]:
    """Canal cut candidates between water bodies."""
    try:
        _check_ssot_points(request.points)
        return _service().canal_candidates(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/crossings")
def ssot_crossings(request: SsotCrossingsRequest) -> dict[str, Any]:
    """Bridge/tunnel crossings (all routes, or ``route_ids`` subset)."""
    try:
        _check_ssot_points(request.points)
        return _service().scan_crossings(
            None, request.route_ids, **_ssot_world_kwargs(request)
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/utilities")
def ssot_utilities(request: SsotWorldRequest) -> dict[str, Any]:
    """Per-burg utility coverage/deficit report."""
    try:
        _check_ssot_points(request.points)
        return _service().utility_report(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/parcels")
def ssot_parcels(request: SsotWorldRequest) -> dict[str, Any]:
    """Settlement parcels for all burgs of a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().parcels_for_world(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/buildings")
def ssot_buildings(request: SsotBuildingsRequest) -> dict[str, Any]:
    """Building footprint specs for a fresh world (specs only)."""
    try:
        _check_ssot_points(request.points)
        return _service().buildings_for_world(
            building_seed=request.building_seed, **_ssot_world_kwargs(request)
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/floorplan")
def ssot_floorplan(request: SsotFloorplanRequest) -> dict[str, Any]:
    """Interior spec from a footprint polygon (metres)."""
    try:
        return _service().generate_floorplan(
            request.footprint,
            request.floors,
            request.seed,
            request.style,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/interior-populate")
def ssot_interior_populate(request: SsotInteriorRequest) -> dict[str, Any]:
    """Furniture placements for an interior spec dict (capped 200)."""
    try:
        return _service().populate_interior(
            request.interior, request.seed, tenant_id=request.tenant_id
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/interior-validate")
def ssot_interior_validate(request: SsotInteriorRequest) -> dict[str, Any]:
    """Connectivity/door/stair checks for an interior spec dict."""
    try:
        return _service().validate_interior(
            request.interior, tenant_id=request.tenant_id
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/cave")
def ssot_cave(request: SsotCaveRequest) -> dict[str, Any]:
    """Cave system spec (seed/chambers/entrances; no world)."""
    try:
        return _service().generate_cave(
            request.seed,
            chamber_count=request.chamber_count,
            surface_points=request.surface_points,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/mine")
def ssot_mine(request: SsotMineRequest) -> dict[str, Any]:
    """Mine layout derived from a cave spec dict."""
    try:
        return _service().generate_mine(
            request.cave, request.seed, tenant_id=request.tenant_id
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/dungeon")
def ssot_dungeon(request: SsotDungeonRequest) -> dict[str, Any]:
    """Semantic dungeon graph spec (seed/rooms; no world)."""
    try:
        return _service().generate_dungeon(
            request.seed,
            room_count=request.room_count,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/traversal", response_model=SsotTraversalResponse)
def ssot_traversal(request: SsotWorldRequest) -> SsotTraversalResponse:
    """Per-cell traversal classes/slopes (full lists, <=800 cells)."""
    try:
        _check_ssot_points(request.points)
        return SsotTraversalResponse(
            **_service().traversal_classes(
                include_arrays=True, **_ssot_world_kwargs(request)
            )
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/reachability")
def ssot_reachability(request: SsotWorldRequest) -> dict[str, Any]:
    """Land reachability report for a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().reachability_report(**_ssot_world_kwargs(request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/partition")
def ssot_partition(request: SsotPartitionRequest) -> dict[str, Any]:
    """Streaming tiles of ``tile_m`` metres for a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().partition_world(
            None, request.tile_m, **_ssot_world_kwargs(request)
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/quality")
def ssot_quality(request: SsotQualityRequest) -> dict[str, Any]:
    """Quality-gate score report over a fresh world."""
    try:
        _check_ssot_points(request.points)
        return _service().quality_gates(
            validation_report=request.validation_report,
            **_ssot_world_kwargs(request),
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/preflight")
def ssot_preflight(request: SsotPreflightRequest) -> dict[str, Any]:
    """Resource tier for a job size (no world generation)."""
    try:
        return _service().preflight(
            points=request.points,
            resolution=request.resolution,
            resources=request.resources,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/ssot/package-manifest", response_model=SsotPackageResponse)
def ssot_package_manifest(request: SsotPackageRequest) -> SsotPackageResponse:
    """Write a bounded package under generated_content and return manifest.

    The output directory is service-owned
    (``terraforge_packages/<stable_id>``); no caller path is accepted.
    """
    try:
        _check_ssot_points(request.points)
        return SsotPackageResponse(
            **_service().package_manifest(
                heightmap_res=request.heightmap_res, **_ssot_world_kwargs(request)
            )
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Projects persistence (file-backed .gengine store; thin CRUD over the
# TerraForgeService project methods — request/response SSOT is
# schemas.ProjectFile / ProjectSaveResponse / ProjectsListResponse)
# ----------------------------------------------------------------------
#
# POST/PUT accept a bare ProjectFile JSON body (typed dict here so
# document validation inside the store surfaces as typed 400, not
# framework 422); the server assigns the id
# (sanitised slug of the project name + short content hash) and
# returns 201 {id, ..., project}. GET /projects/{id} returns the bare
# ProjectFile. PUT/DELETE take the id from the path (DELETE -> 204).
# Flag-off -> 503; invalid id/document -> 400 typed; missing -> 404
# typed (ProjectNotFoundError) — all via ``_http_error``.


@router.post("/projects", response_model=ProjectSaveResponse, status_code=201)
def create_project(request: dict[str, Any]) -> ProjectSaveResponse:
    """Create a project (server-assigned id); 201 + stored document."""
    try:
        return ProjectSaveResponse(**_service().save_project(None, request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/projects", response_model=ProjectsListResponse)
def list_projects() -> ProjectsListResponse:
    """List project summaries (id/name/seed/updated_at/size)."""
    try:
        return ProjectsListResponse(**_service().list_projects())
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/projects/{project_id}", response_model=ProjectFile)
def get_project(project_id: str) -> ProjectFile:
    """Return the full stored ProjectFile document (404 when absent)."""
    try:
        return ProjectFile(**_service().get_project(project_id)["project"])
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.put("/projects/{project_id}", response_model=ProjectSaveResponse)
def update_project(project_id: str, request: dict[str, Any]) -> ProjectSaveResponse:
    """Atomically replace one stored project document."""
    try:
        return ProjectSaveResponse(**_service().save_project(project_id, request))
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.delete("/projects/{project_id}", status_code=204)
def delete_project(project_id: str) -> Response:
    """Delete one stored project and its version history (204).

    TF-67h (TF-67g F3): previously only the ``.gengine`` document
    was removed and ``<id>.versions.jsonl`` was orphaned on disk
    forever. Pinned order/semantics: the project document is
    deleted first via the service (typed 404/400/503 unchanged --
    on those the history is untouched), then the history file is
    removed via ``_versions_store().delete_history`` (idempotent:
    no history file -> clean 204). If history removal FAILS after
    the document is already gone, the partial state is surfaced
    honestly as a typed 500 (``TerraForgeError`` fallthrough in
    ``_http_error``) whose details carry ``project_deleted: true``
    and ``history_removed: false`` -- never a clean 204 over an
    orphan. A repeat DELETE after that is 404 (the document is
    gone), so a leftover orphan is then only removable directly
    from the store root.
    """
    try:
        _service().delete_project(project_id)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc
    try:
        _versions_store().delete_history(project_id)
    except TerraForgeError as exc:
        logger.error(
            "terraforge projects: deleted %s but history removal failed: %s",
            project_id,
            exc.message,
        )
        partial = TerraForgeError(
            f"terraforge project {project_id!r} was deleted but its version "
            f"history could not be removed: {exc.message}",
            details={
                **exc.details,
                "project_id": project_id,
                "project_deleted": True,
                "history_removed": False,
            },
        )
        raise _http_error(partial) from exc
    except Exception as exc:  # noqa: BLE001 -- boundary translation (rule 10)
        logger.error(
            "terraforge projects: deleted %s but history removal failed: %s",
            project_id,
            exc,
        )
        partial = TerraForgeError(
            f"terraforge project {project_id!r} was deleted but its version "
            f"history could not be removed: {exc}",
            details={
                "project_id": project_id,
                "project_deleted": True,
                "history_removed": False,
                "error": str(exc),
            },
        )
        raise _http_error(partial) from exc
    return Response(status_code=204)


# ----------------------------------------------------------------------
# INT-3c tiled DAG bake (synchronous; jobs wiring deferred)
# ----------------------------------------------------------------------
#
# POST /dag/bake runs the halo-padded tiled bake synchronously in the
# request (the ``terraforge.tiled_bake`` core-jobs submission path in
# ``TiledBakeService.submit_to_jobs`` is NOT wired here — a later slice
# can queue the same call). The world is generated from ``seed`` /
# ``points`` via ``TiledBakeService.bake_from_seed`` (the same
# ``two_d.pipeline.build_semantic_world`` builder the service's
# ``generate_semantic_world`` exports use), keeping the route
# stateless like the exports: ``points`` <= 800 typed 400 via
# ``_check_export_points``; total extent pixels (width x height from
# ``extent_pixels``) <= 4M and tile count <= 64, both typed 400
# (``InvalidArgumentError``) — caps are checked before the service
# call, never silently truncated. The ``TERRAFORGE_TILED_BAKE`` flag
# gate lives in the service (typed ``FeatureDisabledError`` -> 503
# via ``_http_error``).
#
# ``out_dir`` is optional: omitted, the bake lands in the
# service-owned default ``GENERATED_CONTENT/terraforge_bakes/
# seed<seed>_points<points>`` (resumable — a repeat call with the same
# dag/extent resumes/skips completed tiles per the bake manifest
# semantics). A caller-supplied ``out_dir`` must resolve strictly
# under ``GENERATED_CONTENT/terraforge_bakes`` (path traversal ->
# typed 400); tests monkeypatch this module's ``GENERATED_CONTENT``
# global to a tmp root. Tile size / halo come from the extent's
# ``tile_resolution`` / ``halo_pixels`` fields.

_BAKE_MAX_EXTENT_PIXELS = 4_000_000
_BAKE_MAX_TILES = 64
_BAKE_OUT_SUBDIR = "terraforge_bakes"


class DagBakeRequest(BaseModel):
    """Route-local request for ``POST /dag/bake`` (INT-3c).

    ``dag`` / ``extent`` reuse the ``terraforge.schemas`` contract
    models (rule 15); the remaining fields are transport-only.
    """

    seed: int = 42
    points: int = 800
    dag: TerrainDAG
    extent: BuildExtent = Field(default_factory=BuildExtent)
    out_dir: str | None = None
    output_node: str | None = None
    output_port: str | None = None


def _bake_service() -> TiledBakeService:
    return TiledBakeService()


def _resolve_bake_out_dir(request: DagBakeRequest) -> Path:
    base = (GENERATED_CONTENT / _BAKE_OUT_SUBDIR).resolve()
    if request.out_dir is None:
        return base / f"seed{request.seed}_points{request.points}"
    resolved = Path(request.out_dir).expanduser().resolve()
    if resolved == base or not resolved.is_relative_to(base):
        raise InvalidArgumentError(
            "out_dir must resolve under GENERATED_CONTENT/terraforge_bakes",
            field="out_dir",
            details={"out_dir": str(resolved), "base": str(base)},
        )
    return resolved


def _check_bake_caps(request: DagBakeRequest) -> None:
    width_px, height_px = extent_pixels(request.extent)
    total_pixels = width_px * height_px
    if total_pixels > _BAKE_MAX_EXTENT_PIXELS:
        raise InvalidArgumentError(
            f"tiled bake extent is {total_pixels} pixels "
            f"({width_px}x{height_px}), exceeding the maximum of "
            f"{_BAKE_MAX_EXTENT_PIXELS} for this phase",
            field="extent",
            details={
                "requested": total_pixels,
                "maximum": _BAKE_MAX_EXTENT_PIXELS,
                "width_px": width_px,
                "height_px": height_px,
            },
        )
    tile_res = int(request.extent.tile_resolution)
    tile_count = -(-width_px // tile_res) * -(-height_px // tile_res)
    if tile_count > _BAKE_MAX_TILES:
        raise InvalidArgumentError(
            f"tiled bake extent plans {tile_count} tiles at "
            f"tile_resolution={tile_res}, exceeding the maximum of "
            f"{_BAKE_MAX_TILES} for this phase",
            field="tile_resolution",
            details={
                "requested": tile_count,
                "maximum": _BAKE_MAX_TILES,
                "width_px": width_px,
                "height_px": height_px,
                "tile_resolution": tile_res,
            },
        )


@router.post("/dag/bake")
def dag_bake(request: DagBakeRequest) -> dict[str, Any]:
    """Synchronously bake a terrain DAG over a build extent (tiled).

    Seed-based and stateless (fresh world per request, points <= 800;
    extent pixels <= 4M; tiles <= 64). Returns the ``BakeReport`` dict
    (``status``/``tiles``/``seams``/``world_hash``/``manifest_path``/
    ...); tiles + ``manifest.json`` are written under ``out_dir``
    (default ``GENERATED_CONTENT/terraforge_bakes/seed<seed>_points
    <points>``). Flag-off (``TERRAFORGE_TILED_BAKE``) -> 503 via
    ``_http_error``; invalid dag -> 400 typed from the bake service.
    """
    try:
        _check_export_points(request.points)
        _check_bake_caps(request)
        report = _bake_service().bake_from_seed(
            request.dag,
            extent=request.extent,
            out_dir=_resolve_bake_out_dir(request),
            seed=request.seed,
            points=request.points,
            output_node=request.output_node,
            output_port=request.output_port,
        )
        return report.to_dict()
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-44 generation-graph mechanics (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Stateless like the exports: every handler rebuilds the graph from the
# supplied stage dicts via ONE ``GenerationGraphMechanicsService``
# method, instantiated per call through ``_generation_graph_service``
# (the ``_service`` / ``_genai_service`` / ``_bake_service`` precedent in
# this file — the service holds no state between calls). Request shapes
# are the ``runtime.service_api`` models verbatim (rule 15); responses
# are the service dicts unchanged. Flag gate
# (``GAME_MECHANICS_GENERATION_GRAPH_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error``; invalid stages /
# unknown stage ids -> typed ``InvalidArgumentError`` -> 400 via
# ``_http_error``. Persist the returned ``stages`` / ``locks`` and pass
# them back for the next call.


def _generation_graph_service() -> GenerationGraphMechanicsService:
    return GenerationGraphMechanicsService()


@router.post("/generation-graph/build")
def generation_graph_build(request: BuildGraphRequest) -> dict[str, Any]:
    """Build and validate a generation graph from stage dicts."""
    try:
        return _generation_graph_service().build_graph(
            request.stages,
            world=request.world,
            locks=request.locks,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/generation-graph/partial-plan")
def generation_graph_partial_plan(
    request: PartialRegenerationPlanRequest,
) -> dict[str, Any]:
    """Downstream-only rerun plan for ``changed_stage_ids`` (no execution)."""
    try:
        return _generation_graph_service().partial_regeneration_plan(
            request.stages,
            request.changed_stage_ids,
            world=request.world,
            locks=request.locks,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/generation-graph/request-regen")
def generation_graph_request_regen(
    request: RequestPartialRegenerationRequest,
) -> dict[str, Any]:
    """Re-seed one stage (``node_id`` / ``seed``) and plan its rerun set."""
    try:
        return _generation_graph_service().request_partial_regeneration(
            request.stages,
            node_id=request.node_id,
            seed=request.seed,
            world=request.world,
            locks=request.locks,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/generation-graph/set-lock")
def generation_graph_set_lock(request: SetStageLockRequest) -> dict[str, Any]:
    """Lock or unlock one stage's authored output (§22.5)."""
    try:
        return _generation_graph_service().set_stage_lock(
            request.stages,
            stage_id=request.stage_id,
            locked=request.locked,
            override_hash=request.override_hash,
            world=request.world,
            locks=request.locks,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-67b project versioning (thin; pure core + JSONL history store)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-67b, sole owner this
# wave). Sibling-relative paths under the ``/projects`` prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``):
#
# - ``POST /projects/{project_id}/versions`` {label} -> 201 snapshot
#   of the *currently stored* project, loaded via the existing
#   projects read API (``TerraForgeService.get_project`` -- the same
#   call ``GET /projects/{id}`` makes, so the ``TERRAFORGE_ENABLED``
#   projects gate and the typed 404 for a missing project are
#   inherited unchanged; flag-off -> 503 via ``_http_error`` before
#   any history is read or written). The snapshot is a core
#   ``snapshot(project, label, tick)`` root record (``parent_id``
#   None; tick = previous max + 1, first tick 1) persisted by the
#   JSONL ``ProjectVersioningStore`` beside the ``.gengine`` file.
# - ``GET /projects/{project_id}/versions`` -> ``{project_id,
#   versions, count}`` with records ordered by the core
#   ``list_versions`` ((tick, version_id)); an existing project with
#   no history yet lists ``[]``/0 (the store's tolerant-missing-file
#   behaviour -- project existence was still checked first, so a
#   missing project is a typed 404, not an empty list).
# - ``POST /projects/{project_id}/versions/diff`` {from_id, to_id}
#   -> 200 core ``diff_projects`` over the two stored projects, as
#   ``{project_id, from_id, to_id, added, removed, changed,
#   length_changes}``. POST-with-body (not ``GET .../{vid}/diff?
#   against=...``) follows this router's dominant POST-dict style
#   and keeps both ids in one validated body (documented choice).
# - ``POST /projects/{project_id}/versions/branch``
#   {from_version_id, label} -> 201: the core ``branch`` record
#   (deep copy of the branched-from project, ``parent_id`` =
#   from_version_id) persisted; only the new record is appended.
# - ``POST /projects/{project_id}/versions/three-way``
#   {base_id, ours_id, theirs_id} -> 200 *preview* (core
#   ``three_way_check``; no merged document is produced or claimed).
#   The core ``MISSING`` sentinel is wire-encoded as exactly
#   ``{"__missing__": true}`` (``encode_missing`` in
#   ``projects_versioning_store`` -- the documented wire encoding).
#
# Unknown version ids (diff/branch/three-way) -> typed
# ``InvalidArgumentError`` 400 (the core's convention, e.g.
# ``branch`` on an absent source: ``field=from_version_id``; the
# route helpers name ``from_id``/``to_id``/``base_id``/``ours_id``/
# ``theirs_id``), distinct from the typed project 404 above. All
# errors translate via ``_http_error``. Request shapes are
# route-local models (the ``DagBakeRequest`` precedent in this file);
# responses are plain dicts (the SSOT-section precedent) -- no new
# schema/@node surface this slice (routes-only, like the projects
# CRUD section above).


class ProjectVersionSnapshotRequest(BaseModel):
    """Route-local request for ``POST /projects/{id}/versions`` (TF-67b)."""

    label: str


class ProjectVersionDiffRequest(BaseModel):
    """Route-local request for ``POST /projects/{id}/versions/diff``."""

    from_id: str
    to_id: str


class ProjectVersionBranchRequest(BaseModel):
    """Route-local request for ``POST /projects/{id}/versions/branch``."""

    from_version_id: str
    label: str


class ProjectVersionThreeWayRequest(BaseModel):
    """Route-local request for ``POST /projects/{id}/versions/three-way``."""

    base_id: str
    ours_id: str
    theirs_id: str


def _versions_store() -> ProjectVersioningStore:
    # Process-wide singleton in common_lib (JSONL store beside the
    # .gengine projects); tests reset/repoint it via
    # ``reset_project_versioning_store`` — the _prefab_service seam.
    return get_project_versioning_store()


def _stored_project(project_id: str) -> dict[str, Any]:
    """Load the stored project via the projects read API (as-read).

    Goes through ``TerraForgeService.get_project`` so the projects
    flag gate (``TERRAFORGE_ENABLED`` -> typed 503) and the typed
    project 404 (``ProjectNotFoundError`` -> 404 via ``_http_error``)
    are inherited unchanged by every versioning route.
    """
    return _service().get_project(project_id)["project"]


def _find_version_record(
    project_id: str, records: list[Any], version_id: str, field: str
) -> Any:
    """One history record by id, or a typed 400 naming ``field``."""
    for record in records:
        if record.version_id == version_id:
            return record
    raise InvalidArgumentError(
        f"project {project_id!r} has no version {version_id!r}",
        field=field,
        details={"project_id": project_id, "version_id": version_id},
    )


@router.post("/projects/{project_id}/versions", status_code=201)
def create_project_version(
    project_id: str, request: ProjectVersionSnapshotRequest
) -> dict[str, Any]:
    """Snapshot the currently stored project as a new version (201)."""
    try:
        project = _stored_project(project_id)
        store = _versions_store()
        record = _core_snapshot(project, request.label, store.next_tick(project_id))
        return {"project_id": project_id, **store.append(project_id, record)}
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/projects/{project_id}/versions")
def list_project_versions(project_id: str) -> dict[str, Any]:
    """List one project's version records (core tick order)."""
    try:
        _stored_project(project_id)
        records = _core_list_versions(_versions_store().load_records(project_id))
        versions = [record.to_dict() for record in records]
        return {"project_id": project_id, "versions": versions, "count": len(versions)}
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/projects/{project_id}/versions/diff")
def diff_project_versions(
    project_id: str, request: ProjectVersionDiffRequest
) -> dict[str, Any]:
    """Structural diff between two stored versions (POST body ids)."""
    try:
        _stored_project(project_id)
        records = _versions_store().load_records(project_id)
        from_record = _find_version_record(
            project_id, records, request.from_id, "from_id"
        )
        to_record = _find_version_record(project_id, records, request.to_id, "to_id")
        diff = _core_diff_projects(from_record.project, to_record.project)
        return {
            "project_id": project_id,
            "from_id": request.from_id,
            "to_id": request.to_id,
            **diff,
        }
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/projects/{project_id}/versions/branch", status_code=201)
def branch_project_version(
    project_id: str, request: ProjectVersionBranchRequest
) -> dict[str, Any]:
    """Branch from an existing version (201; parent_id = source id)."""
    try:
        _stored_project(project_id)
        store = _versions_store()
        history = _core_branch(
            store.load_records(project_id), request.from_version_id, request.label
        )
        return {"project_id": project_id, **store.append(project_id, history[-1])}
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/projects/{project_id}/versions/three-way")
def three_way_project_versions(
    project_id: str, request: ProjectVersionThreeWayRequest
) -> dict[str, Any]:
    """Three-way merge *preview* over three stored versions (no merge).

    Absent-side values are the core ``MISSING`` sentinel, wire-encoded
    as exactly ``{"__missing__": true}`` (see the section header).
    """
    try:
        _stored_project(project_id)
        records = _versions_store().load_records(project_id)
        base = _find_version_record(project_id, records, request.base_id, "base_id")
        ours = _find_version_record(project_id, records, request.ours_id, "ours_id")
        theirs = _find_version_record(
            project_id, records, request.theirs_id, "theirs_id"
        )
        report = _core_three_way_check(base.project, ours.project, theirs.project)
        return {
            "project_id": project_id,
            "base_id": request.base_id,
            "ours_id": request.ours_id,
            "theirs_id": request.theirs_id,
            **encode_missing(report),
        }
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-44c generation-graph executor (thin; handlers as DATA)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-44c, sole owner this
# wave). Sibling-relative paths under the ``/generation-graph`` prefix
# (the router is mounted at ``/api/v1/game-engine/terraforge``):
#
# - ``POST /generation-graph/execute-plan`` -> executor result
#   ``{status, outputs, executed, skipped_locked, events}`` for an
#   explicit rerun set / plan dict.
# - ``POST /generation-graph/execute-partial`` -> same plus the
#   foundation ``plan`` dump (downstream-only, locks honoured).
#
# Handlers are DATA here, never callables (the executor core's
# ``{kind: callable}`` registry cannot cross HTTP): ``handler_kinds``
# binds each stage kind to a builtin pure kind (``constant`` /
# ``add`` (aliases ``add_dep``/``sum``) / ``concat``) defined in
# ``runtime/service_api.py``; arbitrary Python handlers stay
# in-process only via ``runtime/executor``. Request shapes are the
# ``runtime.service_api`` models verbatim (rule 15); the
# ``GAME_MECHANICS_GENERATION_GRAPH_ENABLED`` gate lives in the
# service (off -> ``FeatureDisabledError`` -> 503 via
# ``_http_error``; unknown handler kind / bad stage / unknown rerun
# id -> typed ``InvalidArgumentError`` -> 400 via ``_http_error``).


@router.post("/generation-graph/execute-plan")
def generation_graph_execute_plan(request: ExecutePlanRequest) -> dict[str, Any]:
    """Execute a rerun plan/set with builtin handlers-as-data."""
    try:
        return _generation_graph_service().execute_plan(
            request.stages,
            request.rerun_stage_ids,
            initial_outputs=request.initial_outputs,
            handler_kinds=request.handler_kinds,
            plan=request.plan,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/generation-graph/execute-partial")
def generation_graph_execute_partial(request: ExecutePartialRequest) -> dict[str, Any]:
    """Plan (foundation) then execute a partial regeneration."""
    try:
        return _generation_graph_service().execute_partial(
            request.stages,
            request.changed_stage_ids,
            locks=request.locks,
            initial_outputs=request.initial_outputs,
            handler_kinds=request.handler_kinds,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-14c civilization mechanics (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-14c, sole owner this
# wave). Sibling-relative paths under the ``/civilization`` prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# this file's kebab segment/action convention exactly (cf.
# ``/generation-graph/build``, ``/dag/bake``):
#
# - ``POST /civilization/emblem/randomize`` -> ``{status, seed, spec,
#   svg_path}`` (deterministic sha256-counter draw for ``seed``).
# - ``POST /civilization/emblem/compose`` -> ``{status, spec,
#   svg_path}`` for an emblem edit spec / as-read EmblemSpec dump.
# - ``POST /civilization/emblem/validate`` -> ``{status, valid,
#   problems}`` (problems are the result; never raises for bad specs).
# - ``POST /civilization/campaign/tick`` -> ``{status, state, events}``
#   for one campaign tick over a plain-dict ArmyState.
# - ``POST /civilization/diplomacy/relation`` -> ``{status, a, b,
#   score, kind}`` (symmetric relation score/band).
# - ``POST /civilization/diplomacy/resolve`` -> ``{status, state,
#   event}`` for one diplomacy action (rejections are events).
#
# Stateless like the generation-graph section: every handler calls ONE
# ``CivilizationMechanicsService`` method, instantiated per call
# through ``_civilization_service`` (the ``_generation_graph_service``
# precedent). Request shapes are the ``two_d.civilization_service``
# models verbatim (rule 15); responses are the service dicts unchanged.
# Flag gate (``GAME_MECHANICS_CIVILIZATION_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid inputs -> typed ``InvalidArgumentError`` -> 400
# via ``_http_error``. Persist the returned ``state`` / ``spec`` and
# pass it back for the next call.


def _civilization_service() -> CivilizationMechanicsService:
    return CivilizationMechanicsService()


@router.post("/civilization/emblem/randomize")
def civilization_randomize_emblem(request: RandomizeEmblemRequest) -> dict[str, Any]:
    """Draw a deterministic random emblem spec (+ composed SVG) from a seed."""
    try:
        return _civilization_service().randomize_emblem(
            request.seed,
            palette=request.palette,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/emblem/compose")
def civilization_compose_emblem_svg(request: ComposeEmblemSvgRequest) -> dict[str, Any]:
    """Compose the deterministic SVG path string for an emblem spec."""
    try:
        return _civilization_service().compose_emblem_svg(
            request.spec,
            palette=request.palette,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/emblem/validate")
def civilization_validate_emblem(request: ValidateEmblemRequest) -> dict[str, Any]:
    """Validate an emblem spec; return problems (empty = valid)."""
    try:
        return _civilization_service().validate_emblem(
            request.spec,
            palette=request.palette,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/campaign/tick")
def civilization_campaign_tick(request: CampaignTickRequest) -> dict[str, Any]:
    """Advance one campaign tick over a plain-dict ArmyState."""
    try:
        return _civilization_service().campaign_tick(
            request.state,
            request.orders,
            request.terrain_costs,
            attacker_advantage=request.attacker_advantage,
            defender_advantage=request.defender_advantage,
            move_points_per_tick=request.move_points_per_tick,
            supply_rate=request.supply_rate,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/diplomacy/relation")
def civilization_diplomacy_relation(
    request: DiplomacyRelationRequest,
) -> dict[str, Any]:
    """Symmetric relation score (and band kind) for a state pair."""
    try:
        return _civilization_service().diplomacy_relation(
            request.a,
            request.b,
            request.relations,
            request.attitudes,
            state=request.state,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/diplomacy/resolve")
def civilization_diplomacy_resolve(request: DiplomacyResolveRequest) -> dict[str, Any]:
    """Resolve one diplomacy action over a plain-dict state."""
    try:
        return _civilization_service().diplomacy_resolve(
            request.state,
            request.action,
            request.actor,
            request.target,
            tick=request.tick,
            war_grievance_threshold=request.war_grievance_threshold,
            cooldown_ticks=request.cooldown_ticks,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-80b pure-core facades (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-80b, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# this file's segment/action convention exactly (cf.
# ``/generation-graph/build``, ``/civilization/emblem/randomize``):
#
# - ``POST /navmesh/build`` / ``POST /navmesh/find-path``
# - ``POST /spatial/build-index`` / ``POST /spatial/build-and-search``
# - ``POST /hydrology-fill/fill-depressions`` /
#   ``POST /hydrology-fill/lake-volume``
# - ``POST /tectonics/assign-plates`` /
#   ``POST /tectonics/classify-boundary``
#
# Stateless like the generation-graph/civilization sections: every
# handler calls ONE facade service method, instantiated per call
# through its ``_..._service`` factory (the
# ``_generation_graph_service`` / ``_civilization_service`` precedent).
# Request shapes are the ``*_service`` models verbatim (rule 15);
# responses are the service dicts unchanged. Per-module flag gates
# (``GAME_MECHANICS_NAVMESH_ENABLED`` /
# ``GAME_MECHANICS_SPATIAL_ENABLED`` /
# ``GAME_MECHANICS_HYDROLOGY_FILL_ENABLED`` /
# ``GAME_MECHANICS_TECTONICS_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) live in the services: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid inputs -> typed ``InvalidArgumentError`` -> 400
# via ``_http_error``. Nothing is persisted between calls -- persist
# returned grids/items/plates and pass them back in.


def _navmesh_service() -> NavmeshMechanicsService:
    return NavmeshMechanicsService()


@router.post("/navmesh/build")
def navmesh_build(request: BuildNavmeshRequest) -> dict[str, Any]:
    """Build a grid navmesh-lite from an elevation grid."""
    try:
        return _navmesh_service().build_navmesh(
            request.elevation,
            request.obstacles,
            slope_max_deg=request.slope_max_deg,
            water_level=request.water_level,
            slope_cost_k=request.slope_cost_k,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/navmesh/find-path")
def navmesh_find_path(request: FindPathRequest) -> dict[str, Any]:
    """Find an A* path on a freshly rebuilt grid navmesh from start to goal."""
    try:
        return _navmesh_service().find_path(
            request.elevation,
            request.start,
            request.goal,
            request.obstacles,
            slope_max_deg=request.slope_max_deg,
            water_level=request.water_level,
            slope_cost_k=request.slope_cost_k,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


def _spatial_service() -> SpatialMechanicsService:
    return SpatialMechanicsService()


@router.post("/spatial/build-index")
def spatial_build_index(request: BuildIndexRequest) -> dict[str, Any]:
    """Build a spatial hash index from item dicts (stateless)."""
    try:
        return _spatial_service().build_index(
            request.items,
            request.cell_size_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/spatial/build-and-search")
def spatial_build_and_search(request: BuildAndSearchRequest) -> dict[str, Any]:
    """Build a spatial hash index from items and run one query."""
    try:
        return _spatial_service().build_and_search(
            request.items,
            request.query,
            request.cell_size_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


def _hydrology_fill_service() -> HydrologyFillMechanicsService:
    return HydrologyFillMechanicsService()


@router.post("/hydrology-fill/fill-depressions")
def hydrology_fill_depressions(request: FillDepressionsRequest) -> dict[str, Any]:
    """Priority-flood fill of an elevation grid's depressions."""
    try:
        return _hydrology_fill_service().fill_depressions(
            request.elev,
            request.epsilon,
            request.cell_size_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/hydrology-fill/lake-volume")
def hydrology_fill_lake_volume(request: LakeVolumeAtLevelRequest) -> dict[str, Any]:
    """Compute lake volume (m^3) under a level over given cells."""
    try:
        return _hydrology_fill_service().lake_volume_at_level(
            request.cells,
            request.elev,
            request.level,
            request.cell_size_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


def _tectonics_service() -> TectonicsMechanicsService:
    return TectonicsMechanicsService()


@router.post("/tectonics/assign-plates")
def tectonics_assign_plates(request: AssignPlatesGridRequest) -> dict[str, Any]:
    """Assign a Voronoi plate-id grid for a width x height cell grid."""
    try:
        return _tectonics_service().assign_plates_grid(
            request.plates,
            request.width,
            request.height,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/tectonics/classify-boundary")
def tectonics_classify_boundary(request: ClassifyBoundaryRequest) -> dict[str, Any]:
    """Classify the boundary between two plates (lite projection)."""
    try:
        return _tectonics_service().classify_boundary(
            request.plate_a,
            request.plate_b,
            request.boundary_point,
            divergent_threshold=request.divergent_threshold,
            dt_myr=request.dt_myr,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-67e project version restore (thin; versioning store does the work)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-67e, sole owner this
# wave). Sibling-relative path under the ``/projects`` prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``):
#
# - ``POST /projects/{project_id}/versions/{version_id}/restore``
#   -> 200 ``{project_id, restored_from_version_id, new_version}``.
#   Semantics (authoritative in ``projects_versioning_store``):
#   restoring overwrites the current project document with the
#   snapshot's project (existing ``ProjectStore.save`` via the
#   versioning store's shared-root projects store) AND appends a
#   NEW version record labelled ``restore:<version_id[:8]>`` with
#   ``parent_id`` = the restored-from id -- history is preserved and
#   the restore is itself versioned (no history destruction; a
#   repeat restore is idempotent on append). This is the backend
#   route the TF-67d ``ProjectVersionsPanel.onRestored`` prop was
#   documented against as never-called; the panel wiring itself is
#   the next UI slice (not faked here).
#
# Gates verbatim from TF-67b: the project is loaded first via
# ``_stored_project`` (``TerraForgeService.get_project``), so the
# ``TERRAFORGE_ENABLED`` flag -> typed 503 and the missing-project
# typed 404 (``details.project_id``) fire before any version lookup;
# an unknown version id -> typed ``InvalidArgumentError`` 400 with
# ``details.field == "version_id"`` (raised by the store helper).
# All errors translate via ``_http_error``; the handler itself only
# loads, delegates to ``ProjectVersioningStore.restore_version``,
# and shapes the three documented response keys.


@router.post("/projects/{project_id}/versions/{version_id}/restore")
def restore_project_version(project_id: str, version_id: str) -> dict[str, Any]:
    """Restore a stored version as the current project (200, versioned)."""
    try:
        _stored_project(project_id)
        result = _versions_store().restore_version(project_id, version_id)
        return {
            "project_id": result["project_id"],
            "restored_from_version_id": result["restored_from_version_id"],
            "new_version": result["new_version"],
        }
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-21g tile serving (thin; bake artifacts read-only)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-21g, sole owner this
# wave). Sibling-relative paths under the terraforge prefix (the router
# is mounted at ``/api/v1/game-engine/terraforge``); contract consumed
# by WALK-INTEG-8:
#
# - ``GET /tiles/{bake_id}/manifest`` -> 200 parsed manifest JSON.
# - ``GET /tiles/{bake_id}/{filename}`` -> 200 file bytes,
#   ``application/octet-stream`` (``.r16`` has no registered MIME type
#   and ``.npy`` is likewise served raw -- documented; manifests carry
#   no content-type field).
#
# Bake layout AS-READ (``terraforge.tiled_bake``): bakes live under
# ``GENERATED_CONTENT/terraforge_bakes/<bake_id>/`` -- the
# ``_resolve_bake_out_dir`` default ``seed<seed>_points<points>`` or a
# caller ``out_dir`` strictly under that root (tests monkeypatch this
# module's ``GENERATED_CONTENT`` global to a tmp root, the
# ``/dag/bake`` seam). ``manifest.json`` sits at the bake root
# (``tiled_bake._MANIFEST_FILENAME``); tile payloads sit at
# ``tiles/<basename>`` (``tiled_bake._TILES_DIRNAME``) while manifest
# ``tiles[].path`` / ``tiles[].r16.path`` are bare basenames (e.g.
# ``tile_000_000.r16``). No shared bakes-root helper exists in
# ``tiled_bake``/service code (checked) -- this section reuses this
# module's ``_BAKE_OUT_SUBDIR`` + ``GENERATED_CONTENT`` global exactly
# as ``_resolve_bake_out_dir`` does; the layout literals below mirror
# the tiled_bake privates named above (private, not imported).
#
# Guards (mirror ``runtime.tile_stream_service._resolve_tile_path``
# semantics: ``resolve()`` first -- collapsing ``..`` and symlink hops
# -- then the resolved path must stay under its base):
# - ``bake_id`` / ``filename`` are basenames only: after ``unquote``
#   (so ``%2F``/``%5C``-encoded traversal is caught whether or not the
#   transport decoded the segment), ``Path(name).name == name`` with
#   no ``/``, ``\``, ``""``, ``"."`` or ``".."`` -- else typed
#   ``InvalidArgumentError`` -> 400 (``field=bake_id`` / ``filename``).
# - The bake dir must resolve strictly under the bakes root, and the
#   tile candidate strictly under the bake dir -- else typed 400.
# Tile lookup precedence (documented): ``tiles/<filename>`` first (the
# real TF-21c bake layout), then ``<bake_id>/<filename>`` (bake-root
# fallback for simple fixtures). Both candidates pass the under-bake
# guard above. Route order matters: ``/manifest`` is registered BEFORE
# ``/{filename}`` so the literal segment ``manifest`` is never treated
# as a filename.
#
# Flag: ``TERRAFORGE_TILED_BAKE`` -- the ``/dag/bake`` producer flag,
# parent-chained ``GAME_ENGINE_ENABLED`` -> ``TERRAFORGE_ENABLED`` ->
# ``TERRAFORGE_TILED_BAKE`` -- checked at handler entry; off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error``. No new flag.
#
# Errors:
# - traversal / bad segment -> ``InvalidArgumentError`` -> 400 via
#   ``_http_error`` (details name the offending ``field``).
# - missing bake dir -> 404 with ``_http_error``-shaped detail
#   ``{error, details{field: "bake_id", bake_id}}`` (no bake-not-found
#   typed kind exists in common_lib; ``ProjectNotFoundError`` is
#   project-specific); bake present but ``manifest.json`` missing ->
#   404 ``field=manifest``; tile file missing -> 404
#   ``field=filename``.
# - ``manifest.json`` unparseable JSON / unreadable -> ``TerraForgeError``
#   -> 500 via ``_http_error`` (corrupt on-disk artifact, not caller
#   input).
# - Manifest parses but ``TileManifestIndex`` construction rejects it
#   (non-dict, ``tiles`` not a list of dicts, ...) -> the foundation
#   ``InvalidArgumentError`` -> 400 via ``_http_error`` (typed kind
#   preserved as-read). Geometry ``None`` (a BakeReport-shaped manifest
#   with no extent/metre geometry) is tolerated by construction --
#   ``world_extent_m`` stays ``None`` per TF-21b -- and the parsed JSON
#   is returned unchanged; the index is validation-only here.

_TILE_MANIFEST_FILENAME = "manifest.json"  # mirrors tiled_bake._MANIFEST_FILENAME
_TILE_TILES_SUBDIR = "tiles"  # mirrors tiled_bake._TILES_DIRNAME


def _require_tiled_bake_enabled() -> None:
    if not TERRAFORGE_TILED_BAKE.is_enabled():
        raise FeatureDisabledError(TERRAFORGE_TILED_BAKE.name)


def _tile_basename(value: str, field: str) -> str:
    """Bare-basename guard for ``bake_id``/``filename`` segments (400)."""
    candidate = unquote(value)
    if (
        not candidate
        or candidate in {".", ".."}
        or "/" in candidate
        or "\\" in candidate
        or Path(candidate).name != candidate
    ):
        raise InvalidArgumentError(
            f"{field} must be a bare basename (no path separators or traversal)",
            field=field,
            details={field: value},
        )
    return candidate


def _resolve_tile_bake_dir(bake_id: str) -> Path:
    """Resolve ``bake_id`` strictly under the bakes root (400 on escape)."""
    name = _tile_basename(bake_id, "bake_id")
    base = (GENERATED_CONTENT / _BAKE_OUT_SUBDIR).resolve()
    resolved = (base / name).resolve()
    if resolved == base or not resolved.is_relative_to(base):
        raise InvalidArgumentError(
            "bake_id must resolve under GENERATED_CONTENT/terraforge_bakes",
            field="bake_id",
            details={"bake_id": bake_id, "base": str(base)},
        )
    return resolved


def _tile_not_found(message: str, field: str, details: dict[str, Any]) -> HTTPException:
    """Structured 404 in the ``_http_error`` detail shape."""
    return HTTPException(
        status_code=404,
        detail={"error": message, "details": {"field": field, **details}},
    )


def _resolve_tile_file_path(bake_dir: Path, filename: str, bake_id: str) -> Path:
    """First existing tile candidate under ``bake_dir`` (tiles/ first).

    Every candidate is resolved and must stay strictly under the bake
    dir before its existence is probed; no candidate -> 404
    ``field=filename``.
    """
    name = _tile_basename(filename, "filename")
    for candidate in (bake_dir / _TILE_TILES_SUBDIR / name, bake_dir / name):
        resolved = candidate.resolve()
        if resolved == bake_dir or not resolved.is_relative_to(bake_dir):
            raise InvalidArgumentError(
                "filename must resolve under the bake directory",
                field="filename",
                details={
                    "filename": filename,
                    "bake_id": bake_id,
                    "bake_dir": str(bake_dir),
                },
            )
        if resolved.is_file():
            return resolved
    raise _tile_not_found(
        f"bake {bake_id!r} has no file {name!r}",
        "filename",
        {"bake_id": bake_id, "filename": name},
    )


@router.get("/tiles/{bake_id}/manifest")
def get_bake_tile_manifest(bake_id: str) -> dict[str, Any]:
    """Return the parsed bake manifest JSON for one bake directory."""
    try:
        _require_tiled_bake_enabled()
        bake_dir = _resolve_tile_bake_dir(bake_id)
        if not bake_dir.is_dir():
            raise _tile_not_found(
                f"terraforge bake {bake_id!r} not found",
                "bake_id",
                {"bake_id": bake_id},
            )
        manifest_path = bake_dir / _TILE_MANIFEST_FILENAME
        if not manifest_path.is_file():
            raise _tile_not_found(
                f"bake {bake_id!r} has no manifest.json",
                "manifest",
                {"bake_id": bake_id, "manifest": str(manifest_path)},
            )
        try:
            parsed = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise TerraForgeError(
                f"bake manifest for {bake_id!r} is unreadable or invalid JSON: {exc}",
                details={
                    "field": "manifest",
                    "bake_id": bake_id,
                    "manifest": str(manifest_path),
                    "error": type(exc).__name__,
                },
            ) from exc
        # Validation only (geometry None tolerated, TF-21b): the index
        # is discarded and the parsed manifest is returned unchanged.
        TileManifestIndex(parsed)
        return parsed
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/tiles/{bake_id}/{filename}")
def get_bake_tile_file(bake_id: str, filename: str) -> FileResponse:
    """Return one bake tile file's bytes (application/octet-stream)."""
    try:
        _require_tiled_bake_enabled()
        bake_dir = _resolve_tile_bake_dir(bake_id)
        if not bake_dir.is_dir():
            raise _tile_not_found(
                f"terraforge bake {bake_id!r} not found",
                "bake_id",
                {"bake_id": bake_id},
            )
        path = _resolve_tile_file_path(bake_dir, filename, bake_id)
        return FileResponse(
            path,
            media_type="application/octet-stream",
            filename=path.name,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-21i bake listing (thin; bake artifacts read-only)
# ----------------------------------------------------------------------
#
# Additive section directly after the TF-21g tile-serving section (TF-21i,
# sole owner this wave). Sibling-relative path under the terraforge
# prefix (the router is mounted at ``/api/v1/game-engine/terraforge``):
#
# - ``GET /tiles`` -> ``{bakes: [{bake_id, complete, tile_count,
#   present_count, world_hash, manifest_ok, error}]}`` scanning the
#   bakes root (``GENERATED_CONTENT/terraforge_bakes``, this module's
#   ``GENERATED_CONTENT`` global + ``_BAKE_OUT_SUBDIR`` exactly as
#   TF-21g ``_resolve_tile_bake_dir`` does; tests monkeypatch the
#   global to a tmp root).
#
# Entries are directory names from a scandir of the bakes root, sorted
# by ``bake_id`` -- there is no user-supplied id parameter on this
# listing route, so no traversal input reaches a path join here.
# Non-directories in the root are ignored, and a symlinked directory
# resolving outside the bakes root is ignored (never followed out).
# A missing bakes root is NOT an error: 200 ``{bakes: []}``.
#
# Per-bake summary is derived AS-READ from ``manifest.json``'s
# ``tiles`` list (the top-level ``tile_count``/``completed_count``
# scalars are deliberately not trusted -- counts come from the tiles):
# - ``tile_count`` = ``len(tiles)``; ``present_count`` = tiles whose
#   ``state`` is ``complete`` or ``resume-skipped`` (present/completed).
# - ``complete`` = manifest parses AND ``tiles`` is non-empty AND
#   every tile's ``state`` is ``complete``/``resume-skipped``.
# - ``world_hash`` = the manifest's ``world_hash`` string, else
#   ``None`` (key always present, null when unavailable).
#
# A single corrupt bake NEVER fails the whole listing: a missing
# manifest, unreadable/invalid-JSON manifest, or a parsed manifest
# whose shape is not a dict with a ``tiles`` list yields one entry
# with ``manifest_ok=False``, zero counts, ``complete=False``,
# ``world_hash=None`` and ``error`` naming the failure kind:
# ``"missing"`` (no ``manifest.json``), the exception class name
# (``"JSONDecodeError"`` for invalid JSON, ``"OSError"`` /
# ``"UnicodeDecodeError"`` for unreadable bytes), or
# ``"invalid_shape"`` (parsed JSON is not a manifest-shaped dict).
# ``manifest_ok=True`` entries carry ``error=None``.
#
# Flag: ``TERRAFORGE_TILED_BAKE`` via TF-21g ``_require_tiled_bake_enabled``
# at handler entry; off -> ``FeatureDisabledError`` -> 503 via
# ``_http_error``. No new flag. Route order vs TF-21g is immaterial:
# ``/tiles`` matches one fewer segment than ``/tiles/{bake_id}/...``.


def _tile_bake_summary(bake_id: str, bake_dir: Path) -> dict[str, Any]:
    """Manifest summary for one scanned bake dir (never raises)."""
    entry: dict[str, Any] = {
        "bake_id": bake_id,
        "complete": False,
        "tile_count": 0,
        "present_count": 0,
        "world_hash": None,
        "manifest_ok": False,
        "error": None,
    }
    manifest_path = bake_dir / _TILE_MANIFEST_FILENAME
    if not manifest_path.is_file():
        entry["error"] = "missing"
        return entry
    try:
        parsed = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        entry["error"] = type(exc).__name__
        return entry
    tiles = parsed.get("tiles") if isinstance(parsed, dict) else None
    if not isinstance(tiles, list):
        entry["error"] = "invalid_shape"
        return entry
    present = [
        tile
        for tile in tiles
        if isinstance(tile, dict)
        and tile.get("state") in ("complete", "resume-skipped")
    ]
    entry["tile_count"] = len(tiles)
    entry["present_count"] = len(present)
    entry["complete"] = bool(tiles) and len(present) == len(tiles)
    world_hash = parsed.get("world_hash")
    entry["world_hash"] = world_hash if isinstance(world_hash, str) else None
    entry["manifest_ok"] = True
    return entry


@router.get("/tiles")
def list_bake_tiles() -> dict[str, Any]:
    """List bake ids with manifest summaries under the terraforge bakes root."""
    try:
        _require_tiled_bake_enabled()
        base = (GENERATED_CONTENT / _BAKE_OUT_SUBDIR).resolve()
        if not base.is_dir():
            return {"bakes": []}
        bakes: list[dict[str, Any]] = []
        for scandir_entry in sorted(base.iterdir(), key=lambda p: p.name):
            # Dir names only (no user-supplied id on this route); a
            # symlink resolving outside the bakes root is ignored.
            if not scandir_entry.is_dir():
                continue
            resolved = scandir_entry.resolve()
            if resolved == base or not resolved.is_relative_to(base):
                continue
            bakes.append(_tile_bake_summary(scandir_entry.name, resolved))
        return {"bakes": bakes}
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-19h voxel mesh facade (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-19h, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# this file's segment/action convention exactly (cf.
# ``/generation-graph/build``, ``/civilization/emblem/randomize``,
# ``/navmesh/build``):
#
# - ``POST /voxel/extract-mesh`` -> ``{status, vertices, triangles,
#   stats}`` meshing a nested-list SDF (shape ``(ny, nx, nz)``)
# - ``POST /voxel/mesh-obj`` -> ``{status, obj, counts}`` OBJ text
#   export (``counts`` = ``{v, vn, f}`` parsed from the emitted text;
#   ``include_normals`` adds smooth ``vn`` lines)
# - ``POST /voxel/mesh-stl`` -> ``{status, stl_base64, size_bytes,
#   triangles, triangle_count}``: binary STL cannot cross JSON as raw
#   bytes, so the bytes travel base64-encoded (the documented
#   transport in ``voxel.mesh_service``); decoding yields exactly
#   ``84 + 50 * triangles`` bytes. JSON passthrough is intentional --
#   no ``FileResponse`` (the service returns no file).
#
# Stateless like the generation-graph/civilization sections: every
# handler calls ONE ``VoxelMeshService`` method (TF-19d facade),
# instantiated per call through ``_voxel_mesh_service`` (the
# ``_generation_graph_service`` / ``_civilization_service`` precedent).
# Request shapes are the ``voxel.mesh_service`` ``*_Req`` models
# verbatim (rule 15); responses are the service dicts unchanged. Flag
# gate (``GAME_MECHANICS_VOXEL_MESH_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid sdf/dims/cell_size/origin -> typed
# ``InvalidArgumentError`` -> 400 via ``_http_error``. Nothing is
# persisted between calls.


def _voxel_mesh_service() -> VoxelMeshService:
    return VoxelMeshService()


@router.post("/voxel/extract-mesh")
def voxel_extract_mesh(request: VoxelExtractMeshRequest) -> dict[str, Any]:
    """Extract a triangle mesh from a nested-list SDF grid."""
    try:
        return _voxel_mesh_service().voxel_extract_mesh(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.origin,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/mesh-obj")
def voxel_mesh_obj(request: VoxelMeshObjRequest) -> dict[str, Any]:
    """Extract a mesh from a nested-list SDF and export it as OBJ text."""
    try:
        return _voxel_mesh_service().voxel_mesh_obj(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.origin,
            include_normals=request.include_normals,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/mesh-stl")
def voxel_mesh_stl(request: VoxelMeshStlRequest) -> dict[str, Any]:
    """Extract a mesh from a nested-list SDF and export binary STL as base64."""
    try:
        return _voxel_mesh_service().voxel_mesh_stl(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.origin,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-14f civilization store (thin; file-backed campaign/diplomacy)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-14f, sole owner this
# wave). Sibling-relative kebab paths under the ``/civilization/store``
# prefix (the router is mounted at ``/api/v1/game-engine/terraforge``),
# matching the TF-14c civilization section's segment/action convention
# exactly (cf. ``/civilization/campaign/tick``,
# ``/civilization/diplomacy/resolve``):
#
# - ``POST /civilization/store/save-campaign`` -> ``{status, state}``
# - ``POST /civilization/store/load-campaign`` -> ``{status, state}``
# - ``POST /civilization/store/save-diplomacy`` -> ``{status, state}``
# - ``POST /civilization/store/load-diplomacy`` -> ``{status, state}``
# - ``POST /civilization/store/snapshot`` -> ``{status, campaign,
#   diplomacy}``
# - ``POST /civilization/store/delete`` -> ``{status,
#   campaign_removed, diplomacy_removed}``
#
# Unlike TF-14c these handlers are NOT stateless round-trip-only: the
# TF-14e ``CivilizationMechanicsService`` store methods delegate to
# ``civilization_store.CivilizationStore`` (atomic temp-file + rename
# writes under ``root_dir``). Thin like TF-14c: every handler calls ONE
# service method, instantiated per call through
# ``_civilization_service`` (the TF-14c precedent, reused here — no new
# factory). Request shapes are the ``two_d.civilization_service``
# ``*_Req`` models verbatim (rule 15), including the ``root_dir``
# pass-through: omitted, the store default
# (``GENERATED_CONTENT/terraforge_civ``) applies; callers/tests pass a
# tmp root. Responses are the service dicts unchanged.
#
# Load semantics (as-read in the TF-14e service, preserved here):
# ``load-campaign`` / ``load-diplomacy`` on a world that was never saved
# return 200 with ``state: null`` (missing is not corrupt — no 404);
# likewise ``snapshot`` reports a never-saved side as ``null``. A stored
# file that exists but is corrupt raises typed in the service.
#
# Flag gate (``GAME_MECHANICS_CIVILIZATION_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (the F2-fixed
# envelope preserves ``detail`` live, so ``details.flag`` naming
# ``GAME_MECHANICS_CIVILIZATION_ENABLED`` reaches the caller); invalid
# inputs — including a traversal ``world_id`` rejected by the store's
# grammar — -> typed ``InvalidArgumentError`` -> 400 via
# ``_http_error`` (``details.field == "world_id"``). ``delete`` is
# idempotent in the service: a missing world is success-noop with
# per-file ``*_removed: false`` booleans, never an error.


@router.post("/civilization/store/save-campaign")
def civilization_store_save_campaign(request: SaveCampaignRequest) -> dict[str, Any]:
    """Persist a campaign (ArmyState) dict for ``world_id`` via the store."""
    try:
        return _civilization_service().save_campaign(
            request.world_id,
            request.state,
            request.root_dir,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/store/load-campaign")
def civilization_store_load_campaign(request: LoadCampaignRequest) -> dict[str, Any]:
    """Load the stored campaign dict (200 ``state: null`` when never saved)."""
    try:
        return _civilization_service().load_campaign(
            request.world_id,
            request.root_dir,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/store/save-diplomacy")
def civilization_store_save_diplomacy(request: SaveDiplomacyRequest) -> dict[str, Any]:
    """Persist a diplomacy state dict for ``world_id`` via the store."""
    try:
        return _civilization_service().save_diplomacy(
            request.world_id,
            request.state,
            request.root_dir,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/store/load-diplomacy")
def civilization_store_load_diplomacy(request: LoadDiplomacyRequest) -> dict[str, Any]:
    """Load the stored diplomacy dict (200 ``state: null`` when never saved)."""
    try:
        return _civilization_service().load_diplomacy(
            request.world_id,
            request.root_dir,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/store/snapshot")
def civilization_store_snapshot(request: CivSnapshotRequest) -> dict[str, Any]:
    """Combined store read for ``world_id``: campaign + diplomacy sides."""
    try:
        return _civilization_service().civ_snapshot(
            request.world_id,
            request.root_dir,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/civilization/store/delete")
def civilization_store_delete(request: CivDeleteRequest) -> dict[str, Any]:
    """Remove stored campaign + diplomacy files for ``world_id`` (idempotent)."""
    try:
        return _civilization_service().civ_delete(
            request.world_id,
            request.root_dir,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-80f navmesh journeys facade (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-80f, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# this file's multiword-segment convention exactly (cf.
# ``/hydrology-fill/fill-depressions``, ``/generation-graph/build``):
#
# - ``POST /navmesh-journeys/from-path`` -> ``journey_from_path``
#   result ``{status: "ok", legs, totals, total_distance_m,
#   total_duration_h, total_elevation_gain_m}`` (legs grouped by
#   maximal straight direction runs over ``path_cells``).
# - ``POST /navmesh-journeys/route`` -> ``route_journey`` result
#   verbatim ``{journey, raw_path_length, status, reason,
#   smoothed_waypoints, start, goal, grouping}``. As-read service
#   semantics: an unreachable route is a NORMAL 200 result with
#   ``status="unreachable"``, ``journey: null`` and the foundation
#   ``reason`` (e.g. ``"region_mismatch"``) preserved -- never an
#   exception / HTTP error code.
#
# Stateless like the TF-80b sections: every handler calls ONE
# ``NavmeshJourneysMechanicsService`` method (TF-80e facade),
# instantiated per call through ``_navmesh_journeys_service`` (the
# ``_navmesh_service`` / ``_generation_graph_service`` precedent).
# Request shapes are the ``networks.navmesh_journeys_service``
# ``*_Req`` models verbatim (rule 15); responses are the service
# dicts unchanged. The ``navmesh`` input is a ``build_navmesh``
# service dict as returned by ``POST /navmesh/build`` (persist it and
# pass it back in -- nothing is retained between calls). Flag gate
# (``GAME_MECHANICS_NAVMESH_JOURNEYS_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); malformed navmesh/path/start/goal/params -> typed
# ``InvalidArgumentError`` -> 400 via ``_http_error``.


def _navmesh_journeys_service() -> NavmeshJourneysMechanicsService:
    return NavmeshJourneysMechanicsService()


@router.post("/navmesh-journeys/from-path")
def navmesh_journey_from_path(
    request: NavmeshJourneyFromPathRequest,
) -> dict[str, Any]:
    """Build journey legs from a grid cell path by direction runs."""
    try:
        return _navmesh_journeys_service().journey_from_path(
            request.navmesh,
            request.path_cells,
            cell_size_m=request.cell_size_m,
            base_speed_mps=request.base_speed_mps,
            elev_grid=request.elev_grid,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/navmesh-journeys/route")
def navmesh_route_journey(request: NavmeshRouteJourneyRequest) -> dict[str, Any]:
    """Route start to goal over a navmesh and build journey legs (unreachable is 200 with journey null)."""
    try:
        return _navmesh_journeys_service().route_journey(
            request.navmesh,
            request.start,
            request.goal,
            cell_size_m=request.cell_size_m,
            base_speed_mps=request.base_speed_mps,
            elev_grid=request.elev_grid,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-19i voxel octree facade (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-19i, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# the TF-19h voxel section's segment/action convention exactly
# (``/voxel/extract-mesh``, ``/voxel/mesh-obj``, ``/voxel/mesh-stl``):
#
# - ``POST /voxel/octree-mesh`` -> ``{status, vertices, triangles,
#   stats}`` extracting a mesh over octree surface leaves only from a
#   nested-list SDF (shape ``(ny, nx, nz)``); ``max_depth`` (required)
#   and ``epsilon_m`` shape the tree the service builds internally,
#   ``halo`` is forwarded to ``octree_meshing.extract_mesh_octree``.
# - ``POST /voxel/octree-stats`` -> ``{status, stats,
#   compression_stats, surface_leaf_count, surface_leaf_bounds_count,
#   surface_leaf_bounds, dense_voxels}`` compression stats for
#   an octree built over the same SDF contract.
#
# Stateless like the TF-19h voxel section: every handler calls ONE
# ``VoxelMeshService`` method (TF-19g facade — ``octree_extract_mesh``
# / ``octree_stats``), instantiated per call through the existing
# ``_voxel_mesh_service`` factory (no new factory). Request shapes are
# the ``voxel.mesh_service`` ``VoxelOctreeMeshRequest`` /
# ``VoxelOctreeStatsRequest`` models verbatim (rule 15); responses are
# the service dicts unchanged. There is no ``origin`` parameter (only
# ``z_min_m`` placement). Flag gate
# (``GAME_MECHANICS_VOXEL_MESH_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid sdf/dims/cell_size/max_depth/epsilon_m/halo ->
# typed ``InvalidArgumentError`` -> 400 via ``_http_error``. Nothing is
# persisted between calls.


@router.post("/voxel/octree-mesh")
def voxel_octree_mesh(request: VoxelOctreeMeshRequest) -> dict[str, Any]:
    """Extract a mesh over octree surface leaves from a nested-list SDF grid."""
    try:
        return _voxel_mesh_service().octree_extract_mesh(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.max_depth,
            request.epsilon_m,
            request.halo,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/octree-stats")
def voxel_octree_stats(request: VoxelOctreeStatsRequest) -> dict[str, Any]:
    """Compression stats for an octree built over a nested-list SDF grid."""
    try:
        return _voxel_mesh_service().octree_stats(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.max_depth,
            request.epsilon_m,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-02k snowpack facade (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-02k, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# this file's segment/action convention exactly (cf.
# ``/hydrology-fill/fill-depressions``,
# ``/hydrology-fill/lake-volume``, ``/tectonics/assign-plates``,
# ``/voxel/octree-mesh`` — multiword actions are kebab-cased):
#
# - ``POST /snowpack/accumulate`` -> ``{status, snow_mm, rainfall_mm,
#   snowfall_mm}`` partitioning one step's 0..100 precip-index grid
#   into snowfall/rainfall SWE mm by temperature (plus any existing
#   pack).
# - ``POST /snowpack/melt-step`` -> ``{status, snow_after, melt_mm,
#   runoff_mm}`` degree-day melt of a snowpack grid for one step
#   (``runoff_mm == melt_mm``, same-step release).
# - ``POST /snowpack/simulate-season`` -> ``{status, final_snow,
#   peak_snow, total_melt, total_runoff, monthly_peak}`` a whole
#   season of accumulate-then-melt steps over paired per-step grids.
#
# Stateless like the TF-19h/TF-19i voxel sections: every handler calls
# ONE ``SnowpackMechanicsService`` method (TF-02h facade —
# ``snow_accumulate`` / ``snow_melt_step`` / ``snow_simulate_season``),
# instantiated per call through ``_snowpack_service`` (the
# ``_voxel_mesh_service`` / ``_tectonics_service`` precedent). Request
# shapes are the ``two_d.snowpack_service`` ``*_Req`` models verbatim
# (rule 15); responses are the service dicts unchanged. Flag gate
# (``GAME_MECHANICS_SNOWPACK_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid grids/shapes/params -> typed
# ``InvalidArgumentError`` -> 400 via ``_http_error``. Nothing is
# persisted between calls — persist a returned ``snow_mm`` /
# ``final_snow`` grid and pass it back in to continue a pack.


def _snowpack_service() -> SnowpackMechanicsService:
    return SnowpackMechanicsService()


@router.post("/snowpack/accumulate")
def snowpack_accumulate(request: SnowAccumulateRequest) -> dict[str, Any]:
    """Partition one step's precip-index grid into snowfall/rainfall SWE mm."""
    try:
        return _snowpack_service().snow_accumulate(
            request.precip_idx,
            request.temp_c,
            precip_index_to_mm=request.precip_index_to_mm,
            snow_temp_threshold_c=request.snow_temp_threshold_c,
            rain_temp_threshold_c=request.rain_temp_threshold_c,
            existing_snow_mm=request.existing_snow_mm,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/snowpack/melt-step")
def snowpack_melt_step(request: SnowMeltStepRequest) -> dict[str, Any]:
    """Degree-day melt of a snowpack grid for one step."""
    try:
        return _snowpack_service().snow_melt_step(
            request.snow_mm,
            request.temp_c,
            degree_day_factor_mm_per_deg_day=request.degree_day_factor_mm_per_deg_day,
            dt_days=request.dt_days,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/snowpack/simulate-season")
def snowpack_simulate_season(request: SnowSimulateSeasonRequest) -> dict[str, Any]:
    """Run a whole season of accumulate-then-melt steps."""
    try:
        return _snowpack_service().snow_simulate_season(
            request.precip_series,
            request.temp_series,
            request.params,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-21p tile-stream facade methods (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-21p, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# this file's segment/action convention exactly (cf.
# ``/generation-graph/build``, ``/snowpack/accumulate``,
# ``/tiles/{bake_id}/manifest``):
#
# - ``POST /tiles/coverage`` -> ``{status, tiles_needed,
#   tiles_present, missing, viewport, tile_px, extent}`` coverage of a
#   half-open world-metre viewport rect against a tiled-bake manifest.
# - ``POST /tiles/sample-height`` -> ``{status, height_m, tile,
#   reason}`` height at one world point, decoded from the owning
#   tile's R16 payload read under the request's ``base_dir``.
# - ``POST /tiles/list`` -> ``{status, tiles, tile_px, extent}``
#   manifest tile entries (state + presence) in row-major order.
#
# ROUTE-RESOLUTION DECISION (verified, TF-21p): these literal POST
# routes stay under ``/tiles/*`` -- they are NOT nested under a
# ``/tile-stream/*`` segment -- because they cannot collide with the
# TF-21g param routes. ``GET /tiles/{bake_id}/manifest`` and ``GET
# /tiles/{bake_id}/{filename}`` are THREE segments after the terraforge
# prefix (``tiles`` + bake_id + leaf) and GET-only; the routes above
# are TWO segments (``tiles`` + literal action) and POST-only. Arity
# and method both differ, so Starlette never captures ``coverage`` /
# ``list`` / ``sample-height`` as a ``bake_id`` regardless of
# registration order (this section at END therefore does not shadow
# TF-21g, and TF-21g does not shadow it). Pinned by
# ``test_tile_stream_routes.py::test_tiles_action_routes_not_captured_as_bake_id``
# (POST actions return facade dicts, while the 3-segment GET form
# still resolves ``bake_id`` via the TF-21g handler).
#
# Stateless like the TF-44/TF-19h sections: every handler calls ONE
# ``TileStreamMechanicsService`` method (TF-21d facade), instantiated
# per call through ``_tile_stream_service`` (the
# ``_generation_graph_service`` / ``_voxel_mesh_service`` precedent).
# Request shapes are the ``runtime.tile_stream_service`` ``*_Req``
# models verbatim (rule 15); responses are the service dicts
# unchanged. The manifest is a plain dict in (the
# ``terraforge.tiled-bake/v1`` global manifest shape) -- persist the
# dict returned by ``GET /tiles/{bake_id}/manifest`` and pass it back
# in; nothing is retained between calls.
#
# ``base_dir`` (sample-height only) is carried on
# ``TileSampleHeightRequest`` and passed through verbatim: tile
# payloads resolve under it service-side, where the traversal guard
# lives (``runtime.tile_stream_service._resolve_tile_path`` -- a tile
# path escaping ``base_dir`` raises typed ``InvalidArgumentError``
# BEFORE any byte is read). This router adds no path handling of its
# own for these routes, so the TF-21g ``GENERATED_CONTENT`` bakes-root
# seam does not apply here; callers pass the bake's ``tiles/``
# directory (real manifest paths are basenames) as ``base_dir``.
#
# Flag gate (``GAME_MECHANICS_TILE_STREAM_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid manifest/viewport/point/height_params/base_dir
# (incl. the traversal escape above) -> typed ``InvalidArgumentError``
# -> 400 via ``_http_error`` (``details.field`` names the offender).


def _tile_stream_service() -> TileStreamMechanicsService:
    return TileStreamMechanicsService()


@router.post("/tiles/coverage")
def tile_coverage(request: TileCoverageRequest) -> dict[str, Any]:
    """Viewport coverage of a tiled-bake manifest (needed vs present tiles)."""
    try:
        return _tile_stream_service().tile_coverage(
            request.manifest,
            request.viewport,
            world_extent_m=request.world_extent_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/tiles/sample-height")
def tile_sample_height(request: TileSampleHeightRequest) -> dict[str, Any]:
    """Height in metres at one world point from the owning R16 tile."""
    try:
        return _tile_stream_service().tile_sample_height(
            request.manifest,
            request.base_dir,
            request.x_m,
            request.y_m,
            request.height_params,
            world_extent_m=request.world_extent_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/tiles/list")
def tile_list(request: TileListRequest) -> dict[str, Any]:
    """List a tiled-bake manifest's tiles with state and presence."""
    try:
        return _tile_stream_service().tile_list(
            request.manifest,
            world_extent_m=request.world_extent_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-68j tectonics drift facade methods (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-68j, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# the TF-80b tectonics segment convention exactly
# (``/tectonics/assign-plates``, ``/tectonics/classify-boundary``):
#
# - ``POST /tectonics/advance`` -> ``{status, plates_after, history,
#   final_grid, cumulative_uplift_grid}`` advancing lite planar plates
#   ``ticks`` drift ticks (TF-68g pure core via the TF-68i facade).
# - ``POST /tectonics/elevation-after`` -> ``{status, elevation}``
#   raw elementwise ``base_elev + cumulative_uplift`` (no clamp).
#
# Stateless like the TF-80b tectonics section: every handler calls ONE
# ``TectonicsMechanicsService`` method (TF-68i facade), instantiated
# per call through the EXISTING ``_tectonics_service`` factory defined
# in the TF-80b section above (no new factory). Request shapes are
# the ``tectonics_service`` ``AdvanceTectonicsRequest`` /
# ``ElevationAfterRequest`` models verbatim (rule 15); responses are
# the service dicts unchanged. Flag gate
# (``GAME_MECHANICS_TECTONICS_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid plates/ticks/dt/grid/shapes -> typed
# ``InvalidArgumentError`` -> 400 via ``_http_error``
# (``details.field`` names the offender, e.g. ``ticks``). Nothing is
# persisted between calls -- persist a returned
# ``cumulative_uplift_grid`` and pass it back in as
# ``cumulative_uplift`` to ``/tectonics/elevation-after``.


@router.post("/tectonics/advance")
def tectonics_advance(request: AdvanceTectonicsRequest) -> dict[str, Any]:
    """Advance lite planar plates by drift ticks, accumulating uplift."""
    try:
        return _tectonics_service().advance_tectonics(
            request.plates,
            request.ticks,
            request.dt_myr_per_tick,
            request.grid_w,
            request.grid_h,
            uplift_scale=request.uplift_scale,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/tectonics/elevation-after")
def tectonics_elevation_after(request: ElevationAfterRequest) -> dict[str, Any]:
    """Apply cumulative uplift to a base elevation grid (raw elementwise sum)."""
    try:
        return _tectonics_service().elevation_after(
            request.base_elev,
            request.cumulative_uplift,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-12g journeys mechanics facade (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-12g, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# the TF-80f navmesh-journeys segment convention exactly (plural
# segment ``journeys`` per the service/module naming as-read:
# ``JourneysMechanicsService`` / ``networks/journeys_service.py``):
#
# - ``POST /journeys/build`` -> ``build_journey`` result
#   ``{status: "ok" | "unreachable", journey, summary}``. As-read
#   service semantics: an unreachable goal is a NORMAL 200 result
#   with ``status="unreachable"`` and ``journey``/``summary`` null
#   (mirrors the pure foundation's ``None`` return) -- never an
#   exception / HTTP error code.
# - ``POST /journeys/summarize`` -> ``summarize_journey`` result
#   ``{status: "ok", leg_count, mode_switches, longest_leg_mode,
#   total_duration_h}`` over a ``Journey.to_dict()``-shaped dict.
#
# Stateless like the TF-80b/TF-80f sections: every handler calls ONE
# ``JourneysMechanicsService`` method (TF-12f facade), instantiated
# per call through ``_journeys_service`` (the ``_navmesh_service`` /
# ``_navmesh_journeys_service`` precedent). Request shapes are the
# ``networks.journeys_service`` ``BuildJourneyRequest`` /
# ``SummarizeJourneyRequest`` models verbatim (rule 15); responses are
# the service dicts unchanged. Flag gate
# (``GAME_MECHANICS_JOURNEYS_ENABLED``, parent-chained to
# ``GAME_ENGINE_ENABLED``) lives in the service: off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); unknown node ids / malformed graph or journey -> typed
# ``InvalidArgumentError`` -> 400 via ``_http_error``
# (``details.field`` names the offender, e.g. ``start_id``,
# ``graph_nodes``, ``journey``). Nothing is persisted between
# calls -- persist a returned ``journey`` dict and pass it back in
# to ``/journeys/summarize``.


def _journeys_service() -> JourneysMechanicsService:
    return JourneysMechanicsService()


@router.post("/journeys/build")
def journeys_build(request: BuildJourneyRequest) -> dict[str, Any]:
    """Build a typed modal journey (grouped same-mode legs) from start to goal over a travel graph (unreachable is 200 with journey null)."""
    try:
        return _journeys_service().build_journey(
            request.graph_nodes,
            request.edges,
            request.start_id,
            request.goal_id,
            mode_weights=request.mode_weights,
            hours_per_cost=request.hours_per_cost,
            world_size_m=request.world_size_m,
            interchanges=request.interchanges,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/journeys/summarize")
def journeys_summarize(request: SummarizeJourneyRequest) -> dict[str, Any]:
    """Summarize a journey dict in Journey.to_dict() shape (leg count, mode switches, longest leg)."""
    try:
        return _journeys_service().summarize_journey(
            request.journey,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# L2-ROUTES-09 networks junction geometry facade (thin; stateless)
# ----------------------------------------------------------------------
#
# Additive section beside the TF-12g journeys rows above (L2-ROUTES-09,
# sole owner this wave). Sibling-relative kebab path under the
# terraforge prefix (the router is mounted at
# ``/api/v1/game-engine/terraforge``), matching this file's
# segment/action convention exactly (plural segment ``networks`` per
# the service/module naming as-read:
# ``NetworksMechanicsService`` / ``networks/service_api.py``):
#
# - ``POST /networks/junction-geometry`` -> ``junction_geometry_report``
#   result ``{status: "ok", junctions, node_assessments, warnings,
#   switchbacks, counts}`` classifying travel-graph junctions into
#   renderable records (EXP-P2-43 service + EXP-NET-04 foundation).
#
# Stateless like the TF-12g journeys section: the handler calls ONE
# ``NetworksMechanicsService`` method, instantiated per call through
# ``_networks_service`` (the ``_journeys_service`` /
# ``_navmesh_journeys_service`` precedent). The service defines no
# ``__init__`` and assigns no instance state (the ``_run`` logging
# helper is static), so no singleton is needed -- the graph dict is
# threaded by the caller between POSTs and nothing is retained.
# Request shape is the ``networks.service_api``
# ``JunctionGeometryRequest`` model verbatim (rule 15); the response
# is the service dict unchanged. Flag gate (``GAME_ENGINE_ENABLED``,
# checked by the service's ``_require_enabled`` at method entry) lives
# in the service: off -> ``FeatureDisabledError`` -> 503 via
# ``_http_error`` (details carry ``flag``); dangling edges / duplicate
# node ids / invalid explicit kinds -> typed ``InvalidArgumentError``
# -> 400 via ``_http_error`` (``details.field`` names the offender).


def _networks_service() -> NetworksMechanicsService:
    return NetworksMechanicsService()


@router.post("/networks/junction-geometry")
def networks_junction_geometry(request: JunctionGeometryRequest) -> dict[str, Any]:
    """Classify travel-graph junctions into renderable records (EXP-NET-04)."""
    try:
        return _networks_service().junction_geometry_report(
            request.graph,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-19n voxel sculpt facade (thin; stateless dict-in/dict-out)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-19n, sole owner this
# wave). Sibling-relative kebab paths under the terraforge prefix (the
# router is mounted at ``/api/v1/game-engine/terraforge``), matching
# the TF-19h voxel section's segment/action convention exactly
# (``/voxel/extract-mesh``, ``/voxel/mesh-obj``, ``/voxel/mesh-stl``;
# cf. TF-19i ``/voxel/octree-mesh``):
#
# - ``POST /voxel/sculpt-raise`` -> ``{status, sdf, dims,
#   cell_size_m, z_min_m}`` grow-solid brush (``sdf -= strength_m *
#   falloff``; centre voxel decreases by exactly ``strength_m``).
# - ``POST /voxel/sculpt-lower`` -> same transport dict, the exact
#   inverse carve brush (``sdf += strength_m * falloff``).
# - ``POST /voxel/sculpt-smooth`` -> same transport dict, brushed
#   voxels replaced by their falloff-weighted neighbourhood mean
#   (``iterations`` Jacobi passes; 0 is a no-op copy).
# - ``POST /voxel/sculpt-flatten`` -> same transport dict, brushed
#   voxels lerped toward ``target_sdf`` (centre becomes exactly
#   ``target_sdf``).
#
# Stateless like the TF-19h voxel section: every handler calls ONE
# ``VoxelSculptService`` method (TF-19m facade over the TF-19l pure
# brushes in ``voxel/sculpt.py``), instantiated per call through
# ``_voxel_sculpt_service`` (the ``_voxel_mesh_service`` precedent).
# Request shapes are the ``voxel.sculpt_service`` ``*_Request`` models
# verbatim (rule 15); responses are the service dicts unchanged
# (``sdf`` travels as the nested-list ``grid.sdf.tolist()`` transport,
# ready to feed straight back in). There is no ``origin`` parameter
# (only ``z_min_m`` placement; centres are absolute world points).
# Flag gate reuses ``GAME_MECHANICS_VOXEL_MESH_ENABLED``
# (parent-chained to ``GAME_ENGINE_ENABLED``; the sculpt facade mints
# no flag of its own -- TF-19g/TF-19m precedent): off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid sdf/dims/cell_size/center/radius_m/strength_m/
# target_sdf/iterations -> typed ``InvalidArgumentError`` -> 400 via
# ``_http_error`` (``details.field`` names the offender). Nothing is
# persisted between calls.


def _voxel_sculpt_service() -> VoxelSculptService:
    return VoxelSculptService()


@router.post("/voxel/sculpt-raise")
def voxel_sculpt_raise(request: VoxelSculptRaiseRequest) -> dict[str, Any]:
    """Grow solid outward with a voxel sculpt-raise brush over a nested-list SDF."""
    try:
        return _voxel_sculpt_service().sculpt_raise(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.center,
            request.radius_m,
            request.strength_m,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/sculpt-lower")
def voxel_sculpt_lower(request: VoxelSculptLowerRequest) -> dict[str, Any]:
    """Carve solid inward with a voxel sculpt-lower brush over a nested-list SDF."""
    try:
        return _voxel_sculpt_service().sculpt_lower(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.center,
            request.radius_m,
            request.strength_m,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/sculpt-smooth")
def voxel_sculpt_smooth(request: VoxelSculptSmoothRequest) -> dict[str, Any]:
    """Smooth a nested-list SDF with a voxel sculpt-smooth brush (neighbourhood mean)."""
    try:
        return _voxel_sculpt_service().sculpt_smooth(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.center,
            request.radius_m,
            request.iterations,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/sculpt-flatten")
def voxel_sculpt_flatten(request: VoxelSculptFlattenRequest) -> dict[str, Any]:
    """Flatten a nested-list SDF toward target_sdf with a voxel sculpt-flatten brush."""
    try:
        return _voxel_sculpt_service().sculpt_flatten(
            request.sdf,
            request.dims,
            request.cell_size_m,
            request.center,
            request.radius_m,
            request.target_sdf,
            z_min_m=request.z_min_m,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-3D-02 generate-and-bake composite (thin; additive section at END)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-3D-02, sole owner this
# wave). Sibling-relative path under the terraforge prefix (the router is
# mounted at ``/api/v1/game-engine/terraforge``):
#
# - ``POST /generate/world-and-bake`` — one-call chain:
#   generate a ``SemanticWorld`` -> run the EXISTING tiled bake machinery
#   over it -> return bake metadata the walkthrough consumes unchanged
#   (``GET /tiles/{bake_id}/manifest`` + ``GET /tiles/{bake_id}/{file}``,
#   TF-21g). This closes the generate->bake link only; the frontend
#   adoption (a "generate playable 3D" action handing ``bake_id`` to the
#   walkthrough) is TF-3D-03 — see the TF-3D-02 tracker append for the
#   exact frontend contract. No bake machinery is reimplemented here.
#
# Request choice (per existing conventions as-read): BOTH forms exist in
# this router — ``POST /generate/world`` takes generate params
# (``GenerateWorldFullRequest``) and ``POST /dag/bake`` takes
# seed/points + dag/extent — but the owner requirement is a generated
# world becoming playable in one flow, so the PRIMARY form is the
# generate-params form (same field names/defaults as
# ``GenerateWorldFullRequest``, except ``points`` defaults to the bake
# route's 800 because the composite's job is a bake, not a 10k-cell
# export). The ``{world: <SemanticWorld dump>}`` alternative is also
# accepted (the world is Pydantic-validated at parse time; the generate
# knobs are then ignored, and seed/points for the default out-dir are
# taken from the world itself). ``dag`` defaults to the single-node
# ``azgaar_bridge`` DAG the existing bake tests / TF-21h bake use (the
# bridge is what windows SemanticWorld elevations into tiles; a
# generator-only DAG would ignore the generated world). ``extent``
# defaults to ``BuildExtent`` exactly as ``POST /dag/bake``; callers
# should pass a capped extent explicitly (default 4096x4096 @1024 tiles
# exceeds the bake caps below and fails typed 400, never truncated).
# ``tile_res`` / ``halo`` are the ``TiledBakeService.bake`` kwargs
# (override ``extent.tile_resolution`` / ``extent.halo_pixels``).
#
# Bake directory derivation is EXACTLY the existing bake route's
# (``_resolve_bake_out_dir`` / TF-21g ``_resolve_tile_bake_dir``):
# ``bake_id`` (bare basename under the bakes root) > ``out_dir``
# (strictly under ``GENERATED_CONTENT/terraforge_bakes``) > default
# ``seed<seed>_points<points>``. Supplying both ``bake_id`` and
# ``out_dir`` is a typed 400 (ambiguous destination, never guessed).
# The returned ``bake_id`` is the bake directory name, so the existing
# tile-serving routes and the walkthrough ``?bake=<id>`` deep-link find
# the bake unchanged. Caps mirror ``/dag/bake`` exactly (extent pixels
# <= 4M and tiles <= 64 over the EFFECTIVE tile resolution) via
# ``_check_bake_caps`` on a shim ``DagBakeRequest``; the points cap is
# the ``/generate/world`` HTTP cap (10000, typed ``ResolutionCapError``)
# — deliberately NOT the 800 export cap ``/dag/bake`` inherits, because
# the composite's generation step is the full-world surface (this is
# what lets a 900-point generated world bake in one call).
#
# Flag: ``TERRAFORGE_TILED_BAKE`` checked at handler entry via the
# TF-21g ``_require_tiled_bake_enabled`` (off -> 503 before any
# generation work); the generate step additionally surfaces
# ``TERRAFORGE_ENABLED`` and the bake step re-checks the bake flag,
# all typed via ``_http_error``. Failures are never partial success:
# typed ``TerraForgeError`` subclasses map through ``_http_error``
# (400 caps/invalid, 503 feature-disabled), non-typed bake exceptions
# become a structured 503 ``{field: "bake", reason, error_type}``, and
# a non-``complete`` BakeReport status becomes a structured 503
# naming the status/reason. Generation knobs are forwarded to
# ``TerraForgeService.generate_semantic_world`` verbatim (incl.
# ``sea_level_m`` -> ``sea_level``), so knobs ``bake_from_seed`` cannot
# honour (sea level, counts, landmass, terrain) work here; the bake
# windows the normalised world over ``extent`` exactly as
# ``TiledBakeService.bake(world=...)`` does — pass ``world_size_m``
# matching the extent span for metre coherence (the ``/dag/bake``
# test-fixture convention).


class GenerateWorldAndBakeRequest(BaseModel):
    """Route-local request for ``POST /generate/world-and-bake`` (TF-3D-02).

    Generate knobs mirror ``GenerateWorldFullRequest`` field-for-field
    (contract SSOT in ``terraforge.schemas``); the remaining fields are
    the ``POST /dag/bake`` transport knobs (``DagBakeRequest`` precedent:
    router-local model reusing the schemas contract models verbatim).
    """

    seed: int = 42
    points: int = 800
    landmass_type: LandmassType = LandmassType.CONTINENT
    terrain_character: TerrainCharacter = TerrainCharacter.ROUGH
    world_size_m: tuple[float, float] = (16384.0, 16384.0)
    sea_level_m: float = 0.0
    states_count: int | None = None
    cultures_count: int | None = None
    religions_count: int | None = None
    burg_count_target: int | None = None
    trade_routes: bool = True
    story_markers_count: int | None = None
    journeys_count: int = 3
    labels_enabled: bool = True
    world: SemanticWorld | None = None
    dag: TerrainDAG | None = None
    extent: BuildExtent = Field(default_factory=BuildExtent)
    tile_res: int | None = None
    halo: int | None = None
    bake_id: str | None = None
    out_dir: str | None = None
    output_node: str | None = None
    output_port: str | None = None


def _default_bridge_dag(seed_label: Any) -> TerrainDAG:
    """Single-node ``azgaar_bridge`` DAG (the ``/dag/bake`` test shape)."""
    try:
        params_seed = int(seed_label)
    except (TypeError, ValueError):
        params_seed = 42
    return TerrainDAG.model_validate(
        {
            "nodes": [
                {
                    "id": "src",
                    "device_type": "azgaar_bridge",
                    "params": {"seed": params_seed},
                }
            ],
            "edges": [],
        }
    )


def _composite_bake_failed(
    message: str, *, reason: str, details: dict[str, Any] | None = None
) -> HTTPException:
    """Structured 503 for bake failures (mirrors the ``_http_error`` shape)."""
    merged: dict[str, Any] = {"field": "bake", "reason": reason}
    if details:
        merged.update(details)
    return HTTPException(status_code=503, detail={"error": message, "details": merged})


def _resolve_composite_bake_out_dir(
    request: GenerateWorldAndBakeRequest, *, seed_label: Any, points_label: int
) -> Path:
    """Bake out-dir derivation exactly as the existing bake route."""
    if request.bake_id is not None and request.out_dir is not None:
        raise InvalidArgumentError(
            "bake_id and out_dir are mutually exclusive; pass at most one",
            field="bake_id",
            details={
                "bake_id": request.bake_id,
                "out_dir": request.out_dir,
                "reason": "both_supplied",
            },
        )
    if request.bake_id is not None:
        return _resolve_tile_bake_dir(request.bake_id)
    base = (GENERATED_CONTENT / _BAKE_OUT_SUBDIR).resolve()
    if request.out_dir is not None:
        resolved = Path(request.out_dir).expanduser().resolve()
        if resolved == base or not resolved.is_relative_to(base):
            raise InvalidArgumentError(
                "out_dir must resolve under GENERATED_CONTENT/terraforge_bakes",
                field="out_dir",
                details={"out_dir": str(resolved), "base": str(base)},
            )
        return resolved
    return base / f"seed{seed_label}_points{points_label}"


@router.post("/generate/world-and-bake")
def generate_world_and_bake(request: GenerateWorldAndBakeRequest) -> dict[str, Any]:
    """Generate a SemanticWorld and bake it to playable 3D tiles in one call.

    Returns ``{status, seed, points, states_count, burgs_count, bake_id,
    manifest_relpath, tile_count, completed_count, world_hash, seams_ok,
    bake_ms}`` where ``bake_ms`` times only the bake call, ``points``
    is the generated world's actual cell count, and ``bake_id`` /
    ``manifest_relpath`` address the bake through the existing TF-21g
    tile-serving routes (``manifest_relpath`` is relative to
    ``GENERATED_CONTENT``, e.g. ``terraforge_bakes/<bake_id>/manifest.json``).
    """
    try:
        _require_tiled_bake_enabled()
        if request.world is None and request.points > GENERATE_WORLD_HTTP_POINTS_MAX:
            raise ResolutionCapError(
                field="points",
                requested=request.points,
                maximum=GENERATE_WORLD_HTTP_POINTS_MAX,
                what="semantic-world points",
            )
        seed_label: Any = (
            request.world.seed if request.world is not None else request.seed
        )
        dag = request.dag or _default_bridge_dag(seed_label)
        extent_updates: dict[str, Any] = {}
        if request.tile_res is not None:
            extent_updates["tile_resolution"] = request.tile_res
        if request.halo is not None:
            extent_updates["halo_pixels"] = request.halo
        effective_extent = (
            request.extent.model_copy(update=extent_updates)
            if extent_updates
            else request.extent
        )
        # Exact /dag/bake caps (4M pixels / 64 tiles over the effective
        # resolution) — checked before any generation work.
        _check_bake_caps(
            DagBakeRequest(
                seed=request.seed,
                points=request.points,
                dag=dag,
                extent=effective_extent,
            )
        )
        world_points_label = (
            len(request.world.cells) if request.world is not None else request.points
        )
        out_dir = _resolve_composite_bake_out_dir(
            request, seed_label=seed_label, points_label=world_points_label
        )
        if request.world is not None:
            world = request.world
        else:
            world = _service().generate_semantic_world(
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
        started = time.perf_counter()
        try:
            report = _bake_service().bake(
                dag,
                extent=effective_extent,
                out_dir=out_dir,
                world=world,
                seed=seed_label,
                tile_res=request.tile_res,
                halo=request.halo,
                output_node=request.output_node,
                output_port=request.output_port,
            )
        except TerraForgeError:
            raise
        except Exception as exc:
            raise _composite_bake_failed(
                f"tiled bake failed for seed {seed_label!r}: {exc}",
                reason="bake_exception",
                details={"error_type": type(exc).__name__},
            ) from exc
        bake_ms = (time.perf_counter() - started) * 1000.0
        report_dict: dict[str, Any] = (
            report.to_dict() if hasattr(report, "to_dict") else dict(report)  # type: ignore[arg-type]
        )
        bake_status = report_dict.get("status")
        if bake_status != "complete":
            raise _composite_bake_failed(
                f"tiled bake for seed {seed_label!r} did not complete "
                f"(status={bake_status!r})",
                reason=str(bake_status),
                details={
                    "bake_id": out_dir.name,
                    "tile_count": report_dict.get("tile_count"),
                    "completed_count": report_dict.get("completed_count"),
                },
            )
        bake_id = out_dir.name
        try:
            manifest_relpath = (
                (out_dir.resolve() / _TILE_MANIFEST_FILENAME)
                .relative_to((GENERATED_CONTENT).resolve())
                .as_posix()
            )
        except ValueError:
            manifest_relpath = f"{_BAKE_OUT_SUBDIR}/{bake_id}/{_TILE_MANIFEST_FILENAME}"
        logger.info(
            "terraforge.generate_world_and_bake.completed seed=%s points=%s "
            "bake_id=%s tiles=%s bake_ms=%.1f",
            seed_label,
            len(world.cells),
            bake_id,
            report_dict.get("tile_count"),
            bake_ms,
        )
        return {
            "status": "ok",
            "seed": str(world.seed),
            "points": len(world.cells),
            "states_count": len(world.states),
            "burgs_count": len(world.burgs),
            "bake_id": bake_id,
            "manifest_relpath": manifest_relpath,
            "tile_count": report_dict.get("tile_count"),
            "completed_count": report_dict.get("completed_count"),
            "world_hash": report_dict.get("world_hash"),
            "seams_ok": report_dict.get("seams_ok"),
            "bake_ms": bake_ms,
        }
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# BG-11 world-edit write-back (thin; additive section at END, sole
# owner this wave)
# ----------------------------------------------------------------------
#
# Click-edit write-back contract for stored worlds (PORT-00 gap: the
# editors were read-only/local overlays). Sibling-relative POST
# actions under the ``/projects`` prefix (the router is mounted at
# ``/api/v1/game-engine/terraforge``), matching this file's dominant
# POST-action convention (cf. ``/projects/{id}/versions``,
# ``.../restore``):
#
# - ``POST /projects/{project_id}/world-edits/rename-state``
#   {state_id, name}
# - ``POST /projects/{project_id}/world-edits/rename-burg``
#   {burg_id, name}
# - ``POST /projects/{project_id}/world-edits/move-burg``
#   {burg_id, x, y}                       (x/y in [0, 1])
# - ``POST /projects/{project_id}/world-edits/repaint-cell-state``
#   {cell_id, state_id}                   (0 = unassign)
# - ``POST /projects/{project_id}/world-edits/repaint-cell-province``
#   {cell_id, province_id}                (0 = unassign)
# - BG-18 ``POST .../world-edits/repaint-cell-culture``
#   {cell_id, culture_id}                 (0 = unassign; land-only)
# - BG-18 ``POST .../world-edits/repaint-cell-religion``
#   {cell_id, religion_id}                (0 = unassign; land-only)
# - BG-18 ``POST .../world-edits/repaint-cell-biome``
#   {cell_id, biome_id}                   (land-only; 0 = water biome,
#                                          refused 400 — no neutral)
# - BG-18 ``POST .../world-edits/repaint-cell-elevation``
#   {cell_id, mode, delta?, elevation?}   (mode raise|lower|setSea|set;
#                                          delta required raise/lower,
#                                          elevation required set, in
#                                          [-1, 1]; TF-ED-01 semantics)
# - BG-20 ``POST .../world-edits/move-route-point``
#   {route_id, point_index, x, y}         (x/y in [0, 1]; TF-ED-05)
# - BG-20 ``POST .../world-edits/insert-route-point``
#   {route_id, after_index, x, y}         (after_index = segment index,
#                                          valid 0..len-2; TF-ED-05)
# - BG-20 ``POST .../world-edits/delete-route-point``
#   {route_id, point_index}               (>= 2 points floor, typed 400)
# - BG-20 ``POST .../world-edits/move-river-point``
#   {river_id, point_index, x, y}         (VectorRiver has no segment
#                                          rows as-read — river_id only)
# - BG-20 ``POST .../world-edits/rename-province``
#   {province_id, name}
# - BG-20``POST .../world-edits/move-marker``
#   {marker_id, x, y}                     (SemanticWorld.story_markers)
# - BG-20 ``POST .../world-edits/rename-label``
#   {label_id, text}                      (SemanticWorld.labels text)
# - BG-21 ``POST .../world-edits/move-journey-point``
#   {journey_id, segment_index, point_index, x, y}
#                                         (interior points only;
#                                          endpoints -> typed 400
#                                          endpoint-locked; TF-ED-27)
# - BG-21 ``POST .../world-edits/insert-journey-point``
#   {journey_id, segment_index, after_index, x, y}
#                                         (after_index = segment-local
#                                          index, valid 0..len-2)
# - BG-21 ``POST .../world-edits/delete-journey-point``
#   {journey_id, segment_index, point_index}
#                                         (interior only; >= 2 points
#                                          floor per segment)
# - BG-21 ``POST .../world-edits/set-journey-segment-visible``
#   {journey_id, segment_index, visible}
#                                         (persisted additive
#                                          ``visible`` key on the
#                                          BG-17 segment dict)
# - BG-22 ``POST .../world-edits/create-burg``
#   {x, y, name?, rank?, state_id?, province_id?, culture_id?,
#    population?}                        (land-only; rank vocab
#                                          capital|city|town|village)
# - BG-22 ``POST .../world-edits/create-marker``
#   {x, y, label?}                        (label -> marker ``name``)
# - BG-22 ``POST .../world-edits/create-label``
#   {x, y, text}                          (blank text -> typed 400)
# - BG-22 ``POST .../world-edits/move-label``
#   {label_id, x, y}
# - BG-22 ``POST .../world-edits/create-route``
#   {from_burg_id, to_burg_id, kind?}     (kind defaults ``road``;
#                                          stored as ``route_type``)
# - BG-23 ``POST .../world-edits/delete-route``
#   {route_id}                            (audit ``previous`` = removed
#                                          route dict; no journey cascade)
# - BG-23 ``POST .../world-edits/delete-marker``
#   {marker_id}                           (audit ``previous`` = removed
#                                          marker dict)
# - BG-23 ``POST .../world-edits/delete-label``
#   {label_id}                            (audit ``previous`` = removed
#                                          label dict)
#
# Store choice: the service operates on the *project-stored* world
# (``ProjectFile.semantic_world`` via the existing projects store —
# load, deep-copy, apply one op, atomic validated save), so edits
# persist exactly like a PUT and the existing TF-67 snapshot/diff
# version them (an edit does not auto-snapshot, like a PUT). Each
# handler calls ONE ``TerraForgeService`` world-edit method; the
# ``TERRAFORGE_ENABLED`` projects gate lives in the service
# (off -> typed ``FeatureDisabledError`` -> 503), unknown project ->
# typed 404, unknown state/burg/cell/province ->
# ``WorldEditNotFoundError`` -> 404 here, scalar out-of-range ->
# ``InvalidArgumentError`` -> 400 naming the field. Request shapes
# are route-local models (rule 07; ``schemas.py`` is BG-2's this
# wave) with NO range constraints, so range validation stays in the
# service as a typed 400 (not framework 422). Responses are the
# service dicts unchanged: save record + ``project_id`` + ``op`` +
# audit fields + re-read ``project`` (``project.semantic_world`` is
# the updated world). Derived fields (labels/borders, burg anchor
# cell, province<->state coherence) are NOT recomputed server-side —
# see the service section header; they regenerate client-side.


class WorldEditRenameStateRequest(BaseModel):
    """Route-local request for ``.../world-edits/rename-state`` (BG-11)."""

    state_id: int
    name: str


class WorldEditRenameBurgRequest(BaseModel):
    """Route-local request for ``.../world-edits/rename-burg`` (BG-11)."""

    burg_id: int
    name: str


class WorldEditMoveBurgRequest(BaseModel):
    """Route-local request for ``.../world-edits/move-burg`` (BG-11).

    ``x``/``y`` carry no range constraint here: the service owns the
    [0, 1] check as a typed 400 naming the field.
    """

    burg_id: int
    x: float
    y: float


class WorldEditRepaintCellStateRequest(BaseModel):
    """Route-local request for ``.../repaint-cell-state`` (BG-11)."""

    cell_id: int
    state_id: int


class WorldEditRepaintCellProvinceRequest(BaseModel):
    """Route-local request for ``.../repaint-cell-province`` (BG-11)."""

    cell_id: int
    province_id: int


class WorldEditRepaintCellCultureRequest(BaseModel):
    """Route-local request for ``.../repaint-cell-culture`` (BG-18).

    ``culture_id=0`` unassigns to neutral (TF-ED-19). Land-only and
    unknown-culture guards live in the service as typed errors.
    """

    cell_id: int
    culture_id: int


class WorldEditRepaintCellReligionRequest(BaseModel):
    """Route-local request for ``.../repaint-cell-religion`` (BG-18).

    ``religion_id=0`` unassigns to neutral (TF-ED-19). Land-only and
    unknown-religion guards live in the service as typed errors.
    """

    cell_id: int
    religion_id: int


class WorldEditRepaintCellBiomeRequest(BaseModel):
    """Route-local request for ``.../repaint-cell-biome`` (BG-18).

    ``biome_id=0`` is the water biome and is refused by the service
    as a typed 400 (TF-ED-20) — there is no neutral/unassign target.
    """

    cell_id: int
    biome_id: int


class WorldEditRepaintCellElevationRequest(BaseModel):
    """Route-local request for ``.../repaint-cell-elevation`` (BG-18).

    ``mode``/``delta``/``elevation`` carry NO constraints here: the
    service owns TF-ED-01 validation as typed 400s naming the field
    (``mode`` must be raise|lower|setSea|set; ``delta`` required and
    finite for raise/lower; ``elevation`` required, finite and in
    [-1, 1] for set). ``delta`` is ignored for setSea/set;
    ``elevation`` is ignored for raise/lower/setSea.
    """

    cell_id: int
    mode: str
    delta: float | None = None
    elevation: float | None = None


def _world_edit_http_error(exc: TerraForgeError) -> HTTPException:
    """World-edit 404s first, then the shared ``_http_error`` mapping."""
    if isinstance(exc, WorldEditNotFoundError):
        return HTTPException(
            status_code=404, detail={"error": exc.message, "details": exc.details}
        )
    return _http_error(exc)


@router.post("/projects/{project_id}/world-edits/rename-state")
def rename_world_state(
    project_id: str, request: WorldEditRenameStateRequest
) -> dict[str, Any]:
    """Rename one state in the stored world (BG-11 ``rename_state``)."""
    try:
        return _service().rename_world_state(project_id, request.state_id, request.name)
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/rename-burg")
def rename_world_burg(
    project_id: str, request: WorldEditRenameBurgRequest
) -> dict[str, Any]:
    """Rename one burg in the stored world (BG-11 ``rename_burg``)."""
    try:
        return _service().rename_world_burg(project_id, request.burg_id, request.name)
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/move-burg")
def move_world_burg(
    project_id: str, request: WorldEditMoveBurgRequest
) -> dict[str, Any]:
    """Move one burg to normalised (x, y) (BG-11 ``move_burg``)."""
    try:
        return _service().move_world_burg(
            project_id, request.burg_id, request.x, request.y
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/repaint-cell-state")
def repaint_world_cell_state(
    project_id: str, request: WorldEditRepaintCellStateRequest
) -> dict[str, Any]:
    """Repaint one cell to a state (BG-11 ``repaint_cell_state``)."""
    try:
        return _service().repaint_world_cell_state(
            project_id, request.cell_id, request.state_id
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/repaint-cell-province")
def repaint_world_cell_province(
    project_id: str, request: WorldEditRepaintCellProvinceRequest
) -> dict[str, Any]:
    """Repaint one cell to a province (BG-11 ``repaint_cell_province``)."""
    try:
        return _service().repaint_world_cell_province(
            project_id, request.cell_id, request.province_id
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/repaint-cell-culture")
def repaint_world_cell_culture(
    project_id: str, request: WorldEditRepaintCellCultureRequest
) -> dict[str, Any]:
    """Repaint one cell to a culture (BG-18 ``repaint_cell_culture``)."""
    try:
        return _service().repaint_world_cell_culture(
            project_id, request.cell_id, request.culture_id
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/repaint-cell-religion")
def repaint_world_cell_religion(
    project_id: str, request: WorldEditRepaintCellReligionRequest
) -> dict[str, Any]:
    """Repaint one cell to a religion (BG-18 ``repaint_cell_religion``)."""
    try:
        return _service().repaint_world_cell_religion(
            project_id, request.cell_id, request.religion_id
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/repaint-cell-biome")
def repaint_world_cell_biome(
    project_id: str, request: WorldEditRepaintCellBiomeRequest
) -> dict[str, Any]:
    """Repaint one cell to a biome (BG-18 ``repaint_cell_biome``)."""
    try:
        return _service().repaint_world_cell_biome(
            project_id, request.cell_id, request.biome_id
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/repaint-cell-elevation")
def repaint_world_cell_elevation(
    project_id: str, request: WorldEditRepaintCellElevationRequest
) -> dict[str, Any]:
    """Repaint one cell's elevation (BG-18 ``repaint_cell_elevation``)."""
    try:
        return _service().repaint_world_cell_elevation(
            project_id,
            request.cell_id,
            request.mode,
            delta=request.delta,
            elevation=request.elevation,
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


class WorldEditMoveRoutePointRequest(BaseModel):
    """Route-local request for ``.../world-edits/move-route-point`` (BG-20).

    ``x``/``y`` carry no range constraint here: the service owns the
    [0, 1] check as a typed 400 naming the field (BG-11 precedent).
    """

    route_id: int
    point_index: int
    x: float
    y: float


class WorldEditInsertRoutePointRequest(BaseModel):
    """Route-local request for ``.../world-edits/insert-route-point`` (BG-20).

    ``after_index`` is the 0-based segment index (TF-ED-05): the new
    point lands at ``after_index + 1``. Range validation lives in
    the service as a typed 400 naming ``after_index``.
    """

    route_id: int
    after_index: int
    x: float
    y: float


class WorldEditDeleteRoutePointRequest(BaseModel):
    """Route-local request for ``.../world-edits/delete-route-point`` (BG-20)."""

    route_id: int
    point_index: int


class WorldEditMoveRiverPointRequest(BaseModel):
    """Route-local request for ``.../world-edits/move-river-point`` (BG-20).

    As-read ``VectorRiver`` carries one ``points`` polyline per river
    id and NO segment rows, so there is no segment id field here —
    ``river_id`` + ``point_index`` address the point.
    """

    river_id: int
    point_index: int
    x: float
    y: float


class WorldEditRenameProvinceRequest(BaseModel):
    """Route-local request for ``.../world-edits/rename-province`` (BG-20)."""

    province_id: int
    name: str


class WorldEditMoveMarkerRequest(BaseModel):
    """Route-local request for ``.../world-edits/move-marker`` (BG-20).

    Addresses ``SemanticWorld.story_markers`` rows (the stored
    markers list as-read). ``x``/``y`` range validation lives in
    the service as a typed 400 naming the field.
    """

    marker_id: int
    x: float
    y: float


class WorldEditRenameLabelRequest(BaseModel):
    """Route-local request for ``.../world-edits/rename-label`` (BG-20).

    Addresses ``SemanticWorld.labels`` rows; ``text`` is the stored
    ``LabelSpec.text`` (the owning entity row is not renamed).
    """

    label_id: int
    text: str


@router.post("/projects/{project_id}/world-edits/move-route-point")
def move_world_route_point(
    project_id: str, request: WorldEditMoveRoutePointRequest
) -> dict[str, Any]:
    """Move one route control point (BG-20 ``move_route_point``)."""
    try:
        return _service().move_world_route_point(
            project_id, request.route_id, request.point_index, request.x, request.y
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/insert-route-point")
def insert_world_route_point(
    project_id: str, request: WorldEditInsertRoutePointRequest
) -> dict[str, Any]:
    """Insert one route point after a segment (BG-20 ``insert_route_point``)."""
    try:
        return _service().insert_world_route_point(
            project_id, request.route_id, request.after_index, request.x, request.y
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/delete-route-point")
def delete_world_route_point(
    project_id: str, request: WorldEditDeleteRoutePointRequest
) -> dict[str, Any]:
    """Delete one route point (BG-20 ``delete_route_point``; >= 2 floor)."""
    try:
        return _service().delete_world_route_point(
            project_id, request.route_id, request.point_index
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/move-river-point")
def move_world_river_point(
    project_id: str, request: WorldEditMoveRiverPointRequest
) -> dict[str, Any]:
    """Move one river point (BG-20 ``move_river_point``)."""
    try:
        return _service().move_world_river_point(
            project_id, request.river_id, request.point_index, request.x, request.y
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/rename-province")
def rename_world_province(
    project_id: str, request: WorldEditRenameProvinceRequest
) -> dict[str, Any]:
    """Rename one province in the stored world (BG-20 ``rename_province``)."""
    try:
        return _service().rename_world_province(
            project_id, request.province_id, request.name
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/move-marker")
def move_world_marker(
    project_id: str, request: WorldEditMoveMarkerRequest
) -> dict[str, Any]:
    """Move one story marker (BG-20 ``move_marker``)."""
    try:
        return _service().move_world_marker(
            project_id, request.marker_id, request.x, request.y
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/rename-label")
def rename_world_label(
    project_id: str, request: WorldEditRenameLabelRequest
) -> dict[str, Any]:
    """Rename one stored label's text (BG-20 ``rename_label``)."""
    try:
        return _service().rename_world_label(project_id, request.label_id, request.text)
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


# ----------------------------------------------------------------------
# BG-21 journey segment edits (thin; appended after the BG-20
# handlers, sole owner this wave)
# ----------------------------------------------------------------------
#
# TF-ED-27 journey-editor persistence (BG-20 deferred journey
# addressing). Addressing is (``journey_id``, 0-based
# ``segment_index``, point index) over the BG-17 lite journey
# dicts on ``SemanticWorld.journeys``. Unknown journey/segment ->
# ``WorldEditNotFoundError`` 404 (kinds ``journey`` /
# ``journey_segment`` via ``_world_edit_http_error``); endpoint
# move/delete, min-points, index/coordinate range -> typed 400
# from the service; flag gate (503) lives in the service. Point
# edits do not rewrite the journey ``route_points`` polyline;
# ``set-journey-segment-visible`` persists the additive
# ``visible`` key on the segment dict only (absent = visible).


class WorldEditMoveJourneyPointRequest(BaseModel):
    """Route-local request for ``.../world-edits/move-journey-point`` (BG-21).

    ``x``/``y`` carry no range constraint here: the service owns
    the [0, 1] check as a typed 400 naming the field (BG-20
    precedent). Interior points only — endpoints are burg coords
    and refuse typed ``endpoint-locked`` in the service.
    """

    journey_id: int
    segment_index: int
    point_index: int
    x: float
    y: float


class WorldEditInsertJourneyPointRequest(BaseModel):
    """Route-local request for ``.../world-edits/insert-journey-point`` (BG-21).

    ``after_index`` is the segment-local index (TF-ED-27): the new
    point lands at ``after_index + 1``. Range validation lives in
    the service as a typed 400 naming ``after_index``.
    """

    journey_id: int
    segment_index: int
    after_index: int
    x: float
    y: float


class WorldEditDeleteJourneyPointRequest(BaseModel):
    """Route-local request for ``.../world-edits/delete-journey-point`` (BG-21)."""

    journey_id: int
    segment_index: int
    point_index: int


class WorldEditSetJourneySegmentVisibleRequest(BaseModel):
    """Route-local request for ``.../set-journey-segment-visible`` (BG-21).

    Persists the additive ``visible`` bool on one BG-17 segment
    dict; the service rejects non-bools as a typed 400 naming
    ``visible``.
    """

    journey_id: int
    segment_index: int
    visible: bool


@router.post("/projects/{project_id}/world-edits/move-journey-point")
def move_world_journey_point(
    project_id: str, request: WorldEditMoveJourneyPointRequest
) -> dict[str, Any]:
    """Move one interior journey-segment point (BG-21 ``move_journey_point``)."""
    try:
        return _service().move_world_journey_point(
            project_id,
            request.journey_id,
            request.segment_index,
            request.point_index,
            request.x,
            request.y,
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/insert-journey-point")
def insert_world_journey_point(
    project_id: str, request: WorldEditInsertJourneyPointRequest
) -> dict[str, Any]:
    """Insert one journey-segment point (BG-21 ``insert_journey_point``)."""
    try:
        return _service().insert_world_journey_point(
            project_id,
            request.journey_id,
            request.segment_index,
            request.after_index,
            request.x,
            request.y,
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/delete-journey-point")
def delete_world_journey_point(
    project_id: str, request: WorldEditDeleteJourneyPointRequest
) -> dict[str, Any]:
    """Delete one interior journey-segment point (BG-21; >= 2 floor)."""
    try:
        return _service().delete_world_journey_point(
            project_id, request.journey_id, request.segment_index, request.point_index
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/set-journey-segment-visible")
def set_world_journey_segment_visible(
    project_id: str, request: WorldEditSetJourneySegmentVisibleRequest
) -> dict[str, Any]:
    """Set one journey segment's persisted ``visible`` flag (BG-21)."""
    try:
        return _service().set_world_journey_segment_visible(
            project_id, request.journey_id, request.segment_index, request.visible
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


# ----------------------------------------------------------------------
# BG-22 entity creation (thin; appended after the BG-21 handlers,
# sole owner this wave)
# ----------------------------------------------------------------------
#
# World-edit creation contract (TF-ED-45 builds to this exactly):
# every handler calls ONE ``TerraForgeService`` create/move method;
# responses are the BG-11 projector shape (save record +
# ``project_id`` + ``op`` + audit + re-read ``project``). Audits:
# create-burg ``{burg_id, x, y, previous: null}``; create-marker
# ``{marker_id, x, y}``; create-label ``{label_id, x, y, text}``;
# move-label ``{label_id, previous: [x, y]}``; create-route
# ``{route_id, from_burg_id, to_burg_id, kind, point_count}``.
# Stored rows use as-read spec names (``route_type``/``from_burg``/
# ``to_burg`` for the request/audit ``kind``/``*_burg_id`` names).
# Unknown referenced ids -> ``WorldEditNotFoundError`` 404 via
# ``_world_edit_http_error`` (kinds state/province/culture/burg/
# label); scalar guards (coords, ocean, rank, population, text,
# self-route, kind vocab) -> typed 400 naming the field; flag
# gate (503) lives in the service. Request models carry NO range/
# vocab constraints: validation stays typed-400-not-422 in the
# service (BG-11/BG-18/BG-20/BG-21 precedent).


class WorldEditCreateBurgRequest(BaseModel):
    """Route-local request for ``.../world-edits/create-burg`` (BG-22).

    All fields beyond ``x``/``y`` are optional: omitted ``name``
    stores ``""``, omitted ``rank`` defaults ``village``, omitted
    ids default from the anchor cell in the service, omitted
    ``population`` defaults ``0.0``. Range/vocab/existence checks
    live in the service as typed errors.
    """

    x: float
    y: float
    name: str | None = None
    rank: str | None = None
    state_id: int | None = None
    province_id: int | None = None
    culture_id: int | None = None
    population: float | None = None


class WorldEditCreateMarkerRequest(BaseModel):
    """Route-local request for ``.../world-edits/create-marker`` (BG-22).

    ``label`` (optional) stores as the marker ``name``; coords are
    validated in the service as typed 400s naming the field.
    """

    x: float
    y: float
    label: str | None = None


class WorldEditCreateLabelRequest(BaseModel):
    """Route-local request for ``.../world-edits/create-label`` (BG-22).

    ``text`` is required; blank text is refused in the service as
    a typed 400 naming ``text``.
    """

    x: float
    y: float
    text: str


class WorldEditMoveLabelRequest(BaseModel):
    """Route-local request for ``.../world-edits/move-label`` (BG-22).

    ``x``/``y`` carry no range constraint here: the service owns
    the [0, 1] check as a typed 400 naming the field.
    """

    label_id: int
    x: float
    y: float


class WorldEditCreateRouteRequest(BaseModel):
    """Route-local request for ``.../world-edits/create-route`` (BG-22).

    ``kind`` (optional) is the request name for the stored
    ``VectorRoute.route_type``; omitted defaults ``road`` in the
    service. Self-route / unknown-kind / unknown-burg guards live
    in the service as typed errors.
    """

    from_burg_id: int
    to_burg_id: int
    kind: str | None = None


@router.post("/projects/{project_id}/world-edits/create-burg")
def create_world_burg(
    project_id: str, request: WorldEditCreateBurgRequest
) -> dict[str, Any]:
    """Create one burg at normalised (x, y) (BG-22 ``create_burg``)."""
    try:
        return _service().create_world_burg(
            project_id,
            request.x,
            request.y,
            name=request.name,
            rank=request.rank,
            state_id=request.state_id,
            province_id=request.province_id,
            culture_id=request.culture_id,
            population=request.population,
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/create-marker")
def create_world_marker(
    project_id: str, request: WorldEditCreateMarkerRequest
) -> dict[str, Any]:
    """Create one story marker at normalised (x, y) (BG-22 ``create_marker``)."""
    try:
        return _service().create_world_marker(
            project_id, request.x, request.y, label=request.label
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/create-label")
def create_world_label(
    project_id: str, request: WorldEditCreateLabelRequest
) -> dict[str, Any]:
    """Create one free label at normalised (x, y) (BG-22 ``create_label``)."""
    try:
        return _service().create_world_label(
            project_id, request.x, request.y, request.text
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/move-label")
def move_world_label(
    project_id: str, request: WorldEditMoveLabelRequest
) -> dict[str, Any]:
    """Move one stored label to normalised (x, y) (BG-22 ``move_label``)."""
    try:
        return _service().move_world_label(
            project_id, request.label_id, request.x, request.y
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/create-route")
def create_world_route(
    project_id: str, request: WorldEditCreateRouteRequest
) -> dict[str, Any]:
    """Create one route between two burgs (BG-22 ``create_route``)."""
    try:
        return _service().create_world_route(
            project_id,
            request.from_burg_id,
            request.to_burg_id,
            kind=request.kind,
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


# ----------------------------------------------------------------------
# BG-23 entity deletion (thin; appended after the BG-22 handlers,
# sole owner this wave)
# ----------------------------------------------------------------------
#
# World-edit deletion contract (the frontend wiring slice builds to
# this exactly): every handler calls ONE ``TerraForgeService``
# delete method; responses are the BG-11 projector shape (save
# record + ``project_id`` + ``op`` + audit + re-read ``project``).
# Audits: delete-route ``{route_id, previous}``; delete-marker
# ``{marker_id, previous}``; delete-label ``{label_id, previous}``
# (``previous`` is the removed row dict). Unknown ids ->
# ``WorldEditNotFoundError`` 404 via ``_world_edit_http_error``
# (kinds route/marker/label); blank/missing ids -> typed 400
# naming the field — the id field is therefore optional (`= None`)
# here so a missing/null id reaches the service guard as a typed
# 400 instead of a framework 422 (BG-23 contract); flag gate (503)
# lives in the service. Route deletion does NOT cascade to
# journeys (journey rows embed their own points and carry no
# ``route_id`` as-read). There is deliberately no delete-burg
# handler: the burg Delete UI affordance is disabled/unwired
# as-read (see the service BG-23 section header).


class WorldEditDeleteRouteRequest(BaseModel):
    """Route-local request for ``.../world-edits/delete-route`` (BG-23).

    ``route_id`` is optional here only so missing/null reaches the
    service as a typed 400 naming ``route_id`` (not framework 422).
    """

    route_id: int | None = None


class WorldEditDeleteMarkerRequest(BaseModel):
    """Route-local request for ``.../world-edits/delete-marker`` (BG-23).

    ``marker_id`` is optional here only so missing/null reaches the
    service as a typed 400 naming ``marker_id`` (not framework 422).
    """

    marker_id: int | None = None


class WorldEditDeleteLabelRequest(BaseModel):
    """Route-local request for ``.../world-edits/delete-label`` (BG-23).

    ``label_id`` is optional here only so missing/null reaches the
    service as a typed 400 naming ``label_id`` (not framework 422).
    """

    label_id: int | None = None


@router.post("/projects/{project_id}/world-edits/delete-route")
def delete_world_route(
    project_id: str, request: WorldEditDeleteRouteRequest
) -> dict[str, Any]:
    """Delete one route row (BG-23 ``delete_route``; no journey cascade)."""
    try:
        return _service().delete_world_route(project_id, request.route_id)
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/delete-marker")
def delete_world_marker(
    project_id: str, request: WorldEditDeleteMarkerRequest
) -> dict[str, Any]:
    """Delete one story marker row (BG-23 ``delete_marker``)."""
    try:
        return _service().delete_world_marker(project_id, request.marker_id)
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/delete-label")
def delete_world_label(
    project_id: str, request: WorldEditDeleteLabelRequest
) -> dict[str, Any]:
    """Delete one label row (BG-23 ``delete_label``)."""
    try:
        return _service().delete_world_label(project_id, request.label_id)
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


# ----------------------------------------------------------------------
# BG-24 river create / point edits / delete
# ----------------------------------------------------------------------


class WorldEditCreateRiverRequest(BaseModel):
    """Request for ``.../world-edits/create-river`` (BG-24)."""

    points: list[list[float]]
    name: str | None = None


class WorldEditInsertRiverPointRequest(BaseModel):
    """Request for ``.../world-edits/insert-river-point`` (BG-24)."""

    river_id: int
    after_index: int
    x: float
    y: float


class WorldEditDeleteRiverPointRequest(BaseModel):
    """Request for ``.../world-edits/delete-river-point`` (BG-24)."""

    river_id: int
    point_index: int


class WorldEditDeleteRiverRequest(BaseModel):
    """Request for ``.../world-edits/delete-river`` (BG-24).

    ``river_id`` is optional so missing/null reaches the service as a
    typed 400 naming ``river_id`` (not framework 422).
    """

    river_id: int | None = None


@router.post("/projects/{project_id}/world-edits/create-river")
def create_world_river(
    project_id: str, request: WorldEditCreateRiverRequest
) -> dict[str, Any]:
    """Create one river polyline (BG-24 ``create_river``)."""
    try:
        return _service().create_world_river(
            project_id, request.points, name=request.name
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/insert-river-point")
def insert_world_river_point(
    project_id: str, request: WorldEditInsertRiverPointRequest
) -> dict[str, Any]:
    """Insert one river point after a segment (BG-24)."""
    try:
        return _service().insert_world_river_point(
            project_id, request.river_id, request.after_index, request.x, request.y
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/delete-river-point")
def delete_world_river_point(
    project_id: str, request: WorldEditDeleteRiverPointRequest
) -> dict[str, Any]:
    """Delete one river point (BG-24; >= 2 floor)."""
    try:
        return _service().delete_world_river_point(
            project_id, request.river_id, request.point_index
        )
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


@router.post("/projects/{project_id}/world-edits/delete-river")
def delete_world_river(
    project_id: str, request: WorldEditDeleteRiverRequest
) -> dict[str, Any]:
    """Delete one river row (BG-24 ``delete_river``)."""
    try:
        return _service().delete_world_river(project_id, request.river_id)
    except TerraForgeError as exc:
        raise _world_edit_http_error(exc) from exc


# ----------------------------------------------------------------------
# TF-VOX-03 voxel terrain deform facade (thin; stateless posted-SDF)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (TF-VOX-03, sole owner this
# wave). Sibling-relative paths under the terraforge prefix (the router
# is mounted at ``/api/v1/game-engine/terraforge``), matching the
# TF-19h/m voxel sections' segment/action convention:
#
# - ``POST /voxel/heightfield-to-voxel`` -> ``{status, terrain,
#   heights_m, cell_size_m, sea_level_m, z_min_m, z_max_m, shape_ny_nx,
#   solid_voxel_count}`` lifts a (ny, nx) metre heightfield into the
#   persistent ``terraforge-voxel-terrain-v1`` terrain dict (full SDF).
# - ``POST /voxel/deform`` -> the TF-VOX-01 contract dict (``heights_m``
#   lossy top view, ``changed_cells``, solid/occupancy counts, echoed
#   ``op`` record) plus ``{status, terrain}`` — the post-op terrain to
#   post back as the next call's input. **Stateless posted-SDF
#   chaining**: no terrain is stored server-side; posting the terrain
#   dict back is what makes tunnels/overhangs persist across calls
#   (the extracted heightfield alone is lossy and would collapse a
#   subsurface bore away).
# - ``POST /voxel/extract-heightfield`` -> ``{status, heights_m,
#   cell_size_m, sea_level_m, z_min_m, z_max_m, shape_ny_nx,
#   solid_voxel_count}`` (lossy top-surface view of a posted terrain).
#
# Stateless like the TF-19h/m voxel sections: every handler calls ONE
# ``VoxelDeformService`` method (TF-VOX-03 facade over the TF-VOX-01
# pure core in ``voxel/terrain_voxel.py``), instantiated per call
# through ``_voxel_deform_service`` (the ``_voxel_sculpt_service``
# precedent). Request shapes are the ``terraforge.schemas``
# ``VoxelTerrainRequest`` / ``VoxelDeformRequest`` models verbatim
# (rule 15); responses are the service dicts unchanged. Flag gate
# reuses ``GAME_MECHANICS_VOXEL_MESH_ENABLED`` (parent-chained to
# ``GAME_ENGINE_ENABLED``; the deform facade mints no flag of its own
# -- TF-19g/TF-19m precedent, unlike the ungated ``/catalogues``
# registry data): off -> ``FeatureDisabledError`` -> 503 via
# ``_http_error`` (details carry ``flag``); invalid heights/cell/op
# kind/radius/strength/target/path/terrain -> typed
# ``InvalidArgumentError`` -> 400 via ``_http_error``
# (``details.field`` names the offender). Nothing is persisted
# between calls.


def _voxel_deform_service() -> VoxelDeformService:
    return VoxelDeformService()


@router.post("/voxel/heightfield-to-voxel")
def voxel_heightfield_to_voxel(request: VoxelTerrainRequest) -> dict[str, Any]:
    """Lift a posted metre heightfield into a persistent voxel terrain dict."""
    try:
        return _voxel_deform_service().heightfield_to_voxel(
            request.heights_m,
            request.cell_size_m,
            request.sea_level_m,
            z_min_m=request.z_min_m,
            headroom_cells=request.headroom_cells,
            gradient_correction=request.gradient_correction,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/deform")
def voxel_deform(request: VoxelDeformRequest) -> dict[str, Any]:
    """Apply one deform op to a posted terrain; returns contract + new terrain."""
    try:
        return _voxel_deform_service().apply_op(
            request.terrain,
            request.op,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/voxel/extract-heightfield")
def voxel_extract_heightfield(request: VoxelTerrainRequest) -> dict[str, Any]:
    """Extract the lossy top-surface heightfield view of a posted terrain."""
    try:
        return _voxel_deform_service().extract_heightfield(
            request.terrain,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# GENQ-11D per-island landscaping facade (thin; stateless posted grid)
# ----------------------------------------------------------------------
#
# Additive section at the END of this router (GENQ-11D, sole owner this
# wave). Sibling-relative path under the terraforge prefix (mounted at
# ``/api/v1/game-engine/terraforge``):
#
# - ``POST /landscape-island`` -> ``{status, heights_m, cell_size_m,
#   sea_level_m, masks: {flow_m, wear_m, deposition_m}, stats:
#   {land_cells, steep_share_before, steep_share_after,
#   changed_cells}}`` runs the GENQ-11A thermal→pipe→thermal sandwich
#   island-locally (4-connected land components ≥ ``min_cells``,
#   bbox+pad-2 crops, feathered blend-back; ocean and specks
#   byte-identical) over one posted metres heightfield.
#
# Stateless like the TF-VOX-03 voxel-deform section above: the handler
# calls ONE ``TerraForgeLandscapeService`` method, instantiated per call
# through ``_landscape_service`` (the ``_voxel_deform_service``
# precedent). Request/response shapes are the ``terraforge.schemas``
# ``LandscapeIslandRequest`` / ``LandscapeIslandResponse`` models
# verbatim (rule 15). Flag gate reuses
# ``GAME_MECHANICS_VOXEL_MESH_ENABLED`` exactly per the voxel-deform
# precedent (``voxel/deform_service.py``: the facade mints no flag of
# its own, parent-chained to ``GAME_ENGINE_ENABLED``): off ->
# ``FeatureDisabledError`` -> 503 via ``_http_error`` (details carry
# ``flag``); invalid heights/cell/sea/precip/params -> typed
# ``InvalidArgumentError`` -> 400 via ``_http_error`` (``details.field``
# names the offender). Nothing is persisted between calls. Pipeline
# cell mask fields on generated worlds are a GENQ-11E follow-up.


def _landscape_service() -> TerraForgeLandscapeService:
    return TerraForgeLandscapeService()


@router.post("/landscape-island", response_model=LandscapeIslandResponse)
def landscape_island(request: LandscapeIslandRequest) -> dict[str, Any]:
    """Landscape every qualifying island in a posted metres heightfield."""
    try:
        return _landscape_service().landscape_island(
            request.heights_m,
            request.cell_size_m,
            sea_level_m=request.sea_level_m,
            precip_m=request.precip_m,
            params=request.params,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/update", response_model=LayerMappingUpdateResponse)
def update_layer_mapping_entry(request: LayerMappingUpdateRequest) -> dict[str, Any]:
    """Update or attach asset bindings, weather effects, or mechanics on a layer entry."""
    try:
        return _service().update_layer_mapping_entry(
            world=request.world,
            project_id=request.project_id,
            layer=request.layer,
            entry_id=request.entry_id,
            patch=request.patch,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/resolve-cell")
def resolve_cell_runtime(request: ResolveCellRuntimeRequest) -> dict[str, Any]:
    """Resolve effective region assets, weather effects, and mechanics at a cell/point."""
    try:
        return _service().resolve_cell_runtime(
            request.world,
            cell_id=request.cell_id,
            x=request.x,
            y=request.y,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/spawn-plan")
def build_world_spawn_plan(request: WorldSpawnPlanRequest) -> dict[str, Any]:
    """Build a deterministic 3D asset placement plan from ``layer_mappings``."""
    try:
        return _service().build_spawn_plan(
            request.world,
            max_instances=request.max_instances,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/tactical-grid")
def build_tactical_layer_grid(request: LayerTacticalGridRequest) -> dict[str, Any]:
    """Build per-cell tactical terrain data from layer mappings."""
    try:
        return _service().build_tactical_layer_grid(
            request.world,
            include_water=request.include_water,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/tactical-path")
def find_tactical_layer_path(request: LayerTacticalPathRequest) -> dict[str, Any]:
    """Find a tactical path between two cells/points using layer move costs."""
    try:
        return _service().find_tactical_layer_path(
            request.world,
            start_cell_id=request.start_cell_id,
            start_x=request.start_x,
            start_y=request.start_y,
            goal_cell_id=request.goal_cell_id,
            goal_x=request.goal_x,
            goal_y=request.goal_y,
            allow_water=request.allow_water,
            faction_tag=request.faction_tag,
            max_steps=request.max_steps,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/influence")
def build_layer_influence(request: LayerInfluenceRequest) -> dict[str, Any]:
    """Rank layer entries by controlled cell share."""
    try:
        return _service().build_layer_influence(
            request.world,
            layer=request.layer,
            top=request.top,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/tactical-spawns")
def build_tactical_spawn_points(request: LayerTacticalSpawnsRequest) -> dict[str, Any]:
    """Build tactical spawn points from layers, burgs, and zones."""
    try:
        return _service().build_tactical_spawn_points(
            request.world,
            max_points=request.max_points,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/encounter-table")
def build_layer_encounter_table(request: LayerEncounterTableRequest) -> dict[str, Any]:
    """Build an encounter/hazard table per layer entry."""
    try:
        return _service().build_layer_encounter_table(
            request.world,
            max_rows=request.max_rows,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/tactics/validate")
def validate_layer_mappings_tactics(request: LayerTacticsValidateRequest) -> dict[str, Any]:
    """Validate layer mappings for tactical authoring errors."""
    try:
        return _service().validate_layer_mappings_tactics(request.world)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/network-layers")
def build_network_layers(request: NetworkLayersRequest) -> dict[str, Any]:
    """Build a derived network layer from rivers, routes, and pathways."""
    try:
        return _service().build_network_layers(request.world)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/network-distribution")
def build_network_distribution(request: NetworkDistributionRequest) -> dict[str, Any]:
    """Place network 3D assets along networks."""
    try:
        return _service().build_network_distribution(request.world, max_placements=request.max_placements)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/network-interactions")
def build_network_interactions(request: NetworkInteractionsRequest) -> dict[str, Any]:
    """Build network interactions."""
    try:
        return _service().build_network_interactions(request.world, max_interactions=request.max_interactions)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/network-resolve")
def resolve_network_runtime(request: NetworkResolveRequest) -> dict[str, Any]:
    """Resolve runtime for one network."""
    try:
        return _service().resolve_network_runtime(
            request.world,
            network_id=request.network_id,
            cell_id=request.cell_id,
            x=request.x,
            y=request.y,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc
    except ValueError as exc:
        raise _http_error(TerraForgeError(str(exc))) from exc


@router.post("/worlds/layer-mappings/network-route")
def plan_network_route(request: NetworkRoutePlanRequest) -> dict[str, Any]:
    """Plan a route between two burgs using the network graph."""
    try:
        return _service().plan_network_route(
            request.world,
            from_burg_id=request.from_burg_id,
            to_burg_id=request.to_burg_id,
            mode=request.mode,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc
    except ValueError as exc:
        raise _http_error(TerraForgeError(str(exc))) from exc


@router.post("/worlds/layer-mappings/network-validate")
def validate_network_layers(request: NetworkValidateRequest) -> dict[str, Any]:
    """Validate network layers."""
    try:
        return _service().validate_network_layers(request.world)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layers/create", response_model=LayerCrudResponse)
def create_world_layer(request: LayerCreateRequest) -> dict[str, Any]:
    """Create a custom overlapping layer in ``layer_mappings``."""
    try:
        return _service().create_layer(
            world=request.world,
            project_id=request.project_id,
            layer_id=request.layer_id,
            label=request.label,
            layer_role=request.layer_role,
            visible=request.visible,
            opacity=request.opacity,
            blend_mode=request.blend_mode,
            order=request.order,
            locked=request.locked,
            entries=request.entries,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layers/update", response_model=LayerCrudResponse)
def update_world_layer(request: LayerUpdateRequest) -> dict[str, Any]:
    """Update Photoshop-style stack metadata for a layer."""
    try:
        return _service().update_layer(
            world=request.world,
            project_id=request.project_id,
            layer_id=request.layer_id,
            patch=request.patch,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layers/delete", response_model=LayerCrudResponse)
def delete_world_layer(request: LayerDeleteRequest) -> dict[str, Any]:
    """Delete a custom layer from ``layer_mappings``."""
    try:
        return _service().delete_layer(
            world=request.world,
            project_id=request.project_id,
            layer_id=request.layer_id,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layers/reorder", response_model=LayerCrudResponse)
def reorder_world_layers(request: LayerReorderRequest) -> dict[str, Any]:
    """Reorder the Photoshop-style layer stack."""
    try:
        return _service().reorder_layers(
            world=request.world,
            project_id=request.project_id,
            ordered_ids=request.ordered_ids,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/entries/create", response_model=LayerCrudResponse)
def create_layer_entry(request: LayerEntryCreateRequest) -> dict[str, Any]:
    """Create a new entry inside a built-in or custom layer."""
    try:
        return _service().create_layer_entry(
            world=request.world,
            project_id=request.project_id,
            layer=request.layer,
            entry_id=request.entry_id,
            entry=request.entry,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/entries/delete", response_model=LayerCrudResponse)
def delete_layer_entry(request: LayerEntryDeleteRequest) -> dict[str, Any]:
    """Delete an entry from a built-in or custom layer."""
    try:
        return _service().delete_layer_entry(
            world=request.world,
            project_id=request.project_id,
            layer=request.layer,
            entry_id=request.entry_id,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/entries/assign-cells", response_model=LayerCrudResponse)
def assign_layer_entry_cells(request: LayerEntryCellsAssignRequest) -> dict[str, Any]:
    """Assign, add, or remove cell IDs on a layer entry."""
    try:
        return _service().assign_layer_entry_cells(
            world=request.world,
            project_id=request.project_id,
            layer=request.layer,
            entry_id=request.entry_id,
            cell_ids=request.cell_ids,
            mode=request.mode,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/overlaps")
def analyze_layer_overlaps(request: LayerOverlapAnalyzeRequest) -> dict[str, Any]:
    """Analyze cross-layer overlaps and derived specializations (e.g. states x biomes)."""
    try:
        return _service().analyze_layer_overlaps(
            request.world,
            primary_layer=request.primary_layer,
            secondary_layer=request.secondary_layer,
            entry_id=request.entry_id,
            include_hidden=request.include_hidden,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/overlap-rules/upsert", response_model=LayerCrudResponse)
def upsert_overlap_rule(request: OverlapRuleUpsertRequest) -> dict[str, Any]:
    """Create or update a custom cross-layer overlap interaction rule."""
    try:
        return _service().upsert_overlap_rule(
            world=request.world,
            project_id=request.project_id,
            rule=request.rule,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/layer-mappings/overlap-rules/delete", response_model=LayerCrudResponse)
def delete_overlap_rule(request: OverlapRuleDeleteRequest) -> dict[str, Any]:
    """Delete a custom cross-layer overlap interaction rule."""
    try:
        return _service().delete_overlap_rule(
            world=request.world,
            project_id=request.project_id,
            rule_id=request.rule_id,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


class FmgExportRequest(BaseModel):
    """Request payload for FMG .map / JSON / GeoJSON / CSV / SVG export."""

    model_config = ConfigDict(extra="forbid")
    world: dict[str, Any]
    export_format: Literal["map", "json", "geojson", "csv", "svg"] = "map"
    mode: Literal["Full", "Minimal", "PackCells", "GridCells"] = "Full"
    layer: Literal["cells", "routes", "rivers", "markers", "zones"] = "cells"
    entity_type: Literal[
        "burgs",
        "states",
        "provinces",
        "cultures",
        "religions",
        "rivers",
        "routes",
        "markers",
        "cells",
    ] = "burgs"
    style_preset: str = "default"
    view_only: bool = False


class FmgImportMapRequest(BaseModel):
    """Request payload for parsing and repairing an FMG .map file."""

    model_config = ConfigDict(extra="forbid")
    raw_map: str = Field(..., min_length=1)


@router.get("/fmg/styles")
def list_fmg_style_presets() -> dict[str, Any]:
    """List all bundled Azgaar FMG style presets."""
    return {"presets": _service().list_fmg_style_presets()}


@router.get("/fmg/styles/{preset_id}")
def get_fmg_style_preset(preset_id: str) -> dict[str, Any]:
    """Return a validated Azgaar FMG style preset."""
    try:
        return _service().get_fmg_style_preset(preset_id)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/fmg/export")
def export_fmg_world(request: FmgExportRequest) -> dict[str, Any]:
    """Export a SemanticWorld in FMG .map, JSON, GeoJSON, CSV, or SVG format."""
    try:
        return _service().export_fmg_world(
            request.world,
            export_format=request.export_format,
            mode=request.mode,
            layer=request.layer,
            entity_type=request.entity_type,
            style_preset=request.style_preset,
            view_only=request.view_only,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/fmg/import-map")
def import_fmg_map(request: FmgImportMapRequest) -> dict[str, Any]:
    """Parse and repair an FMG .map text payload."""
    try:
        return _service().import_fmg_map(request.raw_map)
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


class FmgBattleSimulateRequest(BaseModel):
    """Request payload for running an FMG tactical battle simulation."""

    model_config = ConfigDict(extra="forbid")
    world: dict[str, Any]
    attackers: list[dict[str, Any]] | None = None
    defenders: list[dict[str, Any]] | None = None
    attacker_state_id: int | None = None
    defender_state_id: int | None = None
    attacker_tactic: str | None = None
    defender_tactic: str | None = None
    cell_id: int | None = None
    burg_id: int | None = None
    battle_type: Literal["field", "naval", "siege", "ambush", "landing", "bombardment", "air"] | None = None
    seed: int = 1
    max_ticks: int = Field(default=240, ge=1, le=2000)


@router.post("/fmg/battle/simulate")
def simulate_fmg_battle(request: FmgBattleSimulateRequest) -> dict[str, Any]:
    """Run a deterministic FMG tactical battle simulation with keyframes and log."""
    try:
        return _service().simulate_fmg_battle(
            request.world,
            attackers=request.attackers,
            defenders=request.defenders,
            attacker_state_id=request.attacker_state_id,
            defender_state_id=request.defender_state_id,
            attacker_tactic=request.attacker_tactic,
            defender_tactic=request.defender_tactic,
            cell_id=request.cell_id,
            burg_id=request.burg_id,
            battle_type=request.battle_type,
            seed=request.seed,
            max_ticks=request.max_ticks,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


class FmgRegenerateRequest(BaseModel):
    """Request payload for partial FMG stage regeneration."""

    model_config = ConfigDict(extra="forbid")
    world: dict[str, Any]
    stage: Literal[
        "cultures",
        "religions",
        "states",
        "provinces",
        "burgs",
        "routes",
        "markers",
        "zones",
        "military",
        "emblems",
    ]
    seed: int | str | None = None


@router.post("/fmg/regenerate")
def regenerate_fmg_stage(request: FmgRegenerateRequest) -> dict[str, Any]:
    """Regenerate a single FMG layer/stage while preserving terrain."""
    try:
        return _service().regenerate_fmg_stage(
            request.world,
            stage=request.stage,
            seed=request.seed,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.get("/rpg/features")
def get_rpg_features() -> dict[str, Any]:
    """Describe modular RPG feature modules, complexity tiers, and defaults."""
    try:
        return _service().get_rpg_features()
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/rpg/features/resolve")
def resolve_rpg_features(request: RpgFeatureResolveRequest) -> dict[str, Any]:
    """Resolve the active RPG feature map for a complexity tier plus overrides."""
    try:
        return _service().get_rpg_features(
            complexity=request.complexity,
            enabled=request.enabled,
            disabled=request.disabled,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/rpg-state/save")
def save_rpg_state(request: RpgStateSaveRequest) -> dict[str, Any]:
    """Save player RPG state (discoveries, quests, stats) for project + seed."""
    try:
        return _service().save_rpg_state(
            project_id=request.project_id,
            seed=request.seed,
            state=request.state,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/rpg-state/load")
def load_rpg_state(request: RpgStateLoadRequest) -> dict[str, Any]:
    """Load player RPG state (discoveries, quests, stats) for project + seed."""
    try:
        return _service().load_rpg_state(
            project_id=request.project_id,
            seed=request.seed,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/artefacts/cloud")
def build_artefact_cloud(request: ArtefactCloudRequest) -> dict[str, Any]:
    """Build the 3D coordinate cloud of RPG artefacts, lores, factions & quests."""
    try:
        return _service().build_artefact_cloud(
            request.world,
            max_artefacts=request.max_artefacts,
            include_hidden=request.include_hidden,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/artefacts/trigger")
def trigger_artefacts(request: ArtefactTriggerRequest) -> dict[str, Any]:
    """Evaluate player proximity or interaction triggers against the artefact cloud."""
    try:
        return _service().trigger_artefacts(
            world=request.world,
            artefacts=[
                a.model_dump() if hasattr(a, "model_dump") else dict(a)
                for a in (request.artefacts or [])
            ],
            x=request.x,
            y=request.y,
            player_stats=request.player_stats,
            discovered_ids=request.discovered_ids,
            active_quests=request.active_quests,
            completed_quests=request.completed_quests,
            faction_reputations=request.faction_reputations,
            interact=request.interact,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
            tenant_id=request.tenant_id,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/game-bundle/export")
def export_game_bundle(request: ArtefactCloudRequest) -> dict[str, Any]:
    """Export a self-contained game-ready bundle (spawn plan, artefact cloud, and quests)."""
    try:
        return _service().export_game_bundle(
            request.world,
            max_artefacts=request.max_artefacts,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/game-bundle/export-engine")
def export_engine_package(request: ArtefactCloudRequest) -> dict[str, Any]:
    """Export an engine-ready zip package (bundle, PNGs, manifest, Godot/Unreal adapters)."""
    try:
        return _service().export_engine_package(
            request.world,
            max_artefacts=request.max_artefacts,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/encounters")
def direct_encounters(request: EncounterRequest) -> dict[str, Any]:
    """Direct dynamic encounters from world data (markers, zones, hostile factions, markets)."""
    try:
        return _service().direct_encounters(
            request.world,
            hostile_factions=request.hostile_factions,
            max_encounters=request.max_encounters,
            time_hours=request.time_hours,
            reputation=request.reputation,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


def _run_rpg_system(feature: str, request: RpgSystemRequest) -> dict[str, Any]:
    try:
        return _service().run_rpg_system(
            feature,
            world=request.world,
            state=request.state,
            payload=request.payload,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/worlds/combat/resolve")
def rpg_combat_resolve(request: RpgSystemRequest) -> dict[str, Any]:
    """Resolve combat stats (hp, attack, defense, damage rolls, outcome)."""
    return _run_rpg_system("stats_combat", request)


@router.post("/worlds/inventory/action")
def rpg_inventory_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Inventory actions: add, remove, equip, unequip, summary."""
    return _run_rpg_system("inventory", request)


@router.post("/worlds/crafting/action")
def rpg_crafting_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Crafting actions: resource nodes, recipes, craft."""
    return _run_rpg_system("crafting", request)


@router.post("/worlds/skills/action")
def rpg_skills_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Skills actions: tree, spend, check, award_xp."""
    return _run_rpg_system("skills", request)


@router.post("/worlds/survival/tick")
def rpg_survival_tick(request: RpgSystemRequest) -> dict[str, Any]:
    """Survival tick: hunger, stamina, temperature effects, buffs/debuffs."""
    return _run_rpg_system("survival", request)


@router.post("/worlds/stealth/detect")
def rpg_stealth_detect(request: RpgSystemRequest) -> dict[str, Any]:
    """Stealth detection: vision cones, range, cover, sneak."""
    return _run_rpg_system("stealth", request)


@router.post("/worlds/economy/action")
def rpg_economy_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Economy actions: market stock and buy/sell trade."""
    return _run_rpg_system("economy", request)


@router.post("/worlds/companions/action")
def rpg_companions_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Companion actions: recruit, order, party, roles."""
    return _run_rpg_system("companions", request)


@router.post("/worlds/law/action")
def rpg_law_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Bounty/law actions: crime, react, pay_fine, serve, dispatch."""
    return _run_rpg_system("bounty_law", request)


@router.post("/worlds/travel/action")
def rpg_travel_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Fast-travel actions: list, auto_build, unlock, plan."""
    return _run_rpg_system("fast_travel", request)


@router.post("/worlds/slots/action")
def rpg_slots_action(request: RpgSystemRequest) -> dict[str, Any]:
    """Save slot actions: list, save, load, delete."""
    return _run_rpg_system("save_slots", request)


@router.post("/worlds/new-game-plus")
def rpg_new_game_plus(request: RpgSystemRequest) -> dict[str, Any]:
    """Build a New Game Plus state with carry-over bonuses."""
    return _run_rpg_system("new_game_plus", request)


@router.post("/worlds/difficulty/resolve")
def rpg_difficulty_resolve(request: RpgSystemRequest) -> dict[str, Any]:
    """Resolve difficulty multipliers (damage, XP, loot, prices)."""
    return _run_rpg_system("difficulty_mods", request)


@router.post("/rpg/runtime/action")
def rpg_runtime_action(request: RpgRuntimeRequest) -> dict[str, Any]:
    """Run shared runtime helper actions (validate, rest, environment, event, merge)."""
    try:
        return _service().rpg_runtime_action(
            world=request.world,
            state=request.state,
            payload=request.payload,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/rpg/runtime/validate")
def rpg_runtime_validate(request: RpgRuntimeRequest) -> dict[str, Any]:
    """Validate and clamp a runtime snapshot without persisting it."""
    try:
        return _service().rpg_runtime_action(
            world=request.world,
            state=request.state,
            payload={"action": "validate"},
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


@router.post("/rpg/runtime/import")
def rpg_runtime_import(request: RpgRuntimeRequest) -> dict[str, Any]:
    """Import, version-check, migrate and optionally save a runtime snapshot."""
    try:
        return _service().import_rpg_state(
            project_id=request.project_id,
            seed=request.seed,
            state=request.state,
            complexity=request.complexity,
            enabled_features=request.enabled_features,
            disabled_features=request.disabled_features,
        )
    except TerraForgeError as exc:
        raise _http_error(exc) from exc


__all__ = ["router"]
