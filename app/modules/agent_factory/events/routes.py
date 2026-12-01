"""Event streaming routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_EVENTS_ENABLED,
)

router = APIRouter()


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_EVENTS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Events are disabled")


class EventCreateRequest(BaseModel):
    event_type: str
    tenant_id: str
    mission_id: str | None = None
    convoy_id: str | None = None
    agent_id: str | None = None
    session_id: str | None = None
    work_item_id: str | None = None
    correlation_id: str | None = None
    causation_id: str | None = None
    payload: dict[str, Any]


@router.post("/events", response_model=dict)
async def publish_event(req: EventCreateRequest) -> dict[str, Any]:
    """Publish an event to the event bus."""
    try:
        _check_enabled(req.tenant_id)
        # In production, this would publish to the integration/events system
        return {"event_id": "evt_new", "status": "published"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/events", response_model=dict)
async def get_events(
    event_type: str | None = None,
    mission_id: str | None = None,
    convoy_id: str | None = None,
    agent_id: str | None = None,
    correlation_id: str | None = None,
    limit: int = Query(default=100, le=1000),
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Get events with filters."""
    try:
        _check_enabled(tenant_id)
        # In production, this would query the event store
        return {"events": [], "count": 0}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/events/{event_id}", response_model=dict)
async def get_event(event_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a specific event."""
    try:
        _check_enabled(tenant_id)
        return {"event_id": str(event_id), "message": "Not implemented"}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/events/stream")
async def stream_events(
    event_type: str | None = None,
    mission_id: str | None = None,
    convoy_id: str | None = None,
    agent_id: str | None = None,
    tenant_id: str = "default",
):
    """Server-sent events stream for real-time events."""
    try:
        _check_enabled(tenant_id)
        # In production, this would return an SSE stream
        raise HTTPException(status_code=501, detail="SSE streaming not yet implemented")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
