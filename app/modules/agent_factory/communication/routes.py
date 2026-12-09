"""Communication routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
    StateTransitionError,
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_COMMUNICATION_ENABLED,
)
from common_lib.modules.agent_factory.communication.models import (
    MailboxMessageCreate,
    MailboxPollRequest,
    MessageAckRequest,
    SharedBoardCreate,
    SharedBoardEntryCreate,
    SharedBoardEntryUpdate,
    SessionHandoffCreate,
    ContextPrimeRequest,
    MailboxSubscriptionCreate,
)
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.communication.service import CommunicationService

router = APIRouter()


# Request/Response models
class MailboxMessageCreateRequest(BaseModel):
    sender_agent_id: str | None = None
    recipient_agent_id: str
    mission_id: str | None = None
    work_item_id: str | None = None
    correlation_id: str | None = None
    message_type: str
    priority: int = 5
    subject: str
    body: dict[str, Any] | None = None
    artifact_references: list[str] | None = None
    expires_at: str | None = None
    parent_message_id: str | None = None
    resolve_mentions: bool = True
    participant_agent_ids: list[str] | None = None
    tenant_id: str = "default"


class MailboxPollRequestModel(BaseModel):
    agent_instance_id: str
    message_types: list[str] | None = None
    limit: int = 10
    acknowledge: bool = False
    tenant_id: str = "default"


class MessageAckRequestModel(BaseModel):
    message_id: str
    agent_instance_id: str
    tenant_id: str = "default"


class MarkReadRequest(BaseModel):
    message_id: str
    agent_instance_id: str
    tenant_id: str = "default"


class SharedBoardCreateRequest(BaseModel):
    mission_id: str | None = None
    convoy_id: str | None = None
    name: str
    description: str | None = None
    tenant_id: str = "default"


class SharedBoardEntryCreateRequest(BaseModel):
    author_agent_id: str | None = None
    entry_type: str
    title: str
    content: dict[str, Any] | None = None
    artifact_references: list[str] | None = None
    tenant_id: str = "default"


class SharedBoardEntryUpdateRequest(BaseModel):
    title: str | None = None
    content: dict[str, Any] | None = None
    artifact_references: list[str] | None = None


class SessionHandoffCreateRequest(BaseModel):
    agent_id: str
    previous_session_id: str
    next_session_id: str | None = None
    work_item_id: str | None = None
    objective: str
    completed_work: list[str] | None = None
    outstanding_work: list[str] | None = None
    decisions: list[str] | None = None
    discovered_information: list[str] | None = None
    blockers: list[str] | None = None
    artifacts: list[str] | None = None
    next_actions: list[str] | None = None
    relevant_context: dict[str, Any] | None = None
    tenant_id: str = "default"


class ContextPrimeRequestModel(BaseModel):
    agent_id: str
    session_id: str
    mission_id: str | None = None
    work_item_id: str | None = None
    max_memory_items: int = 50
    max_mailbox_messages: int = 20
    tenant_id: str = "default"


class MailboxSubscriptionCreateRequest(BaseModel):
    agent_instance_id: str
    event_types: list[str]
    filter_config: dict[str, Any] | None = None
    tenant_id: str = "default"


# Service instance (shared nexus_db engine via the Agent Factory engine (psycopg2-pinned))
_service = CommunicationService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_COMMUNICATION_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Communication is disabled")


def _safe_uuid(value: str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


# Mailbox routes
@router.post("/mailbox", response_model=dict)
async def send_message(req: MailboxMessageCreateRequest) -> dict[str, Any]:
    """Send a message to an agent's mailbox."""
    try:
        _check_enabled(req.tenant_id)
        message = MailboxMessageCreate(
            sender_agent_id=_safe_uuid(req.sender_agent_id),
            recipient_agent_id=UUID(req.recipient_agent_id),
            mission_id=_safe_uuid(req.mission_id),
            work_item_id=_safe_uuid(req.work_item_id),
            correlation_id=req.correlation_id,
            message_type=req.message_type,
            priority=req.priority,
            subject=req.subject,
            body=req.body or {},
            artifact_references=req.artifact_references or [],
            expires_at=req.expires_at,
            parent_message_id=_safe_uuid(req.parent_message_id),
        )
        participant_ids = None
        if req.participant_agent_ids is not None:
            participant_ids = [
                uid
                for uid in (_safe_uuid(v) for v in req.participant_agent_ids)
                if uid is not None
            ]
        result = _service.send_message(
            message,
            req.tenant_id,
            resolve_mentions=req.resolve_mentions,
            participant_agent_ids=participant_ids,
            return_audit=True,
        )
        payload = result.message.model_dump(mode="json")
        payload["fanout"] = result.fanout.model_dump(mode="json")
        return payload
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/mailbox/broadcast", response_model=dict)
async def send_broadcast(
    sender_agent_id: str | None,
    subject: str,
    body: dict[str, Any],
    message_type: str = "INFORMATION",
    mission_id: str | None = None,
    convoy_id: str | None = None,
    priority: int = 5,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Send broadcast message to multiple agents."""
    try:
        _check_enabled(tenant_id)
        result = _service.send_broadcast(
            _safe_uuid(sender_agent_id),
            subject,
            body,
            message_type,
            _safe_uuid(mission_id),
            _safe_uuid(convoy_id),
            priority,
            tenant_id,
        )
        return {"sent": result}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/mailbox/{message_id}", response_model=dict)
async def get_message(message_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a message."""
    try:
        _check_enabled(tenant_id)
        result = _service.get_message(message_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/mailbox/{message_id}/fanout", response_model=dict)
async def get_message_fanout(
    message_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get the fan-out audit by primary message ID or any mailbox copy ID."""
    try:
        _check_enabled(tenant_id)
        result = _service.get_message_fanout(message_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/mailbox/poll", response_model=dict)
async def poll_mailbox(req: MailboxPollRequestModel) -> dict[str, Any]:
    """Poll mailbox for messages."""
    try:
        _check_enabled(req.tenant_id)
        request = MailboxPollRequest(
            agent_instance_id=UUID(req.agent_instance_id),
            message_types=req.message_types,
            limit=req.limit,
            acknowledge=req.acknowledge,
        )
        result = _service.poll_mailbox(request)
        return result.model_dump(mode="json")
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/mailbox/ack", response_model=dict)
async def acknowledge_message(req: MessageAckRequestModel) -> dict[str, Any]:
    """Acknowledge message receipt."""
    try:
        _check_enabled(req.tenant_id)
        request = MessageAckRequest(
            message_id=UUID(req.message_id),
            agent_instance_id=UUID(req.agent_instance_id),
        )
        result = _service.acknowledge_message(request)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/mailbox/read", response_model=dict)
async def mark_read(req: MarkReadRequest) -> dict[str, Any]:
    """Mark message as read."""
    try:
        _check_enabled(req.tenant_id)
        result = _service.mark_read(
            UUID(req.message_id), UUID(req.agent_instance_id), req.tenant_id
        )
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/mailbox/unread/{agent_instance_id}", response_model=dict)
async def list_unread(
    agent_instance_id: UUID,
    limit: int = 100,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List unread messages for an agent."""
    try:
        _check_enabled(tenant_id)
        messages = _service.list_unread(agent_instance_id, tenant_id, limit)
        return {
            "messages": [m.model_dump(mode="json") for m in messages],
            "count": len(messages),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Subscription routes
@router.post("/subscriptions", response_model=dict)
async def subscribe(req: MailboxSubscriptionCreateRequest) -> dict[str, Any]:
    """Subscribe to mailbox events."""
    try:
        _check_enabled(req.tenant_id)
        sub = MailboxSubscriptionCreate(
            agent_instance_id=UUID(req.agent_instance_id),
            event_types=req.event_types,
            filter_config=req.filter_config or {},
        )
        result = _service.subscribe(sub, req.tenant_id)
        return result.model_dump(mode="json")
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/subscriptions/{subscription_id}", response_model=dict)
async def unsubscribe(
    subscription_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Unsubscribe from mailbox events."""
    try:
        _check_enabled(tenant_id)
        _service.unsubscribe(subscription_id, tenant_id)
        return {"success": True}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/subscriptions", response_model=dict)
async def list_subscriptions(
    agent_instance_id: UUID | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List subscriptions."""
    try:
        _check_enabled(tenant_id)
        subs = _service.list_subscriptions(tenant_id, agent_instance_id)
        return {
            "subscriptions": [s.model_dump(mode="json") for s in subs],
            "count": len(subs),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Shared Board routes
@router.post("/boards", response_model=dict)
async def create_board(req: SharedBoardCreateRequest) -> dict[str, Any]:
    """Create a shared board."""
    try:
        _check_enabled(req.tenant_id)
        board = SharedBoardCreate(
            mission_id=_safe_uuid(req.mission_id),
            convoy_id=_safe_uuid(req.convoy_id),
            name=req.name,
            description=req.description,
        )
        result = _service.create_board(board, req.tenant_id)
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/boards/{board_id}", response_model=dict)
async def get_board(board_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a shared board."""
    try:
        _check_enabled(tenant_id)
        result = _service.get_board(board_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/boards", response_model=dict)
async def list_boards(
    mission_id: str | None = None,
    convoy_id: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List shared boards."""
    try:
        _check_enabled(tenant_id)
        boards = _service.list_boards(
            tenant_id, _safe_uuid(mission_id), _safe_uuid(convoy_id)
        )
        return {
            "boards": [b.model_dump(mode="json") for b in boards],
            "count": len(boards),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/boards/{board_id}/entries", response_model=dict)
async def add_board_entry(
    board_id: UUID, req: SharedBoardEntryCreateRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Add a board entry."""
    try:
        _check_enabled(req.tenant_id)
        entry = SharedBoardEntryCreate(
            author_agent_id=_safe_uuid(req.author_agent_id),
            entry_type=req.entry_type,
            title=req.title,
            content=req.content or {},
            artifact_references=req.artifact_references or [],
        )
        result = _service.add_board_entry(board_id, entry, req.tenant_id)
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/boards/{board_id}/entries/{entry_id}", response_model=dict)
async def update_board_entry(
    board_id: UUID,
    entry_id: str,
    req: SharedBoardEntryUpdateRequest,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Update a board entry."""
    try:
        _check_enabled(tenant_id)
        update = SharedBoardEntryUpdate(
            title=req.title,
            content=req.content,
            artifact_references=req.artifact_references,
        )
        result = _service.update_board_entry(board_id, entry_id, update, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/boards/{board_id}/entries/{entry_id}", response_model=dict)
async def delete_board_entry(
    board_id: UUID, entry_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Delete a board entry."""
    try:
        _check_enabled(tenant_id)
        _service.delete_board_entry(board_id, entry_id, tenant_id)
        return {"success": True}
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Session Handoff routes
@router.post("/handoffs", response_model=dict)
async def create_handoff(req: SessionHandoffCreateRequest) -> dict[str, Any]:
    """Create a session handoff."""
    try:
        _check_enabled(req.tenant_id)
        handoff = SessionHandoffCreate(
            agent_id=UUID(req.agent_id),
            previous_session_id=UUID(req.previous_session_id),
            next_session_id=_safe_uuid(req.next_session_id),
            work_item_id=_safe_uuid(req.work_item_id),
            objective=req.objective,
            completed_work=req.completed_work or [],
            outstanding_work=req.outstanding_work or [],
            decisions=req.decisions or [],
            discovered_information=req.discovered_information or [],
            blockers=req.blockers or [],
            artifacts=req.artifacts or [],
            next_actions=req.next_actions or [],
            relevant_context=req.relevant_context or {},
        )
        result = _service.create_handoff(handoff, req.tenant_id)
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/handoffs/{handoff_id}/commit", response_model=dict)
async def commit_handoff(
    handoff_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Commit a handoff."""
    try:
        _check_enabled(tenant_id)
        result = _service.commit_handoff(handoff_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/handoffs/{handoff_id}", response_model=dict)
async def get_handoff(handoff_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a handoff."""
    try:
        _check_enabled(tenant_id)
        result = _service.get_handoff(handoff_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/handoffs", response_model=dict)
async def list_handoffs(
    agent_id: str | None = None,
    previous_session_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List handoffs."""
    try:
        _check_enabled(tenant_id)
        handoffs = _service.list_handoffs(
            tenant_id,
            _safe_uuid(agent_id),
            _safe_uuid(previous_session_id),
            limit,
            offset,
        )
        return {
            "handoffs": [h.model_dump(mode="json") for h in handoffs],
            "count": len(handoffs),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Context Prime route
@router.post("/prime", response_model=dict)
async def prime_context(req: ContextPrimeRequestModel) -> dict[str, Any]:
    """Bootstrap agent execution context."""
    try:
        _check_enabled(req.tenant_id)
        request = ContextPrimeRequest(
            agent_id=UUID(req.agent_id),
            session_id=UUID(req.session_id),
            mission_id=_safe_uuid(req.mission_id),
            work_item_id=_safe_uuid(req.work_item_id),
            max_memory_items=req.max_memory_items,
            max_mailbox_messages=req.max_mailbox_messages,
        )
        result = _service.prime(request)
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))
