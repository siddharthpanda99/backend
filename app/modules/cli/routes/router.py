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

Trace propagation (F1): a W3C ``traceparent`` request header (injected by
the cli bridge client inside its ``cli.bridge.invoke`` span) is extracted
and continued as a server span, so one ``trace_id`` joins the CLI turn,
the bridge call, and this handler. A malformed header is logged and the
handler starts a fresh trace rather than failing the invocation (the
caller-visible break is explicit in the log). The active trace id is
echoed as the ``X-Trace-Id`` response header and carried on the
``cli.http.invoke.completed`` log record. Tracing failures degrade to
span-less handling — they never break the invoke.
"""

from __future__ import annotations

import logging
from contextlib import nullcontext
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from common_lib.modules.cli.service.dispatcher import run_cli_invoke

logger = logging.getLogger(__name__)

router = APIRouter(tags=["CLI"])


def _server_span(request: Request | None, node_label: str) -> Any:
    """Continue the caller's trace as a server span, or a nullcontext.

    Best-effort by contract: tracing unavailable / malformed header →
    span-less handling (fresh handling, logged), never an invoke failure.
    Attributes are keys/labels only (rule 14 §4.1) — never arg values.
    """
    try:
        from common_lib.modules.integration.core.tracing import (
            InvalidTraceparentError,
            extract_traceparent,
            start_server_span,
        )
    except Exception as exc:  # noqa: BLE001 — telemetry must never break invoke
        logger.debug("cli.http.invoke.tracing_unavailable: %s", exc)
        return nullcontext()
    carrier = (
        {str(k).lower(): str(v) for k, v in request.headers.items()} if request else {}
    )
    try:
        context = extract_traceparent(carrier)
    except InvalidTraceparentError:
        logger.warning(
            "cli.http.invoke.bad_traceparent",
            extra={"header_keys": sorted(carrier)},
        )
        context = None
    except Exception as exc:  # noqa: BLE001
        logger.debug("cli.http.invoke.trace_extract_skipped: %s", exc)
        context = None
    return start_server_span(
        "POST /api/v1/cli/invoke",
        context=context,
        attributes={"tool.name": (node_label or "")[:120]},
    )


def _current_trace_id() -> str | None:
    """Active trace id for the response header/log record, or ``None``."""
    try:
        from common_lib.modules.integration.core.tracing import get_current_trace_id

        return get_current_trace_id()
    except Exception:  # noqa: BLE001
        return None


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
def invoke_cli(payload: CliInvokeRequest, request: Request) -> Any:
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
    # F1: continue the caller's trace (bridge-injected traceparent) so the
    # same trace_id spans CLI → bridge → dispatcher.
    with _server_span(request, payload.node or payload.method):
        result = run_cli_invoke(_invoke_payload, via_http=True)
        trace_id = _current_trace_id()
    logger.info(
        "cli.http.invoke.completed",
        extra={
            "status": "success" if result.get("ok") else "failure",
            "exit_code": result.get("exit_code", 1),
            "trace_id": trace_id,
        },
    )
    if result.get("ok"):
        headers = {"X-Trace-Id": trace_id} if trace_id else {}
        return JSONResponse(content=result, headers=headers)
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
