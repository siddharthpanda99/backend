"""Main backend — Layout Preset + Profile REST API.

Endpoints (under /api/v1/layouts):

  # Layout presets
  GET    /api/v1/layouts                  list (built-in + user)
  GET    /api/v1/layouts/{layout_id}      get one
  POST   /api/v1/layouts                  create custom
  PUT    /api/v1/layouts/{layout_id}      update custom
  DELETE /api/v1/layouts/{layout_id}      delete custom (built-ins protected)
  POST   /api/v1/layouts/{layout_id}/apply   return the preset for callers
  POST   /api/v1/layouts/render-cli          render preset as Rich CLI

  # Layout profiles (multi-page configs)
  GET    /api/v1/layouts/profiles/all      list (built-in + user)
  GET    /api/v1/layouts/profiles/{id}     get one
  POST   /api/v1/layouts/profiles          create custom
  PUT    /api/v1/layouts/profiles/{id}     update custom
  DELETE /api/v1/layouts/profiles/{id}     delete custom
  POST   /api/v1/layouts/profiles/{id}/apply   return the profile + first layout

Custom layouts/profiles are persisted to the data_storage DB
(tables: agentic_layout_presets, agentic_layout_profiles) so
they survive server restarts. Built-ins are always returned from
in-memory BUILTIN_PRESETS / BUILTIN_PROFILES.

G1: this module is transport only. All preset/profile logic lives in
``common_lib.modules.core_infrastructure.layout.service.LayoutService``
(so the CLI can call it in-process); handlers parse input, delegate
to one service method, and translate typed errors to HTTP codes.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request

from common_lib.modules.core_infrastructure.layout import (
    LayoutPreset,
    deserialise,
)
from common_lib.modules.core_infrastructure.layout.preferences import (
    ensure_user_preferences_table,
    get_preference,
    set_preference,
)
from common_lib.modules.core_infrastructure.layout.service import (
    LayoutConflictError,
    LayoutError,
    LayoutForbiddenError,
    LayoutNotFoundError,
    LayoutService,
    ensure_tables_once,
    get_layout_db_session,
    is_builtin_layout,
)
from common_lib.modules.core_infrastructure.layout.storage import LayoutVersionRecord
from common_lib.modules.core_infrastructure.layout.versioning import (
    diff_dicts,
    diff_summary,
    diff_to_human,
)

logger = logging.getLogger(__name__)
# The mount prefix ("/layouts") is supplied by ROUTER_DEFINITIONS in
# app/core/routers.py. Do not hardcode "/api/v1" here — the API version prefix
# is already applied by register_routers, so a self-prefix produced paths like
# /api/v1/layouts/api/v1/layouts/... and left the real paths unserved.
router = APIRouter(tags=["layouts"])


# ── Auth stub ──────────────────────────────────────────────────


def _current_user_id(request: Request) -> str:
    """Stub: read user id from headers, default to 'default-user'."""
    return request.headers.get("x-user-id", "default-user")


def _service(request: Request) -> LayoutService:
    return LayoutService(user_id=_current_user_id(request))


def _translate(exc: LayoutError) -> HTTPException:
    if isinstance(exc, LayoutNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, LayoutConflictError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, LayoutForbiddenError):
        return HTTPException(status_code=403, detail=exc.message)
    return HTTPException(status_code=500, detail=exc.message)


# ── Request/response models ────────────────────────────────────

from pydantic import BaseModel, Field


class CreateLayoutRequest(BaseModel):
    id: str | None = Field(None, description="Optional id; auto-generated if missing")
    name: str
    description: str = ""
    category: str = "general"
    icon: str | None = None
    tabs: list[dict[str, Any]] = Field(default_factory=list)
    dock_tree: dict[str, Any] | None = None
    theme: dict[str, Any] = Field(default_factory=dict)


class UpdateLayoutRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    category: str | None = None
    icon: str | None = None
    tabs: list[dict[str, Any]] | None = None
    dock_tree: dict[str, Any] | None = None
    theme: dict[str, Any] | None = None


class CreateProfileRequest(BaseModel):
    id: str | None = None
    name: str
    description: str = ""
    icon: str | None = None
    pages: list[dict[str, Any]] = Field(
        default_factory=list,
        description="List of {id, label, icon?, layout_id} dicts",
    )
    active_page_id: str | None = None


class UpdateProfileRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    icon: str | None = None
    pages: list[dict[str, Any]] | None = None
    active_page_id: str | None = None


class RenderCliRequest(BaseModel):
    layout_id: str
    width: int | None = None
    height: int | None = None


# ═══════════════════════════════════════════════════════════════════
#  Layout Preset Endpoints
# ═══════════════════════════════════════════════════════════════════


@router.on_event("startup")
async def _on_startup():
    ensure_tables_once()


@router.get("")
async def list_layouts(
    request: Request,
    category: str | None = None,
) -> dict[str, Any]:
    return _service(request).list_presets(category=category)


@router.get("/{layout_id}")
async def get_layout(request: Request, layout_id: str) -> dict[str, Any]:
    try:
        return _service(request).get_preset(layout_id)
    except LayoutError as e:
        raise _translate(e) from e


@router.post("")
async def create_layout(request: Request, body: CreateLayoutRequest) -> dict[str, Any]:
    try:
        return _service(request).create_preset(body.model_dump())
    except LayoutError as e:
        raise _translate(e) from e


@router.put("/{layout_id}")
async def update_layout(
    request: Request, layout_id: str, body: UpdateLayoutRequest
) -> dict[str, Any]:
    try:
        return _service(request).update_preset(
            layout_id, body.model_dump(exclude_unset=True)
        )
    except LayoutError as e:
        raise _translate(e) from e


@router.delete("/{layout_id}")
async def delete_layout(request: Request, layout_id: str) -> dict[str, Any]:
    try:
        return _service(request).delete_preset(layout_id)
    except LayoutError as e:
        raise _translate(e) from e


@router.post("/{layout_id}/apply")
async def apply_layout(request: Request, layout_id: str) -> dict[str, Any]:
    try:
        return _service(request).apply_preset(layout_id)
    except LayoutError as e:
        raise _translate(e) from e


@router.post("/render-cli")
async def render_cli(request: Request, body: RenderCliRequest) -> dict[str, Any]:
    try:
        return _service(request).render_cli(
            body.layout_id, width=body.width, height=body.height
        )
    except LayoutError as e:
        raise _translate(e) from e


# ═══════════════════════════════════════════════════════════════════
#  Layout Profile Endpoints
# ═══════════════════════════════════════════════════════════════════


@router.get("/profiles/all")
async def list_profiles(request: Request) -> dict[str, Any]:
    return _service(request).list_profiles()


@router.get("/profiles/{profile_id}")
async def get_profile(request: Request, profile_id: str) -> dict[str, Any]:
    try:
        return _service(request).get_profile(profile_id)
    except LayoutError as e:
        raise _translate(e) from e


@router.post("/profiles")
async def create_profile(
    request: Request, body: CreateProfileRequest
) -> dict[str, Any]:
    try:
        return _service(request).create_profile(body.model_dump())
    except LayoutError as e:
        raise _translate(e) from e


@router.put("/profiles/{profile_id}")
async def update_profile(
    request: Request, profile_id: str, body: UpdateProfileRequest
) -> dict[str, Any]:
    try:
        return _service(request).update_profile(
            profile_id, body.model_dump(exclude_unset=True)
        )
    except LayoutError as e:
        raise _translate(e) from e


@router.delete("/profiles/{profile_id}")
async def delete_profile(request: Request, profile_id: str) -> dict[str, Any]:
    try:
        return _service(request).delete_profile(profile_id)
    except LayoutError as e:
        raise _translate(e) from e


@router.post("/profiles/{profile_id}/apply")
async def apply_profile(request: Request, profile_id: str) -> dict[str, Any]:
    """Apply a profile. Returns the profile + the active layout."""
    try:
        return _service(request).apply_profile(profile_id)
    except LayoutError as e:
        raise _translate(e) from e


# ═══════════════════════════════════════════════════════════════════
#  Per-user default profile
# ═══════════════════════════════════════════════════════════════════


class SetDefaultProfileRequest(BaseModel):
    profile_id: str = Field(..., description="Profile id (built-in or user)")


@router.on_event("startup")
async def _on_startup_prefs():
    try:
        ensure_user_preferences_table()
    except Exception as e:
        logger.warning(f"Could not ensure user_preferences table: {e}")


@router.get("/me/default-profile")
async def get_my_default_profile(request: Request) -> dict[str, Any]:
    """Return the current user's default profile id (or empty)."""
    user_id = _current_user_id(request)
    profile_id = get_preference(user_id, "default_profile_id", "")
    return {
        "user_id": user_id,
        "default_profile_id": profile_id or "",
    }


@router.put("/me/default-profile")
async def set_my_default_profile(
    request: Request, body: SetDefaultProfileRequest
) -> dict[str, Any]:
    """Set the current user's default profile.

    Once set, ChatView will automatically pick this profile up
    on every mount. Users can change it at any time.
    """
    user_id = _current_user_id(request)
    svc = _service(request)
    try:
        svc.get_profile(body.profile_id)
    except LayoutNotFoundError:
        raise HTTPException(
            status_code=404,
            detail=f"profile '{body.profile_id}' not found",
        ) from None
    set_preference(user_id, "default_profile_id", body.profile_id)
    return {
        "user_id": user_id,
        "default_profile_id": body.profile_id,
    }


@router.delete("/me/default-profile")
async def clear_my_default_profile(request: Request) -> dict[str, Any]:
    """Clear the current user's default profile."""
    user_id = _current_user_id(request)
    set_preference(user_id, "default_profile_id", "")
    return {"user_id": user_id, "default_profile_id": ""}


@router.get("/{layout_id}/history")
async def get_layout_history(request: Request, layout_id: str) -> dict[str, Any]:
    """Return the version history of a layout.

    Newest first. Each entry is a snapshot of the layout at that
    point in time plus a short change summary.
    """
    # Built-ins don't have history
    if is_builtin_layout(layout_id):
        return {
            "layout_id": layout_id,
            "history": [],
            "note": "built-in layouts are versioned with the platform",
        }
    with get_layout_db_session() as s:
        if s is None:
            return {"layout_id": layout_id, "history": []}
        try:
            from sqlmodel import select as _select

            stmt = (
                _select(LayoutVersionRecord)
                .where(LayoutVersionRecord.layout_id == layout_id)
                .order_by(LayoutVersionRecord.version_number.desc())
            )
            records = s.exec(stmt).all()
            return {
                "layout_id": layout_id,
                "history": [
                    {
                        "version": r.version_number,
                        "created_at": r.created_at.isoformat()
                        if r.created_at
                        else None,
                        "created_by": r.created_by,
                        "change_summary": r.change_summary,
                    }
                    for r in records
                ],
            }
        except Exception as e:
            return {"layout_id": layout_id, "history": [], "error": str(e)}


@router.get("/{layout_id}/diff")
async def diff_layout_versions(
    request: Request,
    layout_id: str,
    from_version: int = Query(..., description="Older version number"),
    to_version: int = Query(..., description="Newer version number"),
    format: str = Query("json", description="json | human"),
) -> dict[str, Any]:
    """Diff between two versions of a layout."""
    with get_layout_db_session() as s:
        if s is None:
            raise HTTPException(status_code=503, detail="version history requires DB")
        v_from = s.get(LayoutVersionRecord, (from_version, layout_id))
        v_to = s.get(LayoutVersionRecord, (to_version, layout_id))
        if v_from is None or v_to is None:
            raise HTTPException(
                status_code=404,
                detail=f"versions {from_version}/{to_version} not found",
            )
        before = deserialise(v_from.preset_json, LayoutPreset)
        after = deserialise(v_to.preset_json, LayoutPreset)
    changes = diff_dicts(before.model_dump(), after.model_dump())
    summary = diff_summary(changes)
    if format == "human":
        return {
            "layout_id": layout_id,
            "from_version": from_version,
            "to_version": to_version,
            "summary": summary,
            "human": diff_to_human(changes),
        }
    return {
        "layout_id": layout_id,
        "from_version": from_version,
        "to_version": to_version,
        "summary": summary,
        "changes": [
            {
                "path": c.path,
                "before": c.before,
                "after": c.after,
            }
            for c in changes
        ],
    }


@router.post("/{layout_id}/rollback")
async def rollback_layout(
    request: Request, layout_id: str, body: dict
) -> dict[str, Any]:
    """Roll back to a specific version.

    Reads the snapshot at ``body.version``, re-applies it, and
    creates a new version entry recording the rollback.
    """
    version = body.get("version")
    if version is None:
        raise HTTPException(status_code=400, detail="'version' is required in body")
    if is_builtin_layout(layout_id):
        raise HTTPException(status_code=403, detail="built-in layouts are read-only")
    with get_layout_db_session() as s:
        if s is None:
            raise HTTPException(status_code=503, detail="DB unavailable")
        v = s.get(LayoutVersionRecord, (version, layout_id))
        if v is None:
            raise HTTPException(status_code=404, detail=f"version {version} not found")
        snapshot = deserialise(v.preset_json, LayoutPreset)
    svc = _service(request)
    try:
        saved = svc._save_user_layout(snapshot)  # noqa: SLF001 — same-module seam
    except Exception as e:  # noqa: BLE001
        saved = False
        logger.warning(f"rollback save failed: {e}")
    if not saved:
        raise HTTPException(status_code=500, detail="save failed")
    return {
        "ok": True,
        "layout_id": layout_id,
        "rolled_back_to": version,
    }


__all__ = ["router"]
