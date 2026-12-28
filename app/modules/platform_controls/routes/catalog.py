"""Catalog routes for platform_controls.

Thin transport layer — all business logic lives in
``common_lib.modules.platform_controls`` (service + catalog).
Endpoints require a JWT bearer (mounted with ``auth=True``).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.platform_controls.service import PlatformControlService

logger = __import__("logging").getLogger(__name__)

router = APIRouter(tags=["Platform Controls — Catalog"])

_service = PlatformControlService()


class ListCommandsResponse(BaseModel):
    status: str
    commands: list[dict[str, Any]]
    total: int
    version: int


@router.get(
    "/catalog/commands",
    summary="List platform_controls commands",
    description="Return the active command catalog, optionally filtered by category/locale/query.",
    response_model=ListCommandsResponse,
)
def list_commands(
    category: str | None = Query(None, description="Filter by command category."),
    locale: str | None = Query("en-US", description="Locale filter (BCP-47)."),
    query: str | None = Query(
        None, description="Substring match on id/description/aliases."
    ),
    limit: int = Query(50, ge=1, le=200, description="Max commands to return."),
) -> ListCommandsResponse:
    try:
        result = _service.list_commands(
            category=category, locale=locale, query=query, limit=limit
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("list_commands endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    if result.get("status") == "disabled":
        raise HTTPException(status_code=503, detail=result.get("error", "disabled"))
    return ListCommandsResponse(
        status=result.get("status", "ok"),
        commands=result.get("commands", []),
        total=result.get("total", 0),
        version=result.get("version", 0),
    )


__all__ = ["router"]
