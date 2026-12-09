"""Team routes for Agent Factory (§13.2)."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query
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


def get_team_service() -> TeamService:
    """Resolve the service per request so callers/tests can override the engine."""
    return TeamService(engine=get_agent_factory_engine())



class TeamCreateRequest(BaseModel):
    name: str
    description: str | None = None
    members: list[dict[str, Any]] | None = None
    org_relationships: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    tenant_id: str = "default"


class TeamUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    members: list[dict[str, Any]] | None = None
    org_relationships: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    tenant_id: str = "default"


class MemberRequest(BaseModel):
    member: dict[str, Any]


class TeamTemplateSaveRequest(BaseModel):
    name: str | None = None
    category: str | None = None
    description: str | None = None
    members: list[dict[str, Any]] | None = None
    org_relationships: dict[str, Any] | None = None
    metadata: dict[str, Any] | None = None
    tenant_id: str = "default"


class TeamTemplateInstantiateRequest(BaseModel):
    team_name: str | None = None
    tenant_id: str = "default"


def _handle_error(exc: Exception) -> HTTPException:
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=403, detail=str(exc))
    if isinstance(exc, ResourceNotFoundError):
        return HTTPException(status_code=404, detail=str(exc))
    if isinstance(exc, InvalidArgumentError):
        return HTTPException(status_code=400, detail=str(exc))
    return HTTPException(status_code=500, detail=str(exc))


@router.post("", response_model=dict)
async def create_team(
    req: TeamCreateRequest, service: TeamService = Depends(get_team_service)
) -> dict[str, Any]:
    """Create a team with optional members and org relationships."""
    try:
        data = req.model_dump(exclude={"tenant_id"})
        return service.create_team(data, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("", response_model=dict)
async def list_teams(
    tenant_id: str = "default",
    limit: int = 100,
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """List teams for a tenant."""
    try:
        teams = service.list_teams(tenant_id, limit=limit)
        return {"items": [t.model_dump(mode="json") for t in teams], "count": len(teams)}
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


# ---------------------------------------------------------------------------
# Team templates (NAOE §12.3) — REST surface for the registry
# ---------------------------------------------------------------------------


@router.post("/templates/seed", response_model=dict)
async def seed_team_templates(
    tenant_id: str = "default",
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Seed the twelve built-in team templates (idempotent)."""
    try:
        return {"created": service.ensure_builtin_templates(tenant_id)}
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/templates", response_model=dict)
async def list_team_templates(
    tenant_id: str = "default",
    category: str | None = None,
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """List team templates, optionally filtered by category."""
    try:
        templates = service.list_templates(tenant_id, category)
        return {
            "items": [t.model_dump(mode="json") for t in templates],
            "count": len(templates),
        }
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/templates/{template_id}", response_model=dict)
async def get_team_template(
    template_id: UUID,
    tenant_id: str = "default",
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Get one team template by id."""
    try:
        return service.get_template(template_id, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/templates", response_model=dict)
async def create_team_template(
    req: TeamTemplateSaveRequest,
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Create a team template."""
    try:
        data = req.model_dump(exclude_none=True, exclude={"tenant_id"})
        return service.save_template(data, tenant_id=req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.put("/templates/{template_id}", response_model=dict)
async def update_team_template(
    template_id: UUID,
    req: TeamTemplateSaveRequest,
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Update a template, bumping its version and snapshotting the prior revision."""
    try:
        data = req.model_dump(exclude_none=True, exclude={"tenant_id"})
        return service.save_template(
            data, template_id=template_id, tenant_id=req.tenant_id
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/templates/{template_id}/instantiate", response_model=dict)
async def instantiate_team_template(
    template_id: UUID,
    req: TeamTemplateInstantiateRequest,
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Create a concrete team from a template snapshot."""
    try:
        return service.instantiate_template(
            template_id, req.team_name, req.tenant_id
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.patch("/{team_id}", response_model=dict)
async def update_team(
    team_id: UUID,
    req: TeamUpdateRequest,
    tenant_id: str | None = Query(default=None),
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Partially update a team; tenant ownership is enforced."""
    try:
        data = req.model_dump(exclude_unset=True, exclude={"tenant_id"})
        return service.update_team(
            team_id, data, tenant_id or req.tenant_id
        ).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/{team_id}", response_model=dict)
async def get_team(
    team_id: UUID,
    tenant_id: str = "default",
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Get a team by id."""
    try:
        return service.get_team(team_id, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.get("/{team_id}/composition/validate", response_model=dict)
async def validate_composition(
    team_id: UUID,
    tenant_id: str = "default",
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Validate roles, reporting lines, skills and permissions (NAOE §12.2)."""
    try:
        return service.validate_composition(team_id, tenant_id)
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.post("/{team_id}/members", response_model=dict)
async def add_member(
    team_id: UUID,
    req: MemberRequest,
    tenant_id: str = "default",
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Add a member to a team."""
    try:
        return service.add_member(team_id, req.member, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc


@router.delete("/{team_id}/members", response_model=dict)
async def remove_member(
    team_id: UUID,
    req: MemberRequest,
    tenant_id: str = "default",
    service: TeamService = Depends(get_team_service),
) -> dict[str, Any]:
    """Remove matching members from a team."""
    try:
        return service.remove_member(team_id, req.member, tenant_id).model_dump(mode="json")
    except AgentFactoryError as exc:
        raise _handle_error(exc) from exc
