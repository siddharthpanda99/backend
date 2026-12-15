"""Character body-builder preset routes — thin HTTP transport (rule 07).

Mounted under the existing ``/character-studio`` router (no new
``ROUTER_DEFINITIONS`` entry, spec §3.2); effective prefix
``/api/v1/character-studio/body-builder``. Handlers only parse, call ONE
``BodyPresetService`` method, and translate typed errors:
FEATURE_DISABLED -> 404 (UI-surface precedent, spec §8.2),
NOT_FOUND -> 404, CONFLICT -> 409, UNSUPPORTED -> 501 (typed stub with
report shape), INVALID -> 400.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException

from common_lib.modules.image_processing.character_studio.body_preset_service import (
    BodyPresetService,
)
from common_lib.modules.image_processing.character_studio.exceptions import (
    CharacterFeatureDisabledError,
    CharacterStudioError,
    CharacterUnsupportedError,
)
from common_lib.modules.image_processing.character_studio.schemas import (
    BodyPresetFromShape,
    BodyPresetImport,
    BodyPresetTransfer,
    CharacterBodyPresetCreate,
    CharacterBodyPresetUpdate,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["character-studio", "body-builder"])


def _service() -> BodyPresetService:
    return BodyPresetService()


def _http_error(exc: Exception) -> HTTPException:
    if isinstance(exc, CharacterUnsupportedError):
        return HTTPException(
            status_code=501,
            detail={"error": exc.message, "details": exc.details, "code": exc.code},
        )
    if isinstance(exc, CharacterFeatureDisabledError):
        return HTTPException(
            status_code=404,
            detail={"error": exc.message, "details": exc.details, "code": exc.code},
        )
    if isinstance(exc, CharacterStudioError):
        status = {
            CharacterStudioError.NOT_FOUND: 404,
            CharacterStudioError.CONFLICT: 409,
            CharacterStudioError.INVALID: 400,
            CharacterStudioError.FEATURE_DISABLED: 404,
            CharacterStudioError.UNSUPPORTED: 501,
        }.get(exc.code, 400)
        return HTTPException(
            status_code=status,
            detail={"error": exc.message, "details": exc.details, "code": exc.code},
        )
    logger.exception("body-builder preset route failed")
    return HTTPException(status_code=500, detail={"error": str(exc)})


@router.post("/presets", status_code=201)
def create_body_preset(request: CharacterBodyPresetCreate) -> dict[str, Any]:
    """Create a user body preset (floats sparse JSON, profile FK-by-value)."""
    try:
        data = request.model_dump()
        tenant_id = data.pop("tenant_id", "default")
        return _service().create_preset(tenant_id=tenant_id, **data)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/presets")
def list_body_presets(
    character_id: str | None = None,
    profile_id: str | None = None,
    source_kind: str | None = None,
    tenant_id: str = "default",
    limit: int = 200,
    offset: int = 0,
) -> dict[str, Any]:
    """List body presets with optional character/profile/source filters."""
    try:
        return _service().list_presets(
            character_id=character_id,
            profile_id=profile_id,
            source_kind=source_kind,
            tenant_id=tenant_id,
            limit=limit,
            offset=offset,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/presets/by-character/{character_id}")
def list_presets_by_character(
    character_id: str, tenant_id: str = "default", limit: int = 200, offset: int = 0
) -> dict[str, Any]:
    """List body presets for one character."""
    try:
        return _service().list_presets_by_character(
            character_id, tenant_id=tenant_id, limit=limit, offset=offset
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/presets/from-shape", status_code=201)
def create_preset_from_shape(request: BodyPresetFromShape) -> dict[str, Any]:
    """Create a preset bound to a shape-library entry (generated_shape)."""
    try:
        data = request.model_dump()
        tenant_id = data.pop("tenant_id", "default")
        return _service().create_preset_from_shape(tenant_id=tenant_id, **data)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/presets/import", status_code=201)
def import_body_preset(request: BodyPresetImport) -> dict[str, Any]:
    """Import a canonical §5.4 preset document (unknown keys preserved)."""
    try:
        return _service().import_preset(
            request.document,
            name=request.name,
            character_id=request.character_id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/presets/{preset_id}")
def get_body_preset(preset_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Get one body preset by id."""
    try:
        return _service().get_preset(preset_id, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.patch("/presets/{preset_id}")
def update_body_preset(
    preset_id: str, request: CharacterBodyPresetUpdate
) -> dict[str, Any]:
    """Patch preset fields (sliders revalidated; unknown keys rejected)."""
    try:
        data = request.model_dump(exclude_unset=True)
        tenant_id = data.pop("tenant_id", "default")
        # Pydantic field is `metadata`; service maps it to the `meta` column.
        return _service().update_preset(preset_id, tenant_id=tenant_id, **data)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.delete("/presets/{preset_id}")
def delete_body_preset(preset_id: str, tenant_id: str = "default") -> dict[str, Any]:
    """Hard-delete one body preset."""
    try:
        return _service().delete_preset(preset_id, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/presets/{preset_id}/duplicate", status_code=201)
def duplicate_body_preset(
    preset_id: str,
    name: str | None = None,
    character_id: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Duplicate a preset (source_preset_id records the origin)."""
    try:
        return _service().duplicate_preset(
            preset_id, name=name, character_id=character_id, tenant_id=tenant_id
        )
    except Exception as exc:
        raise _http_error(exc) from exc


@router.get("/presets/{preset_id}/export")
def export_body_preset(
    preset_id: str, format: str = "json", tenant_id: str = "default"
) -> dict[str, Any]:
    """Export canonical JSON document (CHAR1 only when a code is stored)."""
    try:
        return _service().export_preset(preset_id, format=format, tenant_id=tenant_id)
    except Exception as exc:
        raise _http_error(exc) from exc


@router.post("/presets/{preset_id}/transfer", status_code=201)
def transfer_body_preset(preset_id: str, request: BodyPresetTransfer) -> dict[str, Any]:
    """Concept-keyed cross-profile transfer with per-key report.

    Missing target snapshot -> typed 501 with the report shape (the port
    lookup is the only concept source; no silent generic mapping).
    """
    try:
        return _service().transfer_preset(
            preset_id,
            target_profile_id=request.target_profile_id,
            target_profile_rev=request.target_profile_rev,
            target_base_body_id=request.target_base_body_id,
            target_sex=request.target_sex,
            name=request.name,
            character_id=request.character_id,
            tenant_id=request.tenant_id,
        )
    except Exception as exc:
        raise _http_error(exc) from exc


__all__ = ["router"]
