"""Agent Factory command routes."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import ResourceNotFoundError
from common_lib.modules.agent_factory.feature_flags import AGENT_FACTORY_ENABLED
from common_lib.modules.agent_factory.commands.service import CommandService

router = APIRouter()
_service = CommandService(engine=get_agent_factory_engine())


class CommandExecuteRequest(BaseModel):
    command: str
    args: dict[str, Any] | None = None
    tenant_id: str = "default"


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Agent Factory is disabled")


@router.get("", response_model=dict)
async def list_commands(tenant_id: str = "default") -> dict[str, Any]:
    """List registered Agent Factory commands."""
    try:
        _check_enabled(tenant_id)
        return {"commands": [c.model_dump() for c in _service.list_commands()]}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/help", response_model=dict)
async def command_help(command: str | None = None, tenant_id: str = "default") -> dict[str, Any]:
    """Bespoke help for one command, or an index of every registered command."""
    _check_enabled(tenant_id)
    try:
        return _service.help(command)
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/complete", response_model=dict)
async def complete_command(text: str = "", tenant_id: str = "default") -> dict[str, Any]:
    """Completion candidates for a partial slash command."""
    _check_enabled(tenant_id)
    return {"candidates": _service.complete(text)}


@router.post("/execute", response_model=dict)
async def execute_command(req: CommandExecuteRequest) -> dict[str, Any]:
    """Execute an Agent Factory command."""
    try:
        _check_enabled(req.tenant_id)
        result = _service.execute(req.command, req.args or {}, req.tenant_id)
        return result.model_dump(mode="json")
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
