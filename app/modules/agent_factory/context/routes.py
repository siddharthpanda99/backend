"""Context packet REST routes (NAOE §9.2–§9.4)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException

from common_lib.modules.agent_factory.context.models import ContextPacketCreate
from common_lib.modules.agent_factory.context.service import ContextPacketService
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import AgentFactoryError

router = APIRouter()
_service = ContextPacketService(engine=get_agent_factory_engine())


@router.post("", response_model=dict)
async def create_context_packet(req: ContextPacketCreate) -> dict[str, Any]:
    try:
        return _service.build_packet(req).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))


@router.get("/{packet_id}", response_model=dict)
async def get_context_packet(packet_id: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        return _service.get_packet(UUID(packet_id), tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 404), detail=str(exc))


@router.get("", response_model=dict)
async def list_context_packets(
    tenant_id: str = "default", limit: int = 50, offset: int = 0
) -> dict[str, Any]:
    try:
        rows = _service.list_packets(tenant_id, limit, offset)
        return {"packets": [row.model_dump(mode="json") for row in rows]}
    except AgentFactoryError as exc:
        raise HTTPException(status_code=exc.details.get("http_status", 400), detail=str(exc))
