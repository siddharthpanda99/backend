"""Desktop action routes for platform_controls.

Thin transport layer — all business logic lives in
``common_lib.modules.platform_controls.desktop.service.DesktopService``.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.platform_controls.desktop.service import DesktopService

logger = __import__("logging").getLogger(__name__)

router = APIRouter(tags=["Platform Controls — Desktop"])

_service = DesktopService()


class DesktopActionRequest(BaseModel):
    action: str = Field(
        ...,
        description="One of: open_app, open_folder, move, click, double_click, right_click, scroll, press_keys, type_text, label, box, line, copy_region, capture_screen, record_screen, wait.",
    )
    params: dict[str, Any] | None = Field(
        None, description="Action-specific parameters."
    )
    user_id: str = Field("", description="Calling user id (audit).")


class DesktopActionResponse(BaseModel):
    ok: bool
    action: str
    detail: dict[str, Any] | None = None
    error: str | None = None


@router.post(
    "/desktop/action",
    summary="Run a desktop action",
    description="Run one of the 14 Opensky desktop actions (computer use). Feature-flag gated.",
    response_model=DesktopActionResponse,
)
def desktop_action(req: DesktopActionRequest) -> DesktopActionResponse:
    try:
        result = _service.run_action(
            action=req.action,
            params=req.params or {},
            user_id=req.user_id,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("desktop_action endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    if not result.get("ok", False):
        raise HTTPException(
            status_code=400, detail=result.get("error", "desktop action failed")
        )
    return DesktopActionResponse(
        ok=result.get("ok", False),
        action=result.get("action", req.action),
        detail=result.get("detail"),
        error=result.get("error"),
    )


@router.post(
    "/desktop/capture",
    summary="Capture the shared screen",
    description="Capture a picture of the shared screen (≤1440px longest side).",
    response_model=DesktopActionResponse,
)
def desktop_capture() -> DesktopActionResponse:
    try:
        result = _service.capture_screen()
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("desktop_capture endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    if not result.get("ok", False):
        raise HTTPException(
            status_code=400, detail=result.get("error", "capture failed")
        )
    return DesktopActionResponse(
        ok=True,
        action="capture_screen",
        detail={
            "image_ref": result.get("image_ref"),
            "size": result.get("size"),
        },
        error=result.get("error"),
    )


@router.post(
    "/desktop/record",
    summary="Record the screen",
    description="Record the screen without sound for 1–15 seconds.",
    response_model=DesktopActionResponse,
)
def desktop_record(
    seconds: int = Query(3, ge=1, le=15, description="Recording seconds, 1–15."),
) -> DesktopActionResponse:
    try:
        result = _service.record_screen(seconds=seconds)
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("desktop_record endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    if not result.get("ok", False):
        raise HTTPException(
            status_code=400, detail=result.get("error", "record failed")
        )
    return DesktopActionResponse(
        ok=True,
        action="record_screen",
        detail={
            "recording_ref": result.get("recording_ref"),
            "seconds": result.get("seconds"),
        },
        error=result.get("error"),
    )


@router.get(
    "/desktop/health",
    summary="Desktop submodule health",
    description="Return driver availability and feature-flag state.",
    response_model=dict[str, Any],
)
def desktop_health() -> dict[str, Any]:
    return _service.health()


__all__ = ["router"]
