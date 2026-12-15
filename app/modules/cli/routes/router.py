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

Bridge auth (Track APIFIRST): the global authz middleware attaches an
identity but does not *require* one, so by default this bridge is
unauthenticated (loopback dev default, unchanged). Setting
``CLI_BRIDGE_REQUIRE_AUTH=1`` on the server turns on an optional
bearer check: ``Authorization: Bearer <token>`` must match
``CLI_BRIDGE_TOKEN`` (or the bundled token file
``data_dir()/serve/cli-bridge.token`` written by ``cli serve`` /
``cli.transport`` — read per request, compared in constant time,
fail-closed when no token is configured). The CLI sends the token from
``NEXUS_API_TOKEN`` / ``[client] api_token`` / the bundled file.

Version negotiation: every bridge call may carry
``X-Nexus-Client: <version>``; ``GET /health`` returns this server's
``version`` so the CLI doctor/turn-start can warn on drift and refuse
an incompatible major.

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

import hmac
import logging
import os
from contextlib import nullcontext
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from common_lib.modules.cli.service.dispatcher import run_cli_invoke

logger = logging.getLogger(__name__)

router = APIRouter(tags=["CLI"])

_TRUTHY = frozenset({"1", "true", "yes", "on"})


def bridge_auth_required() -> bool:
    """True when ``CLI_BRIDGE_REQUIRE_AUTH`` is truthy on the server."""
    return (os.environ.get("CLI_BRIDGE_REQUIRE_AUTH") or "").strip().lower() in _TRUTHY


def _expected_bridge_token() -> str | None:
    """Server-side expected token: env ``CLI_BRIDGE_TOKEN``, else the
    bundled token file (``data_dir()/serve/cli-bridge.token``)."""
    env_token = (os.environ.get("CLI_BRIDGE_TOKEN") or "").strip()
    if env_token:
        return env_token
    try:
        from common_lib.modules.cli.transport import read_bundled_token

        return read_bundled_token()
    except Exception:  # noqa: BLE001 — token-file probe must fail closed, not crash
        return None


def _enforce_bridge_auth(request: Request) -> None:
    """401 when bridge auth is required and the bearer token is absent/wrong.

    Fail-closed: when auth is required but no token is configured on
    the server, every invoke is refused (configure ``CLI_BRIDGE_TOKEN``
    or let ``cli serve`` write the bundled token file).
    """
    if not bridge_auth_required():
        return
    expected = _expected_bridge_token()
    presented = ""
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        presented = auth_header[7:].strip()
    if not expected or not presented or not hmac.compare_digest(presented, expected):
        raise HTTPException(
            status_code=401, detail="cli bridge requires authentication"
        )


# ---------------------------------------------------------------------------
# Entitlement seam (Track APIFIRST, paid tier)
# ---------------------------------------------------------------------------
# Server-side feature→plan table for designated PRO nodes. PLACEHOLDER
# entries tied to the IP-audit tiering when it lands (docs/INSTALL.md
# API-FIRST): nodes listed here require at least the named plan.
# Plan resolution seam: a verified JWT's ``plan`` claim (auth
# token_service) wins; otherwise the server-configured default plan
# for the shared bridge token (env ``CLI_BRIDGE_PLAN``, default
# ``free``). Bundled-local testing servers should set
# ``CLI_BRIDGE_PLAN=enterprise`` (or leave the table's enforcement to
# hosted deployments) — see INSTALL.md. Enforcement is active whenever
# a node is in the table; remove a row to make it free again.
PLAN_RANKS: dict[str, int] = {"free": 0, "pro": 1, "enterprise": 2}

PRO_NODE_PLANS: dict[str, str] = {
    # TODO(IP-audit): confirm tiering when the classification lands.
    "orchestration.universal_search": "pro",
    "iil.search": "pro",
}


def _caller_plan(request: Request) -> str:
    """Plan for this caller: JWT ``plan`` claim, else server default plan."""
    auth_header = request.headers.get("authorization", "")
    if auth_header.lower().startswith("bearer "):
        token = auth_header[7:].strip()
        try:
            from common_lib.modules.auth.authorization import token_service

            verified = token_service.verify_token(token)
            plan = (
                str(getattr(verified, "plan", "") or "").strip().lower()
                if verified
                else ""
            )
            if plan in PLAN_RANKS:
                return plan
        except Exception:  # noqa: BLE001 — non-JWT shared token falls through
            pass
    configured = (os.environ.get("CLI_BRIDGE_PLAN") or "free").strip().lower()
    return configured if configured in PLAN_RANKS else "free"


def _enforce_entitlement(request: Request, payload: CliInvokeRequest) -> None:
    """403 ``entitlement_required`` when the caller's plan lacks a PRO node.

    Distinct detail marker (``entitlement_required:``) so the CLI maps
    it to its typed entitlement error + upgrade prompt, never confused
    with approval denials. Runs before the dispatcher — a refused pro
    node never executes server-side.
    """
    node_key = payload.node or (
        f"{payload.module}.{payload.method}"
        if payload.module and payload.method
        else ""
    )
    required = PRO_NODE_PLANS.get(node_key)
    if not required:
        return
    plan = _caller_plan(request)
    if PLAN_RANKS.get(plan, 0) >= PLAN_RANKS.get(required, 0):
        return
    raise HTTPException(
        status_code=403,
        detail=(
            f"entitlement_required: node {node_key} requires plan '{required}' "
            f"(current plan '{plan}'); upgrade your Nexus plan — see "
            "cli/docs/INSTALL.md (API-FIRST modes)"
        ),
    )


def server_version() -> str:
    """Backend/common_lib version for CLI negotiation (metadata first)."""
    try:
        from importlib.metadata import version as _pkg_version

        return _pkg_version("common_lib") or "0.1.0"
    except Exception:  # noqa: BLE001
        return "0.1.0"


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
    _enforce_bridge_auth(request)
    _enforce_entitlement(request, payload)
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
            "client_version": (request.headers.get("x-nexus-client") or "")[:40],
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
    """Liveness probe for the bridge (no execution).

    Public by design (serve/attach probes depend on it); carries the
    server ``version`` for CLI negotiation and whether bridge auth is
    currently required — never any token material.
    """
    return {
        "ok": True,
        "service": "cli-http-bridge",
        "route": "/api/v1/cli/invoke",
        "version": server_version(),
        "auth_required": bridge_auth_required(),
        "entitlement_table_size": len(PRO_NODE_PLANS),
    }
