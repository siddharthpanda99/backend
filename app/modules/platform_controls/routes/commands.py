"""Command execution routes for platform_controls.

Thin transport layer — all business logic lives in
``common_lib.modules.platform_controls.service.PlatformControlService``
(execute_command) and the :class:`ActionExecutor`.
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.platform_controls.service import PlatformControlService

logger = __import__("logging").getLogger(__name__)

router = APIRouter(tags=["Platform Controls — Commands"])

_service = PlatformControlService()


class ExecuteCommandRequest(BaseModel):
    command_id: str = Field(..., description="CommandDef id, e.g. 'cmd.desktop.click'.")
    args: dict[str, Any] | None = Field(
        None, description="Slot values for the command."
    )
    user_id: str = Field("", description="Calling user id (RBAC + audit).")
    confirmation_token: str | None = Field(
        None, description="One-shot token from a prior confirm_required response."
    )


class ExecuteCommandResponse(BaseModel):
    status: str
    command_id: str
    action: dict[str, Any] | None = None
    confirmation_token: str | None = None
    error: str | None = None


@router.post(
    "/commands/execute",
    summary="Execute a catalog command",
    description="Resolve + validate + RBAC + dispatch a platform_controls command.",
    response_model=ExecuteCommandResponse,
)
def execute_command(req: ExecuteCommandRequest) -> ExecuteCommandResponse:
    try:
        result = _service.execute_command(
            command_id=req.command_id,
            args=req.args,
            user_id=req.user_id,
            confirmation_token=req.confirmation_token,
        )
    except Exception as exc:  # pragma: no cover - defensive
        logger.exception("execute_command endpoint failed")
        raise HTTPException(status_code=500, detail=str(exc))
    if result.get("status") == "disabled":
        raise HTTPException(status_code=503, detail=result.get("error", "disabled"))
    if result.get("status") == "failed":
        raise HTTPException(
            status_code=400, detail=result.get("error", "command failed")
        )
    return ExecuteCommandResponse(
        status=result.get("status", "ok"),
        command_id=result.get("command_id", req.command_id),
        action=result.get("action"),
        confirmation_token=result.get("confirmation_token"),
        error=result.get("error"),
    )


__all__ = ["router"]
