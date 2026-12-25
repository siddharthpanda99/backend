"""Concurrency Management API Router — Thin Transport Layer.

Mounted at ``/api/v1/concurrency-management`` (the prefix is supplied by the
router registry in ``Backend/app/core/routers.py``; this file deliberately
carries no prefix of its own so the registry prefix is not doubled).

Endpoints:
    POST /lock/acquire                 acquire a file/directory lock
    POST /lock/release                 release a held lock
    GET  /locks                        list held locks (?resource_path, ?holder_id)
    POST /git/observe                  observe a shared Git workspace once
    POST /conflicts/detect             detect open conflicts on a resource
    POST /conflicts/{conflict_id}/resolve   resolve a detected conflict
    POST /deadlocks/detect             scan the wait-for graph for deadlock cycles
    POST /deadlocks/{deadlock_id}/break   break a detected deadlock

Every handler is gated by the master flag ``concurrency_management.enabled``
(fail-closed, OFF by default) and delegates to ``ConcurrencyService``.
Service-layer exceptions are translated to HTTP responses at the boundary
(rule 07 / rule 10).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Path, Query, status

from common_lib.modules.common.feature_flags import (
    is_enabled_fail_closed,
    register_flags,
)
from common_lib.modules.concurrency_management.exceptions import (
    ConcurrencyError,
    ConflictResolutionError,
    DeadlockResolutionError,
    FeatureDisabledError,
    GitObservationError,
    LockAlreadyHeldError,
    LockNotAcquiredError,
    LockNotHeldError,
    LockTimeoutError,
)
from common_lib.modules.concurrency_management.service import (
    ConcurrencyService,
    FLAG_DEFAULTS,
)
from common_lib.modules.concurrency_management.schemas import (
    ConflictDetectRequest,
    ConflictRead,
    ConflictResolveRequest,
    DeadlockBreakRequest,
    GitObserveRequest,
    LockAcquireRequest,
    LockRead,
    LockReleaseRequest,
)

# Register the module's flag defaults at import time so the master flag is a
# *known* flag (fail-closed: unknown -> False) even before any service
# instance exists. The service also re-registers them in __init__ (idempotent).
register_flags(FLAG_DEFAULTS)

_MASTER_FLAG = "concurrency_management.enabled"

router = APIRouter(prefix="", tags=["concurrency_management"])


def _require_master_enabled() -> None:
    """Fail-closed gate on the master flag.

    Raises HTTP 403 when ``concurrency_management.enabled`` is OFF or
    unknown. Checked at the entry point of every handler (rule 13).
    """
    if not is_enabled_fail_closed(_MASTER_FLAG):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "concurrency_management is disabled: master flag "
                "concurrency_management.enabled is OFF."
            ),
        )


def _service() -> ConcurrencyService:
    return ConcurrencyService()


# ---------------------------------------------------------------------------
# File / directory locks
# ---------------------------------------------------------------------------


@router.post("/lock/acquire", response_model=LockRead, status_code=status.HTTP_200_OK)
def acquire_lock(payload: LockAcquireRequest) -> LockRead:
    """Acquire a file/directory lock for ``holder_id``."""
    _require_master_enabled()
    try:
        svc = _service()
        result = svc.acquire_lock(
            resource_path=payload.resource_path,
            holder_id=payload.holder_id,
            mode=payload.mode,
            ttl_seconds=payload.ttl_seconds,
        )
        return LockRead.model_validate(result)
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except LockAlreadyHeldError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except LockTimeoutError as exc:
        raise HTTPException(status_code=status.HTTP_423_LOCKED, detail=str(exc))
    except LockNotAcquiredError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.post("/lock/release", response_model=dict[str, Any])
def release_lock(payload: LockReleaseRequest) -> dict[str, Any]:
    """Release a lock held by ``holder_id``."""
    _require_master_enabled()
    try:
        svc = _service()
        return svc.release_lock(lock_id=payload.lock_id, holder_id=payload.holder_id)
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except LockNotHeldError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.get("/locks", response_model=list[LockRead])
def list_locks(
    resource_path: str | None = Query(None),
    holder_id: str | None = Query(None),
) -> list[LockRead]:
    """List held locks, optionally filtered by resource_path / holder_id."""
    _require_master_enabled()
    try:
        svc = _service()
        rows = svc.list_locks(resource_path=resource_path, holder_id=holder_id)
        return [LockRead.model_validate(row) for row in rows]
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


# ---------------------------------------------------------------------------
# Git workspace observation
# ---------------------------------------------------------------------------


@router.post("/git/observe", response_model=dict[str, Any])
def observe_git_workspace(payload: GitObserveRequest) -> dict[str, Any]:
    """Observe a shared Git workspace once (branch, head_sha, status,
    changed files) and report whether a concurrent change was detected
    since the last observation."""
    _require_master_enabled()
    try:
        svc = _service()
        return svc.observe_git_workspace(repo_path=payload.repo_path)
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except GitObservationError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


# ---------------------------------------------------------------------------
# Conflict detection / resolution
# ---------------------------------------------------------------------------


@router.post("/conflicts/detect", response_model=list[ConflictRead])
def detect_conflicts(payload: ConflictDetectRequest) -> list[ConflictRead]:
    """Return open conflict records for ``resource_path`` (detecting new
    edit/edit, edit/delete, or delete/delete conflicts from current lock
    holders)."""
    _require_master_enabled()
    try:
        svc = _service()
        rows = svc.detect_conflicts(resource_path=payload.resource_path)
        return [ConflictRead.model_validate(row) for row in rows]
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.post(
    "/conflicts/{conflict_id}/resolve",
    response_model=dict[str, Any],
)
def resolve_conflict(
    conflict_id: str = Path(..., description="The conflict id to resolve."),
    payload: ConflictResolveRequest = ...,
) -> dict[str, Any]:
    """Mark a conflict resolved (persists resolution strategy + resolver)."""
    _require_master_enabled()
    try:
        svc = _service()
        return svc.resolve_conflict(
            conflict_id=conflict_id,
            resolved_by=payload.resolved_by,
            resolution_strategy=payload.resolution_strategy,
        )
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ConflictResolutionError as exc:
        if "not found" in str(exc):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


# ---------------------------------------------------------------------------
# Deadlock detection / breaking
# ---------------------------------------------------------------------------


@router.post("/deadlocks/detect", response_model=list[dict[str, Any]])
def detect_deadlocks() -> list[dict[str, Any]]:
    """Scan the wait-for graph for cycles and return detected deadlock
    records (persisted)."""
    _require_master_enabled()
    try:
        svc = _service()
        return svc.detect_deadlocks()
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )


@router.post(
    "/deadlocks/{deadlock_id}/break",
    response_model=dict[str, Any],
)
def break_deadlock(
    deadlock_id: str = Path(..., description="The deadlock id to break."),
    payload: DeadlockBreakRequest = ...,
) -> dict[str, Any]:
    """Break a detected deadlock by releasing the victim lock."""
    _require_master_enabled()
    try:
        svc = _service()
        return svc.break_deadlock(
            deadlock_id=deadlock_id, resolution=payload.resolution
        )
    except FeatureDisabledError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    except DeadlockResolutionError as exc:
        if "not found" in str(exc):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc))
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc))
    except ConcurrencyError as exc:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR, detail=str(exc)
        )
