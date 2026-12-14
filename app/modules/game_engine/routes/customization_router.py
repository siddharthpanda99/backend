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
anything else -> 500.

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
from fastapi import APIRouter, HTTPException

logger = logging.getLogger(__name__)

router = APIRouter(tags=["GameEngine", "Customization"])


def _character_service() -> CharacterCustomizationService:
    return CharacterCustomizationService()


def _weapon_service() -> WeaponCustomizationService:
    return WeaponCustomizationService()


def _vehicle_service() -> VehicleCustomizationService:
    return VehicleCustomizationService()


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
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=503, detail=detail)
    if isinstance(
        exc,
        (
            InvalidArgumentError,
            PresetCodeError,
            CharacterMechanicsError,
            WardrobeError,
            VehicleCustomizationError,
            EquipmentError,
        ),
    ):
        return HTTPException(status_code=400, detail=detail)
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


__all__ = ["router"]
