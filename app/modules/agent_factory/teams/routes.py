"""Team routes for Agent Factory (§13.2)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
)
from common_lib.modules.agent_factory.teams.service import TeamService

router = APIRouter()
_service = TeamService(engine=get_agent_factory_engine())


class TeamCreateRequest(BaseModel):
    name: str
    description: str | None = None
    members: list[dict[str, Any]] | None = None
    org_relationships: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    tenant_id: str = "default"


class MemberRequest(BaseModel):
    member: dict[str, Any]


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, InvalidArgumentError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.post("", response_model=dict)
async def create_team(req: TeamCreateRequest) -> dict[str, Any]:
    """Create a team with optional members and org relationships."""
    try:
        data = req.model_dump(exclude={"tenant_id"})
        return _service.create_team(data, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("", response_model=dict)
async def list_teams(tenant_id: str = "default", limit: int = 100) -> dict[str, Any]:
    """List teams for a tenant."""
    try:
        teams = _service.list_teams(tenant_id, limit=limit)
        return {"items": [t.model_dump(mode="json") for t in teams], "count": len(teams)}
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/{team_id}", response_model=dict)
async def get_team(team_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a team by id."""
    try:
        return _service.get_team(team_id, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/{team_id}/members", response_model=dict)
async def add_member(
    team_id: UUID, req: MemberRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Add a member to a team."""
    try:
        return _service.add_member(team_id, req.member, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.delete("/{team_id}/members", response_model=dict)
async def remove_member(
    team_id: UUID, req: MemberRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Remove matching members from a team."""
    try:
        return _service.remove_member(team_id, req.member, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc
