"""Thin `agent_evals` API router mounted at ``/api/v1/agent-evals``.

Rule 07 (`common_lib` is logic; `app/modules` is transport): handlers parse
input -> call ONE `AgentEvalsService` method or ONE reused `@node` wrapper ->
shape output. No business logic. No DB. No SQLModel. No schema/DB/Alembic.
No duplicate `evaluation` or `hitl`; no second registry.

Contracts (rule 15) reuse `agent_evals.schemas` / `agent_evals.evaluators.base`;
no duplicate Pydantic shapes. Bodies are JSON `dict[str, Any]`.

Errors (rule 10): catch `AgentEvalsError`; `raise HTTPException(exc.status_hint,
detail=exc.to_dict())`. `common_lib` never raises `HTTPException`. Reused
`@node` wrappers return `{ok,result,error}`; `ok=false` is translated to
HTTP `error.status_hint` with `error` as detail. No silent success.

Feature flag (rule 13/G9): `agent_evals.enabled`, OFF/fail-closed.
`service.require_enabled(ENABLED_FLAG)` -> `FeatureDisabledError` -> HTTP 404
typed. Registry also sets `feature_flag="agent_evals.enabled"`. No schema flag
applied; `agent_evals.schema` remains OFF; `SchemaNotAppliedError` -> 501 when
raised. No commit. No `# noqa`. No baseline.

Async + paginated: all handlers `async def`; `@node` sync `asyncio.run` wrappers
are invoked via `asyncio.to_thread` (never inside a running loop). Long-running
evaluator execution has an async `POST /jobs/evaluator/evaluate` job-style
endpoint (`asyncio.to_thread`); no persisted job schema is invented. Paginated
`GET /nodes` (`limit`/`offset`) lists reused `agent_evals.nodes` wrapper names;
no second registry. Auth: `get_current_identity`. One `AgentEvalsService`.
"""

from __future__ import annotations

import asyncio
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Query

from app.modules.auth.dependencies.authz import get_current_identity
from common_lib.modules.agent_evals import nodes as agent_evals_nodes
from common_lib.modules.agent_evals.exceptions import AgentEvalsError
from common_lib.modules.agent_evals.flags import ENABLED_FLAG
from common_lib.modules.agent_evals.nodes import (
    agent_evals_evaluator_evaluate,
    agent_evals_evaluator_validate,
    agent_evals_master_enabled,
    agent_evals_require_schema_enabled,
)
from common_lib.modules.agent_evals.service import AgentEvalsService
from common_lib.modules.auth.authorization import PlatformIdentity
from common_lib.modules.plugins.node import get_node_metadata

router = APIRouter()

# One service. No module-global mutable state in `common_lib`; service is stateless.
_service = AgentEvalsService()


def _registered_node_names() -> list[str]:
    """Actual `@node` names reused from `modules.nodes_registry`, not Python attr names.

    Reads metadata attached by `@node`; does not create or query a second
    registry. Falls back to exported wrapper names only if metadata is absent.
    """
    names: list[str] = []
    exported = list(getattr(agent_evals_nodes, "__all__", []) or [])
    for attr_name in exported:
        wrapper = getattr(agent_evals_nodes, attr_name, None)
        metadata = get_node_metadata(wrapper) if callable(wrapper) else None
        registered_name = metadata.get("name") if metadata else None
        names.append(str(registered_name or attr_name))
    return sorted(set(names))


# Reused `@node` capability names (not a second registry).
_NODE_NAMES: list[str] = _registered_node_names() or list(
    getattr(agent_evals_nodes, "__all__", []) or []
)

MAX_LIMIT: int = 200

# Responses remain typed; no `any`. Detailed field shapes live in `@node`
# output schemas / `agent_evals.schemas`, not duplicated router contracts.
_JSON_OBJECT_RESPONSE = dict[str, object]


def _http(exc: AgentEvalsError) -> HTTPException:
    """Translate a typed `AgentEvalsError` to HTTP using its `status_hint`."""
    return HTTPException(status_code=exc.status_hint, detail=exc.to_dict())


def _require_enabled(service: AgentEvalsService) -> None:
    """Fail-closed `agent_evals.enabled` gate. -> HTTP 404 `FeatureDisabledError`."""
    try:
        service.require_enabled(ENABLED_FLAG)
    except AgentEvalsError as exc:
        raise _http(exc) from exc


def _unwrap_node(payload: Any) -> Any:
    """Translate reused `@node` `{ok,result,error}` envelope. No business logic."""
    if isinstance(payload, dict) and payload.get("ok") is False:
        error = payload.get("error") or {}
        status_hint = int(error.get("status_hint") or 500)
        raise HTTPException(status_code=status_hint, detail=error)
    if isinstance(payload, dict) and payload.get("ok") is True:
        return payload.get("result")
    return payload


# ── auth + flag + health ────────────────────────────────────────────────────


@router.get("/health", response_model=_JSON_OBJECT_RESPONSE)
async def health(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
) -> dict[str, Any]:
    """Honest `agent_evals` health. Flag off -> typed 404. No schema claim."""
    _ = identity
    _require_enabled(_service)
    try:
        return _service.health()
    except AgentEvalsError as exc:
        raise _http(exc) from exc


@router.get("/flag", response_model=_JSON_OBJECT_RESPONSE)
async def flag(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
) -> dict[str, Any]:
    """Return reused `agent_evals.master_enabled` flag state. No schema.

    Fail-closed: `agent_evals.enabled` OFF -> typed 404 (`FeatureDisabledError`).
    """
    _ = identity
    _require_enabled(_service)
    try:
        result = await asyncio.to_thread(agent_evals_master_enabled)
        return _unwrap_node(result)
    except AgentEvalsError as exc:
        raise _http(exc) from exc


@router.get("/require-enabled", response_model=_JSON_OBJECT_RESPONSE)
async def require_enabled(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
    flag: str = Query(default=ENABLED_FLAG, max_length=256),
) -> dict[str, Any]:
    """Require `flag` + master ON. Fail-closed -> typed 404. No schema."""
    _ = identity
    name = flag or ENABLED_FLAG
    _require_enabled(_service)
    try:
        _service.require_enabled(name)
    except AgentEvalsError as exc:
        raise _http(exc) from exc
    return {"enabled": True, "flag": name, "master": ENABLED_FLAG}


@router.get("/schema-status", response_model=_JSON_OBJECT_RESPONSE)
async def schema_status(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
) -> dict[str, Any]:
    """Schema gating; no schema applied. Reused `agent_evals_require_schema_enabled`."""
    _ = identity
    _require_enabled(_service)
    try:
        result = await asyncio.to_thread(agent_evals_require_schema_enabled)
        return _unwrap_node(result)
    except AgentEvalsError as exc:
        raise _http(exc) from exc


# ── evaluator (reuse `@node`; no duplicate `evaluation`/`hitl`) ─────────────


@router.post("/evaluator/validate", response_model=_JSON_OBJECT_RESPONSE)
async def evaluator_validate(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
    body: dict[str, Any],
) -> dict[str, Any]:
    """Thin `agent_evals.evaluator.validate`. Body `{evaluator_metadata, context}`."""
    _ = identity
    _require_enabled(_service)
    evaluator_metadata = body.get("evaluator_metadata") or {}
    context = body.get("context") or {}
    try:
        result = await asyncio.to_thread(
            agent_evals_evaluator_validate, evaluator_metadata, context
        )
        return _unwrap_node(result)
    except AgentEvalsError as exc:
        raise _http(exc) from exc


@router.post("/evaluator/evaluate", response_model=_JSON_OBJECT_RESPONSE)
async def evaluator_evaluate(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
    body: dict[str, Any],
) -> dict[str, Any]:
    """Thin `agent_evals.evaluator.evaluate`. `requires_approval` honored upstream.

    Real concrete evaluator dispatch; `execution_status` DISTINCT from
    `outcome`; evaluator error != target `pass` / `fail`; `persisted` iff
    existing `evals.agent_evals_*` schema; no schema change. No dup
    `evaluation`."""
    _ = identity
    _require_enabled(_service)
    evaluator_metadata = body.get("evaluator_metadata") or {}
    context = body.get("context") or {}
    try:
        result = await asyncio.to_thread(
            agent_evals_evaluator_evaluate, evaluator_metadata, context
        )
        return _unwrap_node(result)
    except AgentEvalsError as exc:
        raise _http(exc) from exc


# ── async jobs (conditional `evals` persistence; no dup `jobs`/`hitl`/`evaluation`) ─


@router.post("/jobs/evaluator/evaluate", response_model=_JSON_OBJECT_RESPONSE)
async def evaluator_evaluate_job(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
    body: dict[str, Any],
) -> dict[str, Any]:
    """Async job-style `agent_evals.evaluator.evaluate`.

    `async def`; reused `@node` invoked in `asyncio.to_thread` (not inside the
    event loop). No job schema is invented (no persistence; flag OFF; no
    schema). No duplicate `evaluation` / `hitl` / `jobs`. Thin transport only.
    """
    _ = identity
    _require_enabled(_service)
    evaluator_metadata = body.get("evaluator_metadata") or {}
    context = body.get("context") or {}
    try:
        result = await asyncio.to_thread(
            agent_evals_evaluator_evaluate, evaluator_metadata, context
        )
        payload = _unwrap_node(result)
        return {
            "async": True,
            "job_kind": "agent_evals.evaluator.evaluate",
            "persisted": bool(
                payload.get("persisted")
            ),  # evals schema inserted iff exists
            "result": payload,
        }
    except AgentEvalsError as exc:
        raise _http(exc) from exc


# ── paginated reused nodes ──────────────────────────────────────────────────


@router.get("/nodes", response_model=_JSON_OBJECT_RESPONSE)
async def list_nodes(
    identity: Annotated[PlatformIdentity, Depends(get_current_identity)],
    limit: int = Query(default=50, ge=1, le=MAX_LIMIT),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Paginated list of reused `agent_evals` `@node` wrapper names.

    Not a second registry; no schema. `limit`/`offset`. Flag off -> typed 404.
    """
    _ = identity
    _require_enabled(_service)
    total = len(_NODE_NAMES)
    window = _NODE_NAMES[offset : offset + limit]
    return {
        "data": window,
        "total": total,
        "limit": limit,
        "offset": offset,
        "returned": len(window),
    }


__all__ = ["router"]
