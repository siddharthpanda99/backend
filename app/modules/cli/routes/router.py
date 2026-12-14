"""CLI HTTP bridge — thin transport only (G1 / rule 07).

``POST /api/v1/cli/invoke`` delegates to
``common_lib.modules.cli.service.dispatcher.run_cli_invoke`` (logic lives in
common_lib; this handler only parses input, calls one service function, and
shapes the HTTP status from its ``exit_code``).

Payload shapes (frontend stub contract first):

* ``{"node": "cli.tasks.list", "args": {...}, "approved": false}``
* ``{"module": "ai_models", "method": "list", "args": {...}}``

The bridge is gated by the ``cli.http.invoke`` feature flag (default ON,
graduated; kill switch ``NEXUS_FF_CLI_HTTP_INVOKE=0`` on the server)
inside ``run_cli_invoke(via_http=True)``; approval-gated nodes also
require ``approved=true``. Mounted via ``ROUTER_DEFINITIONS`` in
``app/core/routers.py`` with prefix ``/cli`` (ADR-0008) and global auth.
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.cli.service.dispatcher import run_cli_invoke

logger = logging.getLogger(__name__)

router = APIRouter(tags=["CLI"])


class CliInvokeRequest(BaseModel):
    """One CLI invocation over HTTP (node form or module/method form)."""

    node: str = Field(default="", description="Dotted cli.* @node name.")
    module: str = Field(default="", description="Mirrored service module.")
    method: str = Field(default="", description="Service method name.")
    args: dict[str, Any] = Field(default_factory=dict)
    approved: bool = Field(
        default=False, description="Explicit approval for approval-gated nodes."
    )
    choice_id: str | None = Field(
        default=None,
        description="Picked choice id (Track L choice protocol); forwarded at payload level.",
    )


@router.post("/invoke")
def invoke_cli(payload: CliInvokeRequest) -> dict[str, Any]:
    """Execute one CLI invocation via the common_lib dispatcher."""
    _invoke_payload: dict[str, Any] = {
        "node": payload.node,
        "module": payload.module,
        "method": payload.method,
        "args": payload.args,
        "approved": payload.approved,
    }
    if payload.choice_id is not None:
        _invoke_payload["choice_id"] = payload.choice_id
    result = run_cli_invoke(_invoke_payload, via_http=True)
    logger.info(
        "cli.http.invoke.completed",
        extra={
            "status": "success" if result.get("ok") else "failure",
            "exit_code": result.get("exit_code", 1),
        },
    )
    if result.get("ok"):
        return result
    exit_code = int(result.get("exit_code") or 1)
    detail = str(result.get("error") or "cli invocation failed")
    if exit_code == 3:
        raise HTTPException(status_code=404, detail=detail)
    if exit_code == 4:
        raise HTTPException(status_code=403, detail=detail)
    if exit_code == 2:
        raise HTTPException(status_code=422, detail=detail)
    raise HTTPException(status_code=400, detail=detail)


@router.get("/health")
def cli_health() -> dict[str, Any]:
    """Liveness probe for the bridge (no execution)."""
    return {"ok": True, "service": "cli-http-bridge", "route": "/api/v1/cli/invoke"}
