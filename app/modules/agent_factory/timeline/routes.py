"""Activity timeline REST route (NAOE §16.3)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import AgentFactoryError
from common_lib.modules.agent_factory.timeline.service import ActivityTimelineService

router = APIRouter()
_service = ActivityTimelineService(engine=get_agent_factory_engine())


@router.get("", response_model=dict)
async def get_timeline(
    tenant_id: str = "default",
    mission_id: str | None = None,
    agent_instance_id: str | None = None,
    work_item_id: str | None = None,
    session_id: str | None = None,
    convoy_id: str | None = None,
    category: str | None = None,
    since: datetime | None = None,
    until: datetime | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    try:
        entries = _service.get_timeline(
            tenant_id,
            mission_id=UUID(mission_id) if mission_id else None,
            agent_instance_id=UUID(agent_instance_id) if agent_instance_id else None,
            work_item_id=UUID(work_item_id) if work_item_id else None,
            session_id=UUID(session_id) if session_id else None,
            convoy_id=UUID(convoy_id) if convoy_id else None,
            category=category,
            since=since,
            until=until,
            limit=limit,
            offset=offset,
        )
        return {"timeline": [entry.model_dump(mode="json") for entry in entries]}
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))
