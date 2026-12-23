"""Agent Lifecycle — REST API routes (thin router layer).

All business logic lives in :mod:`common_lib.modules.agent_lifecycle`
(rule G7 — ``common_lib`` is logic, ``Backend/app/modules`` is transport).

Mounted at ``/api/v1/agent-lifecycle`` via ``ROUTER_DEFINITIONS``::

    {
        "router": _agent_lifecycle_router,
        "prefix": "/agent-lifecycle",
        "tags": ["Agent Lifecycle"],
        "auth": True,
        "module": "agent_lifecycle",
        "feature_flag": "agent_lifecycle.enabled",
    }

Every entry point is fail-closed gated by the master ``agent_lifecycle.enabled``
flag (rule 13 — checked at the entry point, before the service's own sub-flag
checks). The service methods additionally gate on their sub-flags
(``create``, ``history``, ``transition``, ``reputation``).

Endpoints (all relative to the ``/api/v1/agent-lifecycle`` mount):

    POST   /agent/create
    GET    /agent/{agent_id}
    GET    /agents
    PUT    /agent/{agent_id}
    POST   /agent/{agent_id}/transition
    POST   /agent/{agent_id}/reputation
    GET    /agent/{agent_id}/reputation
"""

from __future__ import annotations

import logging
from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException, Query

from common_lib.modules.agent_lifecycle.exceptions import (
    AgentLifecycleError,
    AgentNotFoundError,
    DuplicateAgentError,
    FeatureDisabledError,
    InvalidAgentError,
    InvalidReputationScoreError,
    InvalidTransitionError,
    ReputationError,
    RoleError,
)
from common_lib.modules.agent_lifecycle.feature_flags import ENABLED_FLAG, is_enabled
from common_lib.modules.agent_lifecycle.schemas import (
    AgentLifecycleCreate,
    AgentLifecycleUpdate,
    AgentTransitionCreate,
    ReputationScoreUpdate,
)
from common_lib.modules.agent_lifecycle.service import AgentLifecycleService

logger = logging.getLogger(__name__)

router = APIRouter(tags=["agent_lifecycle"])


def _service() -> AgentLifecycleService:
    """Per-request service instance.

    The service is transport-agnostic: it takes a SQLModel Session and returns
    plain serializable dicts. It resolves its own session via the
    data_storage integration port, falling back to a private in-memory SQLite
    engine so the module never hard-depends on a live database at import time.
    """
    return AgentLifecycleService()


def _require_agent_lifecycle_enabled() -> None:
    """Fail-closed: raise 503 when the master agent_lifecycle flag is off.

    Checked at the entry point of every handler (rule 13). The service
    methods additionally gate on their sub-flags; this master check is the
    circuit breaker that short-circuits everything when the module is
    disabled.
    """
    if not is_enabled(ENABLED_FLAG):
        raise HTTPException(
            status_code=503,
            detail="agent_lifecycle feature is disabled",
        )


def _translate_error(exc: Exception) -> HTTPException:
    """Map agent_lifecycle service exceptions to HTTP responses (rule 10).

    Typed exceptions from :mod:`common_lib.modules.agent_lifecycle.exceptions`
    are classified at the transport boundary; the service never imports
    FastAPI.
    """
    if isinstance(exc, FeatureDisabledError):
        return HTTPException(status_code=503, detail=exc.message)
    if isinstance(exc, AgentNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, (InvalidAgentError, InvalidReputationScoreError)):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, (DuplicateAgentError, InvalidTransitionError, RoleError)):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, ReputationError):
        return HTTPException(status_code=500, detail=exc.message)
    if isinstance(exc, AgentLifecycleError):
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Agent lifecycle CRUD
# ---------------------------------------------------------------------------


@router.post("/agent/create")
async def create_agent(payload: AgentLifecycleCreate) -> Dict[str, Any]:
    """Create a new agent lifecycle record in the ``created`` state.

    Parse input -> call AgentLifecycleService.create_agent -> shape Pydantic
    response -> translate exceptions to HTTP.
    """
    _require_agent_lifecycle_enabled()
    try:
        return _service().create_agent(payload)
    except Exception as exc:  # noqa: BLE001 — translate all service errors to HTTP
        raise _translate_error(exc) from exc


@router.get("/agent/{agent_id}")
async def get_agent(agent_id: str) -> Dict[str, Any]:
    """Read a single agent lifecycle record by agent_id."""
    _require_agent_lifecycle_enabled()
    try:
        return _service().get_agent(agent_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/agents")
async def list_agents(
    state: Optional[str] = Query(default=None),
    parent_agent_id: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    """List agent lifecycle records with optional state / parent filter."""
    _require_agent_lifecycle_enabled()
    try:
        return _service().list_agents(
            state=state, parent_agent_id=parent_agent_id, limit=limit, offset=offset
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.put("/agent/{agent_id}")
async def update_agent(agent_id: str, payload: AgentLifecycleUpdate) -> Dict[str, Any]:
    """Update mutable attributes of an existing agent (not state transitions)."""
    _require_agent_lifecycle_enabled()
    try:
        return _service().update_agent(agent_id, payload)
    except Exception as exc:
        raise _translate_error(exc) from exc


# ---------------------------------------------------------------------------
# State machine
# ---------------------------------------------------------------------------


@router.post("/agent/{agent_id}/transition")
async def transition_state(
    agent_id: str, payload: AgentTransitionCreate
) -> Dict[str, Any]:
    """Transition an agent to a new state, validating against the state machine."""
    _require_agent_lifecycle_enabled()
    try:
        return _service().transition_state(
            agent_id=agent_id,
            to_state=payload.to_state,
            trigger=payload.trigger,
            reason=payload.reason,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


# ---------------------------------------------------------------------------
# Reputation scoring
# ---------------------------------------------------------------------------


@router.post("/agent/{agent_id}/reputation")
async def update_reputation(
    agent_id: str, payload: ReputationScoreUpdate
) -> Dict[str, Any]:
    """Update an agent's reputation score by outcome (or absolute override)."""
    _require_agent_lifecycle_enabled()
    try:
        return _service().update_reputation(
            agent_id=agent_id,
            outcome=payload.outcome,
            task_id=payload.task_id,
            reason=payload.reason,
            score_adjustment=payload.score_adjustment,
            new_score=payload.new_score,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/agent/{agent_id}/reputation")
async def get_reputation_history(
    agent_id: str,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    """Read the reputation score-change audit trail for an agent."""
    _require_agent_lifecycle_enabled()
    try:
        return _service().get_reputation_history(
            agent_id=agent_id, limit=limit, offset=offset
        )
    except Exception as exc:
        raise _translate_error(exc) from exc
