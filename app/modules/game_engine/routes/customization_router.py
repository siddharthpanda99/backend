"""Game Engine Customization Routes — thin HTTP transport (rule 07).

Handlers only parse the request, call ONE service method in
``common_lib.modules.game_engine.mechanics.{character,equipment,vehicles}``,
and shape/translate the outcome. Request models are the service-layer
Pydantic models from those service modules (rule 15 contract SSOT);
responses are the services' plain serialisable dicts.

Error mapping at this boundary (rule 10, local copy of the
terraforge_router ``_http_error`` pattern):
``FeatureDisabledError`` -> 503; typed validation errors
(``InvalidArgumentError``, preset-code ``PresetCodeError`` /
``CharacterMechanicsError``, wardrobe ``WardrobeError``, vehicle
``CustomizationError``, equipment ``EquipmentError``) -> 400 with
``{"error", "details"}`` (preset errors also carry ``reason``);
``MorphQuotaError`` -> 429 (generation dispatch quota); anything else
-> 500.

Mounted at prefix ``/game-engine/customization`` by
``ROUTER_DEFINITIONS`` (effective path
``/api/v1/game-engine/customization``), feature flag
``GAME_ENGINE_ENABLED``.
"""

from __future__ import annotations

import logging
from typing import Any

from common_lib.modules.game_engine.exceptions import (
    FeatureDisabledError,
    GameEngineError,
    InvalidArgumentError,
    MorphConflictError,
    MorphFeatureDisabledError,
    MorphNotFoundError,
    MorphNotYetImplementedError,
    MorphPayloadTooLargeError,
    MorphQuotaError,
    MorphValidationError,
)
from common_lib.modules.game_engine.mechanics.character.morph_library.schemas import (
    ArchiveViewerWorkspaceRequest,
    ClipApplyReportRequest,
    ClipCompatReportRequest,
    ConvertAnimationClipRequest,
    ConvertHairGroomRequest,
    CreateGeneratedCharacterRequest,
    CreateViewerWorkspaceRequest,
    DuplicateViewerWorkspaceRequest,
    ExportMorphedRequest,
    FitMorphTargetRequest,
    FitOutfitGarmentRequest,
    GenerateCharacterRequest,
    ImportAnimationClipRequest,
    ImportFromRunRequest,
    PatchPipelineConfigRequest,
    PublishMorphsRequest,
    RegisterBaseBodyRequest,
    RegisterSculptMorphRequest,
    RegisterExistingAssetRequest,
    RegisterGeneratedArtifactRequest,
    RegisterShapeFromGeneratedRequest,
    RegisterShapeRequest,
    RescanCharacterAssetsRequest,
    ResumeGeneratedCharacterRequest,
    RunGeneratedStageRequest,
    SavePipelineConfigRequest,
    UpdateGeneratedCharacterRequest,
    UpdateViewerWorkspaceRequest,
    ValidatePipelineConfigRequest,
    UpsertCharacterAssetRequest,
    ValidateMorphRequest,
    WorkspaceRestoreReportRequest,
    FileBrowserAssetBridgeRequest,
    FileBrowserAssetBridgeResponse,
)
from common_lib.modules.game_engine.feature_flags import (
    GAME_ENGINE_ENABLED,
    GAME_ENGINE_MORPH_LIBRARY,
)
from common_lib.modules.game_engine.mechanics.character.morph_library.ingest import (
    CreatureIngestRequest,
    ingest_glb_bytes,
    manifest_to_dict,
)
from common_lib.modules.game_engine.mechanics.character.morph_library.creature_construction import (
    CreatureConstructionService,
)
from common_lib.modules.game_engine.mechanics.character.morph_library.clips import (
    MorphIntegrationError,
)
from common_lib.modules.game_engine.mechanics.character.morph_library.outfit_conform import (
    OutfitConformError,
)
from common_lib.modules.game_engine.mechanics.character.morph_library.service import (
    MorphLibraryService,
)
from common_lib.modules.game_engine.mechanics.character.outfits.schemas import (
    WardrobeError,
)
from common_lib.modules.game_engine.mechanics.character.schemas import (
    CharacterMechanicsError,
    PresetCodeError,
)
from common_lib.modules.game_engine.mechanics.character.service import (
    ApplyEquipRequest,
    CharacterCustomizationService,
    DecodePresetRequest,
    DyeResolveRequest,
    EncodePresetRequest,
    PreviewEquipRequest,
    RandomizeAppearanceRequest,
    ValidateAppearanceRequest,
)
from common_lib.modules.game_engine.mechanics.equipment.exceptions import EquipmentError
from common_lib.modules.game_engine.mechanics.equipment.service_api import (
    ResolveWeaponBuildRequest,
    ValidateWeaponBuildRequest,
    WeaponCustomizationService,
)
from common_lib.modules.game_engine.mechanics.vehicles.customization import (
    CustomizationError as VehicleCustomizationError,
)
from common_lib.modules.game_engine.mechanics.vehicles.customization_api import (
    ResolveVehiclePaintRequest,
    ValidateVehicleBuildRequest,
    VehicleCustomizationService,
    VehiclePerformanceIndexRequest,
    VehicleRepairQuoteRequest,
)
from common_lib.modules.game_engine.mechanics.creatures.anatomy_registry.service import (
    AnatomyRegistryService,
)
from fastapi import APIRouter, Body, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

logger = logging.getLogger(__name__)

router = APIRouter(tags=["GameEngine", "Customization"])


def _character_service() -> CharacterCustomizationService:
    return CharacterCustomizationService()


def _weapon_service() -> WeaponCustomizationService:
    return WeaponCustomizationService()


def _vehicle_service() -> VehicleCustomizationService:
    return VehicleCustomizationService()


def _morph_service() -> MorphLibraryService:
    return MorphLibraryService()


def _construction_service() -> CreatureConstructionService:
    return CreatureConstructionService()


def _anatomy_service() -> AnatomyRegistryService:
    return AnatomyRegistryService()


def _http_error(exc: Exception) -> HTTPException:
    message = getattr(exc, "message", None) or str(exc)
    details = getattr(exc, "details", None)
    detail: dict[str, Any] = {
        "error": message,
        "details": details if isinstance(details, dict) else {},
    }
    if exc is not None and hasattr(exc, "reason"):
        detail["details"] = {**detail["details"], "reason": exc.reason}  # type: ignore[attr-defined]
        detail["reason"] = exc.reason  # type: ignore[attr-defined]
    if isinstance(exc, (FeatureDisabledError, MorphFeatureDisabledError)):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(exc, MorphNotFoundError):
        return HTTPException(status_code=404, detail=detail)
    if isinstance(exc, MorphConflictError):
        return HTTPException(status_code=409, detail=detail)
    if isinstance(exc, MorphNotYetImplementedError):
        return HTTPException(status_code=501, detail=detail)
    if isinstance(exc, MorphPayloadTooLargeError):
        return HTTPException(status_code=413, detail=detail)
    if isinstance(exc, MorphQuotaError):
        return HTTPException(status_code=429, detail=detail)
    if isinstance(
        exc,
        (
            InvalidArgumentError,
            MorphValidationError,
            OutfitConformError,
            PresetCodeError,
            CharacterMechanicsError,
            WardrobeError,
            VehicleCustomizationError,
            EquipmentError,
        ),
    ):
        return HTTPException(status_code=400, detail=detail)
    if isinstance(exc, MorphIntegrationError):
        return HTTPException(status_code=500, detail=detail)
    if isinstance(exc, GameEngineError):
        return HTTPException(status_code=500, detail=detail)
    return HTTPException(status_code=500, detail={"error": str(exc)})


# ----------------------------------------------------------------------
# Character: appearance + preset codes
# ----------------------------------------------------------------------


@router.post("/character/appearance/validate")
def validate_appearance(request: ValidateAppearanceRequest) -> dict[str, Any]:
    """Clamp an appearance blob; returns {blob, report, profile, ...}."""
    try:
        return _character_service().validate_appearance(
            request.blob,
            request.profile,
            profile_id=request.profile_id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/appearance/preset/encode")
def encode_preset(request: EncodePresetRequest) -> dict[str, Any]:
    """Encode a blob as a CHAR1 code; returns {code, profile_id, ...}."""
    try:
        return _character_service().encode_preset(
            request.blob,
            request.profile,
            profile_id=request.profile_id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/appearance/preset/decode")
def decode_preset(request: DecodePresetRequest) -> dict[str, Any]:
    """Decode a CHAR1 code whole-or-nothing; returns {blob, ...} (400 on CRC/profile errors)."""
    try:
        return _character_service().decode_preset(
            request.code,
            request.profile,
            profile_id=request.profile_id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/appearance/randomize")
def randomize_appearance(request: RandomizeAppearanceRequest) -> dict[str, Any]:
    """Seeded random appearance; returns {blob, seed, profile_id}."""
    try:
        return _character_service().randomize_appearance(
            request.seed,
            request.locks,
            request.profile,
            profile_id=request.profile_id,
            base=request.base,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character: outfits (preview is pure; apply is atomic on a copy)
# ----------------------------------------------------------------------


@router.get("/character/outfits/catalogue")
def outfit_catalogue() -> dict[str, Any]:
    """Demo outfit catalogue {slots, slot_order, defs, sets} for UI pickers."""
    try:
        return _character_service().list_outfit_catalogue()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/outfits/preview-equip")
def preview_equip(request: PreviewEquipRequest) -> dict[str, Any]:
    """Pure equip preview (input never mutated); returns {ok, reasons, resulting_state, set_bonuses, climate_coverage, ...}."""
    try:
        return _character_service().preview_equip(
            request.state,
            request.slot,
            request.item_id,
            outfit_defs=request.outfit_defs,
            set_defs=request.set_defs,
            ambient_temp_c=request.ambient_temp_c,
            wearer_tags=request.wearer_tags,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/outfits/apply-equip")
def apply_equip(request: ApplyEquipRequest) -> dict[str, Any]:
    """Atomic equip; returns resulting_state or 400 with reasons."""
    try:
        return _character_service().apply_equip(
            request.state,
            request.slot,
            request.item_id,
            outfit_defs=request.outfit_defs,
            set_defs=request.set_defs,
            ambient_temp_c=request.ambient_temp_c,
            wearer_tags=request.wearer_tags,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/outfits/dye-resolve")
def dye_resolve(request: DyeResolveRequest) -> dict[str, Any]:
    """Resolve dye for a slot after applying overrides on a copy; returns {slot, instance_id, dye, resulting_state}."""
    try:
        return _character_service().dye_resolve(
            request.state,
            request.slot,
            request.dye,
            outfit_defs=request.outfit_defs,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/outfits/fit")
def fit_outfit_garment(request: FitOutfitGarmentRequest) -> dict[str, Any]:
    """Contour-fit a garment onto a base body (compute-only, no persistence).

    Returns ``FitResult.to_dict()`` verbatim at top level —
    ``{vertexCount, baseIndices, weights, offsets}``. Validation
    failures are typed 400s with ``details.field``; the generation
    flag chain (``GAME_ENGINE_TEXT_TO_3D_GENERATION``) gates the fit
    (503 when off).
    """
    try:
        return _morph_service().fit_outfit_garment(
            request.outfit_positions,
            request.outfit_indices,
            request.base_positions,
            request.base_indices,
            kind=request.kind,
            clearance=request.clearance,
            adherence=request.adherence,
            smooth_iters=request.smooth_iters,
            tenant_id=request.tenant_id,
            operator_id=request.operator_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Weapons
# ----------------------------------------------------------------------


@router.get("/weapons/catalogue")
def weapon_catalogue() -> dict[str, Any]:
    """Weapon catalogue {archetypes, item_defs_by_id, affixes, ...}."""
    try:
        return _weapon_service().list_catalogue()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/weapons/resolve")
def resolve_weapon(request: ResolveWeaponBuildRequest) -> dict[str, Any]:
    """Strict validate+resolve; returns ResolvedStats fields or 400 with reasons."""
    try:
        return _weapon_service().resolve_build(
            request.item_id,
            request.installed,
            request.affix_ids,
            request.context,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/weapons/validate")
def validate_weapon(request: ValidateWeaponBuildRequest) -> dict[str, Any]:
    """Advisory validation (200); returns {valid, ok, reasons, ...}."""
    try:
        return _weapon_service().validate_only(
            request.item_id,
            request.installed,
            request.affix_ids,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Vehicles
# ----------------------------------------------------------------------


@router.get("/vehicles/catalogue")
def vehicle_catalogue() -> dict[str, Any]:
    """Vehicle catalogue {slots, parts, parts_by_slot, preset_builds, paint_catalogue, ...}."""
    try:
        return _vehicle_service().catalogue()
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/vehicles/validate")
def validate_vehicle(request: ValidateVehicleBuildRequest) -> dict[str, Any]:
    """Advisory validation (200); returns {valid, ok, reasons, vehicle, ...}."""
    try:
        return _vehicle_service().validate_build(
            request.vehicle,
            request.installed,
            handling_preset=request.handling_preset,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/vehicles/performance-index")
def vehicle_performance_index(
    request: VehiclePerformanceIndexRequest,
) -> dict[str, Any]:
    """Strict validate + effective handling + PI/class band, or 400 with reasons."""
    try:
        return _vehicle_service().performance_index(
            request.vehicle,
            request.installed,
            request.preset,
            handling_preset=request.handling_preset,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/vehicles/paint/resolve")
def resolve_vehicle_paint(request: ResolveVehiclePaintRequest) -> dict[str, Any]:
    """Resolve a paintjob to cosmetic material params (no stat keys), or 400."""
    try:
        return _vehicle_service().resolve_paint(
            request.paintjob, tenant_id=request.tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/vehicles/repair-quote")
def vehicle_repair_quote(request: VehicleRepairQuoteRequest) -> dict[str, Any]:
    """Repair quote {cost_credits, time_s, condition_after_repair, ...}, or 400."""
    try:
        return _vehicle_service().repair_quote(
            request.hull,
            request.damaged_zones_count,
            request.kind,
            damaged_zones=request.damaged_zones,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: morph library (spec §8.2, P1 foundation)
# ----------------------------------------------------------------------


@router.get("/character/morph-library/base-bodies")
def list_base_bodies(
    sex: str | None = None, status: str | None = None, tenant_id: str | None = None
) -> dict[str, Any]:
    """List registered base bodies."""
    try:
        return _morph_service().list_base_bodies(
            sex=sex, status=status, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/base-bodies")
def register_base_body(request: RegisterBaseBodyRequest) -> dict[str, Any]:
    """Register a base body (GLB probed+copied when mesh_file supplied)."""
    try:
        return _morph_service().register_base_body(
            id=request.id,
            sex=request.sex,
            display_name=request.display_name,
            rig_id=request.rig_id,
            profile_id=request.profile_id,
            mesh_file=request.mesh_file,
            mesh_rel_path=request.mesh_rel_path,
            vertex_count=request.vertex_count,
            face_count=request.face_count,
            topology_fingerprint=request.topology_fingerprint,
            zone_set_id=request.zone_set_id,
            status=request.status,
            meta=request.meta,
            source_generated_character_id=request.source_generated_character_id,
            source_asset_id=request.source_asset_id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/profiles/{profile_id}")
def get_rig_profile(
    profile_id: str, rev: int | None = None, tenant_id: str | None = None
) -> dict[str, Any]:
    """Published rig-profile snapshot by id+rev (hmn001 fallback)."""
    try:
        return _morph_service().get_rig_profile(profile_id, rev, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/profiles/{profile_id}/catalogue")
def get_morph_catalogue(
    profile_id: str, rev: int | None = None, tenant_id: str | None = None
) -> dict[str, Any]:
    """Render-space morph catalogue {profile_id, rev, vertexCount, morphs[]} for a published rev (404 typed when missing)."""
    try:
        return _morph_service().get_morph_catalogue(
            profile_id, rev, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/profiles/{profile_id}/catalogue-metadata")
def get_morph_catalogue_metadata(
    profile_id: str, rev: int | None = None, tenant_id: str | None = None
) -> dict[str, Any]:
    """Light catalogue metadata {profile_id, rev, vertexCount, morphs[]} — no indices/deltas (404 typed when missing)."""
    try:
        return _morph_service().get_morph_catalogue_metadata(
            profile_id, rev, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/profiles/{profile_id}/morphs/{morph_id}/delta")
def get_morph_delta(
    profile_id: str,
    morph_id: str,
    rev: int | None = None,
    base_body_id: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """One morph's sparse delta {id, indices, deltas, normalDeltas} for lazy loading (404 typed when unknown)."""
    try:
        return _morph_service().get_morph_delta(
            morph_id,
            profile_id=profile_id,
            profile_rev=rev,
            base_body_id=base_body_id,
            tenant_id=tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/taxonomy")
def get_morph_taxonomy(tenant_id: str | None = None) -> dict[str, Any]:
    """Taxonomy seed (partial in P1) with concept map."""
    try:
        return _morph_service().get_taxonomy(tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/shapes")
def list_shapes(
    base_body_id: str | None = None,
    status: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """List shape-library entries (failed entries persist as rows)."""
    try:
        return _morph_service().list_shapes(
            base_body_id=base_body_id, status=status, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/shapes/{shape_id}")
def get_shape(shape_id: str, tenant_id: str | None = None) -> dict[str, Any]:
    """Get one shape-library entry."""
    try:
        return _morph_service().get_shape(shape_id, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/shapes/register")
def register_shape(request: RegisterShapeRequest) -> dict[str, Any]:
    """Register a shape from a manual mesh file (prompt mode is a typed P2 stub)."""
    try:
        return _morph_service().register_shape_from_generation(
            display_name=request.display_name,
            prompt=request.prompt,
            input_mode=request.input_mode,
            source_kind=request.source_kind,
            mesh_file=request.mesh_file,
            source_mesh_rel_path=request.source_mesh_rel_path,
            source_generation_ref=request.source_generation_ref,
            generated_character_id=request.generated_character_id,
            base_body_id=request.base_body_id,
            id=request.id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/shapes/{shape_id}/fit")
def fit_morph_target(shape_id: str, request: FitMorphTargetRequest) -> dict[str, Any]:
    """Fit one morph delta (manual correspondence) onto a shape."""
    try:
        return _morph_service().fit_morph_target(
            shape_id,
            request.morph_id,
            target_name=request.target_name,
            region=request.region,
            concept_id=request.concept_id,
            base_body_id=request.base_body_id,
            delta_file=request.delta_file,
            positions_file=request.positions_file,
            base_positions_file=request.base_positions_file,
            method=request.method,
            height_m=request.height_m,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/shapes/{shape_id}/validate")
def validate_morph(shape_id: str, request: ValidateMorphRequest) -> dict[str, Any]:
    """Validate a fitted/direct delta; report persisted on run/shape."""
    try:
        return _morph_service().validate_morph(
            shape_id=shape_id,
            base_body_id=request.base_body_id,
            registration_run_id=request.registration_run_id,
            delta_file=request.delta_file,
            height_m=request.height_m,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/shapes/{shape_id}/publish")
def publish_morphs(shape_id: str, request: PublishMorphsRequest) -> dict[str, Any]:
    """Publish a morph batch as one new profile revision (atomic, approval-gated at node layer)."""
    try:
        return _morph_service().publish_morphs(
            shape_id=shape_id,
            base_body_id=request.base_body_id,
            profile_id=request.profile_id,
            morphs=[m.model_dump(mode="json") for m in request.morphs],
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/export-morphed")
def export_morphed(request: ExportMorphedRequest) -> dict[str, Any]:
    """Export morphed weights (JSON authoritative in P1; GLB is a typed stub)."""
    try:
        return _morph_service().export_morphed_glb(
            base_body_id=request.base_body_id,
            profile_id=request.profile_id,
            weights=request.weights,
            profile_rev=request.profile_rev,
            format=request.format,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: sculpted morphs + named pipeline configs
# ----------------------------------------------------------------------


@router.post("/character/morph-library/sculpt-morphs")
def register_sculpt_morph(request: RegisterSculptMorphRequest) -> dict[str, Any]:
    """Register a browser-sculpted sparse morph (dedupe by content sha; 409 on id conflict)."""
    try:
        return _morph_service().register_sculpt_morph(
            request.base_body_id,
            request.morph_id,
            request.indices,
            request.deltas,
            tenant_id=request.tenant_id,
            operator_id=request.operator_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/sculpt-morphs")
def list_sculpt_morphs(
    base_body_id: str | None = None, tenant_id: str | None = None
) -> dict[str, Any]:
    """List registered sculpt morphs (by base body when given; unknown base is a typed 404)."""
    try:
        return _morph_service().list_sculpt_morphs(
            base_body_id=base_body_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/grooms/convert")
def convert_hair_groom(request: ConvertHairGroomRequest) -> dict[str, Any]:
    """Convert an MPFB groom asset to canonical groom/1 strands+cards JSON.

    File-based (no persistence); returns the hair_groom report verbatim
    — ``{status, out_json, strand_count, card_count, bounds,
    source_asset, format, lane, work_dir}``. Source is ``asset_path``
    OR ``tarball_path`` + ``inner_path`` (typed 400 otherwise); a missing
    asset is a typed 404, an unparsable asset a typed 400, and a missing
    Blender runner (binary lane) a typed 500. Flag-gated by
    ``MORPH_LIBRARY_GROOM_CONVERT`` (503 when off).
    """
    try:
        return _morph_service().convert_hair_groom(
            asset_path=request.asset_path,
            tarball_path=request.tarball_path,
            inner_path=request.inner_path,
            out_json=request.out_json,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/morph-library/pipeline-configs")
def save_pipeline_config(request: SavePipelineConfigRequest) -> dict[str, Any]:
    """Save a named immutable pipeline config (validated; sha-deduped per tenant)."""
    try:
        return _morph_service().save_pipeline_config(
            name=request.name,
            config=request.config,
            config_yaml=request.config_yaml,
            tags=request.tags,
            tenant_id=request.tenant_id,
            operator_id=request.operator_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/pipeline-configs")
def list_pipeline_configs(
    include_archived: bool = False,
    tag: str | None = None,
    q: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """List named pipeline configs (archived excluded unless asked)."""
    try:
        return _morph_service().list_pipeline_configs(
            tenant_id=tenant_id,
            include_archived=include_archived,
            tag=tag,
            q=q,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/pipeline-configs/{config_id}")
def get_pipeline_config(config_id: str, tenant_id: str | None = None) -> dict[str, Any]:
    """Get one named pipeline config (archived rows stay gettable by id)."""
    try:
        return _morph_service().get_pipeline_config(config_id, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.patch("/character/morph-library/pipeline-configs/{config_id}")
def patch_pipeline_config(
    config_id: str, request: PatchPipelineConfigRequest
) -> dict[str, Any]:
    """Patch name/tags/archive only — config content is immutable."""
    try:
        return _morph_service().patch_pipeline_config(
            config_id,
            name=request.name,
            tags=request.tags,
            archived=request.archived,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/morph-library/pipeline-configs/{config_id}/download")
def download_pipeline_config(
    config_id: str, tenant_id: str | None = None
) -> FileResponse:
    """Download the canonical YAML for one named pipeline config (typed 404)."""
    try:
        path = _morph_service().resolve_pipeline_config_file(
            config_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc
    return FileResponse(path, filename=path.name, media_type="text/yaml")


@router.post("/character/pipeline-runs/validate")
def validate_pipeline_config(request: ValidatePipelineConfigRequest) -> dict[str, Any]:
    """Zero-row validation: generation resolution echo (200 advisory on invalid, like weapons validate).

    Flag-off stays a typed 503; config shape errors return
    ``{status:"ok", valid:false, errors:[{message, field, details}]}``
    so callers can render the server error list without parsing
    exception envelopes.
    """
    try:
        return _morph_service().validate_pipeline_config(
            config=request.config,
            config_yaml=request.config_yaml,
            intent=request.intent,
            input_mode=request.input_mode,
            quality_preset=request.quality_preset,
            seed=request.seed,
            pose_preset=request.pose_preset,
            stop_after_stage=request.stop_after_stage,
            breakpoints=request.breakpoints,
            count=request.count,
            seeds=request.seeds,
            tenant_id=request.tenant_id,
        )
    except MorphValidationError as exc:
        details = exc.details if isinstance(exc.details, dict) else {}
        return {
            "status": "ok",
            "valid": False,
            "errors": [
                {
                    "message": exc.message,
                    "field": details.get("field"),
                    "details": details,
                }
            ],
            "resolved_config": None,
            "plan": [],
        }
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: animation clips
# ----------------------------------------------------------------------


@router.get("/character/animation-clips")
def list_animation_clips(
    status: str | None = None, tenant_id: str | None = None
) -> dict[str, Any]:
    """List canonical animation clips."""
    try:
        return _morph_service().list_animation_clips(status=status, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/animation-clips/{clip_id}")
def get_animation_clip(
    clip_id: str, include_tracks: bool = False, tenant_id: str | None = None
) -> dict[str, Any]:
    """Get one canonical clip (tracks opt-in)."""
    try:
        return _morph_service().get_animation_clip(
            clip_id, include_tracks=include_tracks, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/animation-clips/import")
def import_animation_clip(request: ImportAnimationClipRequest) -> dict[str, Any]:
    """Import canonical-clip JSON (sha-dedup 409 per tenant)."""
    try:
        return _morph_service().import_animation_clip(
            canonical_file=request.canonical_file,
            display_name=request.display_name,
            license=request.license,
            source_kind=request.source_kind,
            skeleton_profile=request.skeleton_profile,
            tags=request.tags,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/animation-clips/{clip_id}/archive")
def archive_animation_clip(
    clip_id: str, tenant_id: str | None = None
) -> dict[str, Any]:
    """Archive a canonical clip."""
    try:
        return _morph_service().archive_animation_clip(clip_id, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/animation-clips/{clip_id}/apply-report")
def clip_apply_report(clip_id: str, request: ClipApplyReportRequest) -> dict[str, Any]:
    """Server dry-run retarget coverage report (client executes)."""
    try:
        return _morph_service().clip_apply_report(
            clip_id,
            source_bones=request.source_bones,
            target_bones=request.target_bones,
            bone_map=request.bone_map,
            source_family=request.source_family,
            target_family=request.target_family,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/animation-clips/{clip_id}/compat-report")
def clip_compat_report(
    clip_id: str, request: ClipCompatReportRequest
) -> dict[str, Any]:
    """Clip-vs-target-model fit (target bones probed from the indexed GLB)."""
    try:
        return _morph_service().clip_compat_report(
            clip_id,
            target_asset_id=request.target_asset_id,
            bone_map=request.bone_map,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/animation-clips/{clip_id}/convert")
def convert_animation_clip(
    clip_id: str, request: ConvertAnimationClipRequest
) -> dict[str, Any]:
    """Clip extract/convert lane (canonical_json; clip id, asset id, or source_file)."""
    try:
        return _morph_service().convert_animation_clip(
            clip_id,
            target_format=request.target_format,
            source_file=request.source_file,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: asset index
# ----------------------------------------------------------------------


@router.get("/character/character-assets")
def list_character_assets(
    kind: str | None = None,
    status: str | None = None,
    source_kind: str | None = None,
    q: str | None = None,
    limit: int = 200,
    offset: int = 0,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """Faceted character-asset list (kind/capability/source/status counts)."""
    try:
        return _morph_service().list_character_assets(
            kind=kind,
            status=status,
            source_kind=source_kind,
            q=q,
            limit=limit,
            offset=offset,
            tenant_id=tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/character-assets/{asset_id}")
def get_character_asset(asset_id: str, tenant_id: str | None = None) -> dict[str, Any]:
    """Get one indexed character asset."""
    try:
        return _morph_service().get_character_asset(asset_id, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/character-assets/{asset_id}/file")
def get_character_asset_file(
    asset_id: str, tenant_id: str | None = None
) -> FileResponse:
    """Serve the indexed asset file bytes (traversal-guarded; typed 404)."""
    try:
        path = _morph_service().resolve_character_asset_file(
            asset_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc
    return FileResponse(path, filename=path.name)


@router.get("/character/character-assets/{asset_id}/thumbnail")
def get_character_asset_thumbnail(
    asset_id: str, tenant_id: str | None = None
) -> FileResponse:
    """Serve the indexed preview image, else a structured typed 404."""
    try:
        path = _morph_service().resolve_character_asset_thumbnail(
            asset_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc
    return FileResponse(path, filename=path.name)


@router.get("/character/character-assets/{asset_id}/capabilities")
def get_character_asset_capabilities(
    asset_id: str, tenant_id: str | None = None
) -> dict[str, Any]:
    """Thin-contract capabilities probe {asset_id, sha256, kind, probe, urls, capabilities, preview_status} (typed 404 when unknown)."""
    try:
        return _morph_service().get_character_asset_capabilities(
            asset_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/character-assets")
def upsert_character_asset(request: UpsertCharacterAssetRequest) -> dict[str, Any]:
    """Upsert one character-asset index row (kind/sha/path immutable)."""
    try:
        return _morph_service().upsert_character_asset_index(
            id=request.id,
            kind=request.kind,
            display_name=request.display_name,
            source_kind=request.source_kind,
            rel_path=request.rel_path,
            sha256=request.sha256,
            size_bytes=request.size_bytes,
            license=request.license,
            provenance=request.provenance,
            tags=request.tags,
            spec=request.spec,
            favorite=request.favorite,
            status=request.status,
            skeleton_profile_id=request.skeleton_profile_id,
            skeleton_rig_asset_id=request.skeleton_rig_asset_id,
            base_body_id=request.base_body_id,
            generated_character_id=request.generated_character_id,
            character_id=request.character_id,
            preset_id=request.preset_id,
            clip_name=request.clip_name,
            duration_s=request.duration_s,
            fps=request.fps,
            bone_count=request.bone_count,
            rig_family=request.rig_family,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/character-assets/rescan")
def rescan_character_assets(request: RescanCharacterAssetsRequest) -> dict[str, Any]:
    """Incremental GLB rescan of allowlisted roots (failure rows persisted)."""
    try:
        return _morph_service().rescan_character_assets(
            roots=request.roots, tenant_id=request.tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: viewer workspaces
# ----------------------------------------------------------------------


@router.post("/character/viewer-workspaces")
def create_viewer_workspace(request: CreateViewerWorkspaceRequest) -> dict[str, Any]:
    """Create a server-named viewer workspace (revision-guarded)."""
    try:
        return _morph_service().create_viewer_workspace(
            name=request.name,
            layout=request.layout,
            user_id=request.user_id,
            schema_version=request.schema_version,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/viewer-workspaces")
def list_viewer_workspaces(
    user_id: str | None = None, tenant_id: str | None = None
) -> dict[str, Any]:
    """List viewer workspaces for a tenant/user."""
    try:
        return _morph_service().list_viewer_workspaces(
            user_id=user_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/viewer-workspaces/{workspace_id}")
def get_viewer_workspace(
    workspace_id: str, user_id: str = "anonymous", tenant_id: str | None = None
) -> dict[str, Any]:
    """Get one workspace (cross-owner access is 404)."""
    try:
        return _morph_service().get_viewer_workspace(
            workspace_id, user_id=user_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.put("/character/viewer-workspaces/{workspace_id}")
def update_viewer_workspace(
    workspace_id: str, request: UpdateViewerWorkspaceRequest
) -> dict[str, Any]:
    """Revision-guarded workspace update (409 on stale revision)."""
    try:
        return _morph_service().update_viewer_workspace(
            workspace_id,
            revision=request.revision,
            layout=request.layout,
            name=request.name,
            user_id=request.user_id,
            schema_version=request.schema_version,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.patch("/character/viewer-workspaces/{workspace_id}/archive")
def archive_viewer_workspace(
    workspace_id: str, request: ArchiveViewerWorkspaceRequest
) -> dict[str, Any]:
    """Archive a viewer workspace."""
    try:
        return _morph_service().archive_viewer_workspace(
            workspace_id,
            user_id=request.user_id,
            revision=request.revision,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/viewer-workspaces/{workspace_id}/duplicate")
def duplicate_viewer_workspace(
    workspace_id: str, request: DuplicateViewerWorkspaceRequest
) -> dict[str, Any]:
    """Duplicate a viewer workspace under a fresh unique name."""
    try:
        return _morph_service().duplicate_viewer_workspace(
            workspace_id,
            user_id=request.user_id,
            name=request.name,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/viewer-workspaces/{workspace_id}/restore-report")
def workspace_restore_report(
    workspace_id: str, request: WorkspaceRestoreReportRequest
) -> dict[str, Any]:
    """Restore report comparing saved shas/revs against current assets."""
    try:
        return _morph_service().workspace_restore_report(
            workspace_id, user_id=request.user_id, tenant_id=request.tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: generated characters (spec §3.3/§5.1, P1.5)
# ----------------------------------------------------------------------


@router.post("/character/morph-library/taxonomy/seed")
def seed_morph_taxonomy(tenant_id: str | None = None) -> dict[str, Any]:
    """Validate the names-only taxonomy seed (publishes nothing)."""
    try:
        return _morph_service().seed_taxonomy(tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/generated-characters")
def create_generated_character(
    request: CreateGeneratedCharacterRequest,
) -> dict[str, Any]:
    """Create a generated-character lineage anchor (no dispatch)."""
    try:
        return _morph_service().create_generated_character(
            id=request.id,
            operator_id=request.operator_id,
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            seed=request.seed,
            quality_preset=request.quality_preset,
            shape_model=request.shape_model,
            reference_image_ref=request.reference_image_ref,
            reference_image_sha256=request.reference_image_sha256,
            pipeline_name=request.pipeline_name,
            pipeline_version=request.pipeline_version,
            backend=request.backend,
            generation_job_id=request.generation_job_id,
            generation_status=request.generation_status,
            qa_status=request.qa_status,
            rig_status=request.rig_status,
            projection_status=request.projection_status,
            character_id=request.character_id,
            prompt_source_preset_id=request.prompt_source_preset_id,
            stage_params=request.stage_params,
            environment=request.environment,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/generated-characters")
def list_generated_characters(
    status: str | None = None,
    generation_status: str | None = None,
    qa_status: str | None = None,
    character_id: str | None = None,
    limit: int = 200,
    offset: int = 0,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """List generated-character lineage rows (failed rows included)."""
    try:
        return _morph_service().list_generated_characters(
            status=status,
            generation_status=generation_status,
            qa_status=qa_status,
            character_id=character_id,
            limit=limit,
            offset=offset,
            tenant_id=tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/generated-characters/{generated_character_id}")
def get_generated_character(
    generated_character_id: str, tenant_id: str | None = None
) -> dict[str, Any]:
    """Get one generated lineage with artifact child rows."""
    try:
        return _morph_service().get_generated_character(
            generated_character_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.patch("/character/generated-characters/{generated_character_id}")
def update_generated_character(
    generated_character_id: str, request: UpdateGeneratedCharacterRequest
) -> dict[str, Any]:
    """Patch status axes / character link / QA report on a lineage row."""
    try:
        updates = request.model_dump(exclude_unset=True)
        tenant_id = updates.pop("tenant_id", None)
        return _morph_service().update_generated_character(
            generated_character_id, tenant_id=tenant_id, **updates
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/generated-characters/{generated_character_id}/validate")
def validate_generated_character(
    generated_character_id: str, tenant_id: str | None = None
) -> dict[str, Any]:
    """QA-validate artifacts (sha/probe); persists qa_status + qa_report."""
    try:
        return _morph_service().validate_generated_character(
            generated_character_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/generated-characters/{generated_character_id}/artifacts")
def register_generated_artifact(
    generated_character_id: str, request: RegisterGeneratedArtifactRequest
) -> dict[str, Any]:
    """Record one per-stage artifact file (sha/size/GLB probe counts)."""
    try:
        return _morph_service().register_generated_artifact(
            generated_character_id,
            stage=request.stage,
            file_path=request.file_path,
            rel_path=request.rel_path,
            status=request.status,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/generated-characters/{generated_character_id}/artifacts")
def list_generated_artifacts(
    generated_character_id: str, tenant_id: str | None = None
) -> dict[str, Any]:
    """List artifact child rows for a generated lineage."""
    try:
        return _morph_service().list_generated_artifacts(
            generated_character_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/generated-characters/{generated_character_id}/register-shape")
def register_shape_from_generated(
    generated_character_id: str, request: RegisterShapeFromGeneratedRequest
) -> dict[str, Any]:
    """Register a shape from this lineage's mesh artifact (manual path)."""
    try:
        return _morph_service().register_shape_from_generated_character(
            generated_character_id,
            display_name=request.display_name,
            base_body_id=request.base_body_id,
            mesh_file=request.mesh_file,
            artifact_id=request.artifact_id,
            stage=request.stage,
            id=request.id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/generated-characters/generate", status_code=202)
def generate_character(request: GenerateCharacterRequest) -> dict[str, Any]:
    """Dispatch async character generation (202 queued; poll the lineage GET)."""
    try:
        return _morph_service().dispatch_generation(
            input_mode=request.input_mode,
            prompt=request.prompt,
            negative_prompt=request.negative_prompt,
            image_asset_id=request.image_asset_id,
            seed=request.seed,
            quality_preset=request.quality_preset,
            intent=request.intent,
            sex=request.sex,
            base_body_id=request.base_body_id,
            pose_preset=request.pose_preset,
            tenant_id=request.tenant_id,
            operator_id=request.operator_id,
            inputs=request.inputs,
            config=request.config,
            config_id=request.config_id,
            stop_after_stage=request.stop_after_stage,
            breakpoints=request.breakpoints or None,
            count=request.count,
            seeds=request.seeds,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post(
    "/character/generated-characters/{generated_character_id}/run-stage",
    status_code=202,
)
def run_generated_stage(
    generated_character_id: str, request: RunGeneratedStageRequest
) -> dict[str, Any]:
    """Run one plan stage async on a lineage (202 queued job)."""
    try:
        return _morph_service().dispatch_run_stage(
            generated_character_id,
            stage=request.stage,
            params=request.params,
            tenant_id=request.tenant_id,
            breakpoint_after=request.breakpoint_after,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post(
    "/character/generated-characters/{generated_character_id}/resume",
    status_code=202,
)
def resume_generated_character(
    generated_character_id: str, request: ResumeGeneratedCharacterRequest
) -> dict[str, Any]:
    """Resume a paused stage plan with selections (202 queued job)."""
    try:
        return _morph_service().dispatch_resume(
            generated_character_id,
            stop_after_stage=request.stop_after_stage,
            selections=request.selections,
            config=request.config,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: asset ingest (upload/register/import, §3.7)
# ----------------------------------------------------------------------


@router.post("/character/character-assets/upload")
async def upload_character_asset(
    file: UploadFile = File(...),
    kind: str = Form("mesh"),
    display_name: str = Form(""),
    license: str = Form(""),
    tenant_id: str | None = Form(None),
) -> dict[str, Any]:
    """Multipart upload: sha dedup 409, per-kind caps 413, sha-addressed store."""
    try:
        data = await file.read()
        return _morph_service().upload_character_asset(
            data=data,
            filename=file.filename or "",
            kind=kind,
            display_name=display_name,
            license=license,
            tenant_id=tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/character-assets/register-existing")
def register_existing_character_asset(
    request: RegisterExistingAssetRequest,
) -> dict[str, Any]:
    """Register an existing allowlisted file in place (no copy)."""
    try:
        return _morph_service().register_existing_character_asset(
            rel_path=request.rel_path,
            kind=request.kind,
            display_name=request.display_name,
            license=request.license,
            tags=request.tags,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/character-assets/import-from-run")
def import_character_assets_from_run(request: ImportFromRunRequest) -> dict[str, Any]:
    """Import GLBs from a run dir bound by manifest.json (sha-verified)."""
    try:
        return _morph_service().import_character_assets_from_run(
            run_dir=request.run_dir,
            manifest_path=request.manifest_path,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/character-assets/bridge-from-file-browser")
async def bridge_character_asset_from_file_browser(
    request: FileBrowserAssetBridgeRequest,
) -> dict[str, Any]:
    """Bridge a file from file_browser into the character asset library.

    Takes a file_id from the file_browser, downloads the file, and registers
    it as a character asset in the morph library. This bridges the file_browser
    storage with the character asset library.
    """
    try:
        # Get the file from file_browser
        from common_lib.modules.file_system.services.file_ops import get_file

        file_record = get_file(request.file_id)
        if not file_record:
            raise MorphNotFoundError(
                f"File not found in file_browser: {request.file_id}"
            )

        # Read the file data
        storage_path = file_record.storage_path or file_record.path
        if not storage_path:
            raise MorphValidationError("File has no storage path", field="file_id")

        # Read the file data
        import os

        if not os.path.exists(storage_path):
            raise MorphNotFoundError(f"File not found on disk: {storage_path}")

        with open(storage_path, "rb") as f:
            data = f.read()

        # Upload to morph library
        return _morph_service().upload_character_asset(
            data=data,
            filename=file_record.name,
            kind=request.kind,
            display_name=request.display_name,
            license=request.license,
            tags=request.tags,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/creatures/ingest")
def ingest_creature_glb(request: CreatureIngestRequest) -> dict[str, Any]:
    """Ingest a base64-encoded GLB into a deterministic CreatureAssetManifest.

    Read-only analysis: mesh/triangle counts, bounds, skeleton, morph targets,
    materials, and a NATIVE|ADAPTABLE|STRUCTURAL compatibility classification
    with machine-readable reasons (UCCS §4.3). Mirrors the
    ``game_engine.ingest_glb`` @node wrapper so HTTP and agent surfaces stay
    in sync (rule 15). Gated by the GAME_ENGINE_ENABLED master flag.
    """
    if not GAME_ENGINE_ENABLED.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_ENABLED.name))
    import base64

    try:
        data = base64.b64decode(request.glb_b64, validate=True)
    except Exception as exc:  # noqa: BLE001
        raise _http_error(
            InvalidArgumentError(
                f"invalid base64 glb_b64: {exc}",
                field="glb_b64",
                details={"code": "ASSET_FORMAT_UNSUPPORTED"},
            )
        ) from exc
    try:
        manifest = ingest_glb_bytes(
            data,
            source_uri=request.source_uri,
            asset_version=request.asset_version,
            pipeline_version=request.pipeline_version,
            asset_id=request.asset_id,
            coordinate_system=request.coordinate_system,
            units=request.units,
        )
    except Exception as exc:
        raise _http_error(exc) from exc
    return {"status": "ok", "manifest": manifest_to_dict(manifest)}


@router.post("/character/creatures/transfer-and-register")
def transfer_and_register_creature_morphs(request: Any = Body(...)) -> dict[str, Any]:
    """Transfer source morphs onto a target mesh, gate on coverage, and
    register passing morphs as sculpt morphs on the target base body.

    Mirrors the ``game_engine.transfer_morphs`` @node wrapper (rule 15
    contract parity). Gated by ``GAME_ENGINE_MORPH_LIBRARY`` (parent of
    ``GAME_ENGINE_ENABLED``).
    """
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _construction_service()
        return service.transfer_and_register(
            target_base_body_id=request.get("target_base_body_id", ""),
            target_positions=request.get("target_positions", []),
            target_indices=request.get("target_indices"),
            source_positions=request.get("source_positions", []),
            source_indices=request.get("source_indices"),
            morph_deltas=request.get("morph_deltas", {}) or {},
            gate=float(request.get("gate", 0.6)),
            align=bool(request.get("align", True)),
            tenant_id=request.get("tenant_id"),
            operator_id=request.get("operator_id", ""),
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Anatomy + rig registry (UCCS §5/§7 backend surface)
# ----------------------------------------------------------------------


@router.post("/character/anatomy/plans")
def register_anatomy_plan(request: Any = Body(...)) -> dict[str, Any]:
    """Register an anatomy plan (semantic body plan with parts, landmarks,
    symmetry, articulation, rig requirements).

    Mirrors ``game_engine.register_anatomy_plan`` @node wrapper (rule 15).
    Gated by GAME_ENGINE_ANATOMY_REGISTRY.
    """
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        return service.register_plan(request, tenant_id=request.get("tenant_id"))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/anatomy/plans/{anatomy_id}")
def get_anatomy_plan(
    anatomy_id: str,
    request: Any = Body(None),
) -> dict[str, Any]:
    """Get a registered anatomy plan by id (latest version unless version
    is provided in the body)."""
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        version = request.get("version") if request else None
        return service.get_plan(
            anatomy_id,
            version=version,
            tenant_id=request.get("tenant_id") if request else None,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/anatomy/plans")
def list_anatomy_plans(
    body_plan: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """List registered anatomy plans, optionally filtered by body_plan family."""
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        return service.list_plans(body_plan=body_plan, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/anatomy/rigs")
def register_rig_template(request: Any = Body(...)) -> dict[str, Any]:
    """Register a rig template (skeleton topology, bind pose, semantic map).

    Mirrors ``game_engine.register_rig_template`` @node wrapper (rule 15).
    Gated by GAME_ENGINE_ANATOMY_REGISTRY."""
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        return service.register_template(request, tenant_id=request.get("tenant_id"))
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/anatomy/rigs/{rig_id}")
def get_rig_template(
    rig_id: str,
    request: Any = Body(None),
) -> dict[str, Any]:
    """Get a registered rig template by id (latest version unless version
    is provided in the body)."""
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        version = request.get("version") if request else None
        return service.get_template(
            rig_id,
            version=version,
            tenant_id=request.get("tenant_id") if request else None,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/anatomy/rigs")
def list_rig_templates(
    family: str | None = None,
    tenant_id: str | None = None,
) -> dict[str, Any]:
    """List registered rig templates, optionally filtered by rig family."""
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        return service.list_templates(family=family, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/anatomy/map")
def map_mesh_to_anatomy(request: Any = Body(...)) -> dict[str, Any]:
    """Map source anatomy hints (rig joint names, authored landmarks, vertex
    groups, bounds) onto a registered anatomy plan, producing a semantic map
    with per-part/per-landmark confidence (§5.2 layered mapping).

    Mirrors ``game_engine.map_mesh_to_anatomy`` @node wrapper (rule 15).
    Gated by GAME_ENGINE_ANATOMY_REGISTRY."""
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        return service.map_mesh_to_anatomy(
            anatomy_id=request.get("anatomy_id", ""),
            source_joints=request.get("source_joints"),
            source_landmarks=request.get("source_landmarks"),
            vertex_groups=request.get("vertex_groups"),
            bounds=request.get("bounds"),
            tenant_id=request.get("tenant_id"),
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/anatomy/rigs/{rig_id}/adapt")
def adapt_rig(
    rig_id: str,
    request: Any = Body(...),
) -> dict[str, Any]:
    """Adapt a registered rig template to new proportions (§7.4): apply
    per-joint or global scale factors and/or absolute joint position
    overrides, preserving skeleton hierarchy.

    Mirrors ``game_engine.adapt_rig`` @node wrapper (rule 15).
    Gated by GAME_ENGINE_ANATOMY_REGISTRY."""
    if not GAME_ENGINE_MORPH_LIBRARY.is_enabled(None):
        raise _http_error(MorphFeatureDisabledError(GAME_ENGINE_MORPH_LIBRARY.name))
    try:
        service = _anatomy_service()
        return service.adapt_rig(
            rig_id,
            scale_factors=request.get("scale_factors"),
            joint_positions=request.get("joint_positions"),
            tenant_id=request.get("tenant_id"),
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: any-mesh morph plumbing (browser fit-upload)
# ----------------------------------------------------------------------


@router.post("/character/morph-library/shapes/{shape_id}/fit/upload")
async def fit_morph_target_upload(
    shape_id: str,
    file: UploadFile = File(...),
    morph_id: str = Form(...),
    target_name: str = Form(""),
    region: str = Form("body"),
    concept_id: str | None = Form(None),
    base_body_id: str | None = Form(None),
    height_m: float | None = Form(None),
    tenant_id: str | None = Form(None),
) -> dict[str, Any]:
    """Multipart sparse-delta fit (any-mesh): JSON ``{indices, deltas[flat xyz], normalDeltas?[flat xyz]}`` (<=25MB).

    The client filename is ignored (server-generated work file under
    GENERATED_CONTENT); all fit gates and the response shape are the
    existing ``.../fit`` manual-correspondence lane's. Oversize -> 413,
    malformed/structural JSON -> 400, gate failures -> 400 with the
    persisted failed registration run in the error details.
    """
    try:
        data = await file.read()
        return _morph_service().fit_morph_target_from_upload(
            shape_id,
            morph_id,
            data=data,
            filename=file.filename or "",
            target_name=target_name,
            region=region,
            concept_id=concept_id,
            base_body_id=base_body_id,
            height_m=height_m,
            tenant_id=tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


# ----------------------------------------------------------------------
# Character Body Builder: backend lanes (clip extract/convert-file/tracks,
# preview farm). Request models are router-local (rule 07 API-specific
# schemas); the morph_library/schemas.py SSOT stays untouched this wave.
# ----------------------------------------------------------------------


class ExtractAnimationClipsRequest(BaseModel):
    source_asset_id: str = ""
    clip_name: str | None = None
    clip_names: list[str] | None = None
    tenant_id: str | None = None


class ConvertAnimationFileRequest(BaseModel):
    source_asset_id: str = ""
    target_format: str = "canonical_json"
    tenant_id: str | None = None


class PreviewRequestModel(BaseModel):
    tenant_id: str | None = None
    operator_id: str = ""


@router.post("/character/animation-clips/extract", status_code=202)
def extract_animation_clips(request: ExtractAnimationClipsRequest) -> dict[str, Any]:
    """Extract embedded clips from an indexed asset (sync CPU parse; 202-shaped).

    Runs inline (GLB parse is fast; the result body is the completed
    extraction). FBX source assets dispatch through the Blender lane
    inline as well (lane task timeout 180s) — failures are typed with a
    persisted failed run row, never a fake queue ack.
    """
    try:
        return _morph_service().extract_clips_from_asset(
            request.source_asset_id,
            clip_names=request.clip_names,
            clip_name=request.clip_name,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/character/animation-clips/convert-file", status_code=202)
def convert_animation_file(request: ConvertAnimationFileRequest) -> dict[str, Any]:
    """Convert one indexed clip-source asset file (.bvh/.fbx/.glb/.json) to canonical clips.

    ``.../{clip_id}/convert`` above accepts the same asset id in the
    clip-id slot (adaptive); this explicit form is the file-lane entry.
    """
    try:
        return _morph_service().convert_clip_file(
            request.source_asset_id,
            target_format=request.target_format,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/character/animation-clips/{clip_id}/tracks")
def get_animation_clip_tracks(
    clip_id: str, tenant_id: str | None = None
) -> FileResponse:
    """Serve the canonical tracks JSON bytes for one clip (typed 404)."""
    try:
        path = _morph_service().resolve_animation_clip_tracks_file(
            clip_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc
    return FileResponse(path, filename=path.name, media_type="application/json")


@router.post("/character/character-assets/{asset_id}/preview-request", status_code=202)
def request_character_asset_preview(
    asset_id: str, request: PreviewRequestModel
) -> dict[str, Any]:
    """Queue a farm preview render (202 pending; poll asset GET / thumbnail).

    Deduped by content sha while pending; global/per-user pending caps
    return typed 429. The existing thumbnail route serves the farm
    output once ready (preview_rel_path).
    """
    try:
        return _morph_service().request_asset_preview(
            asset_id,
            tenant_id=request.tenant_id,
            operator_id=request.operator_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


__all__ = ["router"]
