"""Collaboration — REST API routes.

Mounted at ``/api/v1/collaboration``. All logic delegates to
``common_lib.modules.collaboration`` (thin-router convention, rule 07).
Every public entry point is fail-closed gated by the master
``COLLABORATION_ENABLED`` flag (rule 13 — checked at the entry point,
before the service's own sub-flag checks).
"""

from __future__ import annotations

import logging
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from common_lib.modules.collaboration import CollaborationService
from common_lib.modules.collaboration.exceptions import (
    BlackboardConflictError,
    CollaborationConflictError,
    CollaborationError,
    CollaborationFeatureDisabledError,
    CollaborationNotFoundError,
    CollaborationValidationError,
    ConsultationExpiredError,
    DuplicateVoteError,
    MessageDeliveryError,
    ResolutionRejectedError,
    VotingClosedError,
)
from common_lib.modules.collaboration.feature_flags import (
    COLLABORATION_ENABLED,
    is_enabled,
)
from common_lib.modules.collaboration.schemas import (
    BlackboardEntryCreate,
    ConsensusProposalCreate,
    ConsultationRequestCreate,
    DisagreementCreate,
    MessageCreate,
    ResolutionRecord,
    TallyResult,
    VoteCast,
)

logger = logging.getLogger(__name__)

router = APIRouter(tags=["collaboration"])


def _service() -> CollaborationService:
    return CollaborationService()


def _require_collaboration_enabled() -> None:
    """Fail-closed: raise 503 when the master collaboration flag is off.

    Checked at the entry point of every handler (rule 13). The service
    methods additionally gate on their sub-flags; the master flag check
    here is the circuit breaker that short-circuits everything when the
    module is disabled.
    """
    if not is_enabled(COLLABORATION_ENABLED):
        raise HTTPException(
            status_code=503,
            detail="collaboration feature is disabled",
        )


def _translate_error(exc: Exception) -> HTTPException:
    """Map collaboration service exceptions to HTTP responses (rule 10).

    The service raises typed exceptions from ``exceptions.py``; the router
    translates them to the appropriate HTTP status codes.
    """
    if isinstance(exc, ConsultationExpiredError):
        return HTTPException(status_code=410, detail=exc.message)
    if isinstance(exc, VotingClosedError):
        return HTTPException(status_code=410, detail=exc.message)
    if isinstance(exc, CollaborationFeatureDisabledError):
        return HTTPException(status_code=503, detail=exc.message)
    if isinstance(exc, CollaborationNotFoundError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, CollaborationValidationError):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, CollaborationConflictError):
        return HTTPException(status_code=409, detail=exc.message)
    if isinstance(exc, MessageDeliveryError):
        return HTTPException(status_code=503, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ── Request schemas (route-local, extend the canonical Pydantic contracts) ─


class MarkMessageReadRequest(BaseModel):
    agent_id: str = Field(
        ..., description="Id of the recipient agent marking the message read."
    )


class ConsultationRespondRequest(BaseModel):
    responding_agent_id: str = Field(..., description="Id of the responding agent.")
    response: dict[str, Any] = Field(
        default_factory=dict, description="The peer's response payload."
    )


class DisagreementResolveRequest(BaseModel):
    resolution: dict[str, Any] = Field(..., description="The recorded resolution.")
    resolved_by: str = Field(..., description="Id of the resolving agent.")
    status: str = Field(
        default="resolved", description="resolved | mediating | open | unresolved"
    )


# ── Message protocol (COLLABORATION_MESSAGE_PROTOCOL) ───────────────


@router.post("/message/send", tags=["collaboration"])
async def send_message(req: MessageCreate) -> Dict[str, Any]:
    """Send a typed message from one agent to another (or broadcast).

    Parse input -> call CollaborationService.send_message -> shape Pydantic
    response -> translate exceptions to HTTP.
    """
    _require_collaboration_enabled()
    try:
        return _service().send_message(
            sender_agent_id=req.sender_agent_id,
            message_type=req.message_type,
            subject=req.subject,
            payload=req.payload,
            recipient_agent_id=req.recipient_agent_id,
            correlation_id=req.correlation_id,
            trace_id=req.trace_id,
            expires_at=req.expires_at.isoformat() if req.expires_at else None,
        )
    except Exception as exc:  # noqa: BLE001 — translate all service errors to HTTP
        raise _translate_error(exc) from exc


@router.get("/message/{message_id}", tags=["collaboration"])
async def get_message(message_id: str) -> Dict[str, Any]:
    """Fetch a single message by id."""
    _require_collaboration_enabled()
    try:
        return _service().get_message(message_id=message_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/messages", tags=["collaboration"])
async def list_messages(
    agent_id: Optional[str] = Query(
        default=None, description="Filter to messages sent to/from this agent."
    ),
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    """List messages, newest first, optionally filtered by agent."""
    _require_collaboration_enabled()
    try:
        return _service().list_messages(agent_id=agent_id, limit=limit, offset=offset)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/message/{message_id}/read", tags=["collaboration"])
async def mark_message_read(
    message_id: str, req: MarkMessageReadRequest
) -> Dict[str, Any]:
    """Mark a message read (by its recipient)."""
    _require_collaboration_enabled()
    try:
        return _service().mark_message_read(
            message_id=message_id, agent_id=req.agent_id
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


# ── Shared blackboard (COLLABORATION_SHARED_BLACKBOARD) ─────────────


@router.post("/blackboard/entry/write", tags=["collaboration"])
async def write_entry(req: BlackboardEntryCreate) -> Dict[str, Any]:
    """Write (create or overwrite) a blackboard entry with optimistic versioning."""
    _require_collaboration_enabled()
    try:
        return _service().write_entry(
            blackboard_id=req.blackboard_id,
            key=req.key,
            value=req.value,
            created_by=req.created_by,
            ttl_seconds=req.ttl_seconds,
            tags=req.tags,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/blackboard/entry/{entry_id}", tags=["collaboration"])
async def read_entry(
    entry_id: str,
    blackboard_id: str = Query(
        default="default", description="Name of the blackboard the entry belongs to."
    ),
) -> Dict[str, Any]:
    """Read a single blackboard entry (404 if missing)."""
    _require_collaboration_enabled()
    try:
        return _service().read_entry(blackboard_id=blackboard_id, key=entry_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/blackboard/entries", tags=["collaboration"])
async def list_entries(
    blackboard_id: Optional[str] = Query(
        default=None, description="Scope entries to one blackboard."
    ),
    limit: int = Query(default=50, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
) -> Dict[str, Any]:
    """List blackboard entries, newest first, optionally scoped to one blackboard."""
    _require_collaboration_enabled()
    try:
        return _service().list_entries(
            blackboard_id=blackboard_id, limit=limit, offset=offset
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


# ── Peer consultation (COLLABORATION_PEER_CONSULTATION) ─────────────


@router.post("/consultation/request", tags=["collaboration"])
async def request_consultation(req: ConsultationRequestCreate) -> Dict[str, Any]:
    """Request input from a peer (or any peer if target_agent_id is None)."""
    _require_collaboration_enabled()
    try:
        return _service().request_consultation(
            requesting_agent_id=req.requesting_agent_id,
            subject=req.subject,
            context=req.context,
            target_agent_id=req.target_agent_id,
            deadline=req.deadline.isoformat() if req.deadline else None,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/consultation/{request_id}/respond", tags=["collaboration"])
async def respond_to_consultation(
    request_id: str, req: ConsultationRespondRequest
) -> Dict[str, Any]:
    """Respond to an open consultation request."""
    _require_collaboration_enabled()
    try:
        return _service().respond_to_consultation(
            request_id=request_id,
            responding_agent_id=req.responding_agent_id,
            response=req.response,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


# ── Consensus / voting (COLLABORATION_CONSENSUS_VOTING) ─────────────


@router.post("/proposal/create", tags=["collaboration"])
async def create_proposal(req: ConsensusProposalCreate) -> Dict[str, Any]:
    """Create a consensus proposal to be voted on."""
    _require_collaboration_enabled()
    try:
        return _service().create_proposal(
            proposer_agent_id=req.proposer_agent_id,
            title=req.title,
            description=req.description,
            options=req.options,
            threshold=req.threshold,
            deadline=req.deadline.isoformat() if req.deadline else None,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/proposal/{proposal_id}/vote", tags=["collaboration"])
async def cast_vote(proposal_id: str, req: VoteCast) -> Dict[str, Any]:
    """Cast a vote on an open proposal (one vote per voter)."""
    _require_collaboration_enabled()
    try:
        return _service().cast_vote(
            proposal_id=proposal_id,
            voter_agent_id=req.voter_agent_id,
            vote=req.vote,
            rationale=req.rationale,
            weight=req.weight,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/proposal/{proposal_id}/tally", tags=["collaboration"])
async def tally_votes(proposal_id: str) -> Dict[str, Any]:
    """Tally votes and close the proposal if threshold reached."""
    _require_collaboration_enabled()
    try:
        return _service().tally_votes(proposal_id=proposal_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


# ── Disagreement resolution (COLLABORATION_DISAGREEMENT_RESOLUTION) ─


@router.post("/disagreement/escalate", tags=["collaboration"])
async def escalate_disagreement(req: DisagreementCreate) -> Dict[str, Any]:
    """Escalate a disagreement for mediation."""
    _require_collaboration_enabled()
    try:
        return _service().escalate_disagreement(
            escalated_by=req.escalated_by,
            proposal_id=req.proposal_id,
            mediator_agent_id=req.mediator_agent_id,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/disagreement/{disagreement_id}/resolve", tags=["collaboration"])
async def record_resolution(
    disagreement_id: str, req: DisagreementResolveRequest
) -> Dict[str, Any]:
    """Record a resolution for an escalated disagreement."""
    _require_collaboration_enabled()
    try:
        return _service().record_resolution(
            disagreement_id=disagreement_id,
            resolved_by=req.resolved_by,
            resolution=req.resolution,
            status=req.status,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc
