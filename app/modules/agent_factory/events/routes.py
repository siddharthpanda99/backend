"""Event routes for Agent Factory (spec §17).

Provides REST API for event publishing, querying, SSE streaming,
subscription management, and dead letter queue operations.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.events.schemas import (
    EventPublishRequest,
    EventPublishResponse,
    EventQueryParams,
    EventListResponse,
    EventStreamParams,
    SubscriptionCreateRequest,
    SubscriptionUpdateRequest,
    SubscriptionResponse,
    DLQQueryParams,
    DLQListResponse,
    DLQResolveRequest,
    EventStatsResponse,
    EventStoreHealthResponse,
)
from common_lib.modules.agent_factory.events.service import EventStoreService
from common_lib.modules.agent_factory.feature_flags import AGENT_FACTORY_EVENTS_ENABLED
from common_lib.modules.agent_factory.exceptions import FeatureDisabledError

router = APIRouter()


def _get_service() -> EventStoreService:
    """Get EventStoreService with shared memory store engine."""
    if not hasattr(_get_service, "_instance"):
        _get_service._instance = EventStoreService(engine=get_agent_factory_engine())
    return _get_service._instance


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_EVENTS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Events are disabled")


# -------------------------------------------------------------------------
# Event Publishing
# -------------------------------------------------------------------------


@router.post("/events", response_model=EventPublishResponse)
async def publish_event(req: EventPublishRequest) -> EventPublishResponse:
    """Publish an event to the event store with idempotent deduplication."""
    try:
        _check_enabled(req.tenant_id)
        service = _get_service()
        return service.publish_event(req, req.tenant_id)
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/events/batch", response_model=dict[str, Any])
async def publish_event_batch(requests: list[EventPublishRequest]) -> dict[str, Any]:
    """Publish multiple events atomically in a single transaction."""
    try:
        if not requests:
            raise HTTPException(status_code=400, detail="Empty batch")

        tenant_id = requests[0].tenant_id or "default"
        _check_enabled(tenant_id)

        service = _get_service()
        results = service.publish_event_batch(requests, tenant_id)
        return {"results": [r.model_dump(mode="json") for r in results]}
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------------------
# Event Query
# -------------------------------------------------------------------------


@router.get("/events", response_model=EventListResponse)
async def get_events(
    event_type: str | None = None,
    category: str | None = None,
    mission_id: UUID | None = None,
    agent_instance_id: UUID | None = None,
    session_id: UUID | None = None,
    work_item_id: UUID | None = None,
    formula_id: UUID | None = None,
    molecule_id: UUID | None = None,
    convoy_id: UUID | None = None,
    order_id: UUID | None = None,
    correlation_id: str | None = None,
    causation_id: str | None = None,
    trace_id: str | None = None,
    delivery_status: str | None = None,
    from_timestamp: str | None = None,
    to_timestamp: str | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    order_by: str = Query(
        default="created_at", pattern="^(created_at|updated_at|event_type)$"
    ),
    order_desc: bool = True,
    tenant_id: str = "default",
) -> EventListResponse:
    """List events with filtering and pagination."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()

        params = EventQueryParams(
            event_type=event_type,
            category=category,
            tenant_id=tenant_id,
            mission_id=mission_id,
            agent_instance_id=agent_instance_id,
            session_id=session_id,
            work_item_id=work_item_id,
            formula_id=formula_id,
            molecule_id=molecule_id,
            convoy_id=convoy_id,
            order_id=order_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            trace_id=trace_id,
            delivery_status=delivery_status,
            from_timestamp=from_timestamp,
            to_timestamp=to_timestamp,
            limit=limit,
            offset=offset,
            order_by=order_by,
            order_desc=order_desc,
        )
        return service.list_events(params)
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/events/{event_id}", response_model=dict[str, Any])
async def get_event(event_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a single event by ID."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        event = service.get_event(event_id, tenant_id)
        return event.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------------------
# SSE Streaming
# -------------------------------------------------------------------------


@router.get("/events/stream")
async def stream_events(
    request: Request,
    event_types: list[str] | None = Query(default=None),
    categories: list[str] | None = Query(default=None),
    mission_id: UUID | None = None,
    agent_instance_id: UUID | None = None,
    session_id: UUID | None = None,
    convoy_id: UUID | None = None,
    correlation_id: str | None = None,
    last_event_id: UUID | None = None,
    heartbeat_interval: int = Query(default=30, ge=5, le=300),
    tenant_id: str = "default",
):
    """Server-Sent Events stream for real-time event delivery."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()

        params = EventStreamParams(
            event_types=event_types,
            categories=categories,
            tenant_id=tenant_id,
            mission_id=mission_id,
            agent_instance_id=agent_instance_id,
            session_id=session_id,
            convoy_id=convoy_id,
            correlation_id=correlation_id,
            last_event_id=last_event_id,
            heartbeat_interval=heartbeat_interval,
        )

        async def event_generator():
            async for event in service.stream_events(params):
                # Check for client disconnect
                if await request.is_disconnected():
                    break

                if event["event"] == "message":
                    yield f"data: {event['data']}\n\n"
                elif event["event"] == "heartbeat":
                    yield f": heartbeat {event['data']['timestamp']}\n\n"

        return StreamingResponse(
            event_generator(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-cache",
                "Connection": "keep-alive",
                "X-Accel-Buffering": "no",
            },
        )
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------------------
# Event Delivery Tracking (Idempotent Consumers)
# -------------------------------------------------------------------------


@router.post("/events/{event_id}/delivered", response_model=dict[str, Any])
async def mark_event_delivered(
    event_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Mark an event as successfully delivered (called by consumer after processing)."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        event = service.mark_delivered(event_id, tenant_id)
        return event.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/events/{event_id}/failed", response_model=dict[str, Any])
async def mark_event_failed(
    event_id: UUID,
    error: str,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Mark an event delivery as failed (increments attempt count, moves to DLQ after max retries)."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        event = service.mark_failed(event_id, error, tenant_id)
        return event.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------------------
# Subscriptions
# -------------------------------------------------------------------------


@router.post("/subscriptions", response_model=SubscriptionResponse)
async def create_subscription(req: SubscriptionCreateRequest) -> SubscriptionResponse:
    """Create an event subscription for SSE, webhook, or polling delivery."""
    try:
        tenant_id = req.tenant_id or "default"
        _check_enabled(tenant_id)
        service = _get_service()
        return service.create_subscription(req, tenant_id)
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/subscriptions", response_model=list[dict[str, Any]])
async def list_subscriptions(
    subscriber_id: str | None = None,
    active_only: bool = True,
    tenant_id: str = "default",
) -> list[dict[str, Any]]:
    """List event subscriptions."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        subs = service.list_subscriptions(tenant_id, subscriber_id, active_only)
        return [s.model_dump(mode="json") for s in subs]
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/subscriptions/{subscription_id}", response_model=dict[str, Any])
async def get_subscription(
    subscription_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get a subscription by ID."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        sub = service.get_subscription(subscription_id, tenant_id)
        return sub.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/subscriptions/{subscription_id}", response_model=dict[str, Any])
async def update_subscription(
    subscription_id: UUID,
    req: SubscriptionUpdateRequest,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Update an event subscription."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        sub = service.update_subscription(subscription_id, req, tenant_id)
        return sub.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/subscriptions/{subscription_id}", response_model=dict[str, bool])
async def delete_subscription(
    subscription_id: UUID, tenant_id: str = "default"
) -> dict[str, bool]:
    """Delete (deactivate) an event subscription."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        success = service.delete_subscription(subscription_id, tenant_id)
        return {"success": success}
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------------------
# Dead Letter Queue
# -------------------------------------------------------------------------


@router.get("/dlq", response_model=DLQListResponse)
async def list_dlq(
    event_type: str | None = None,
    failure_reason: str | None = None,
    subscription_id: UUID | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    tenant_id: str = "default",
) -> DLQListResponse:
    """List dead letter queue entries."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()

        params = DLQQueryParams(
            tenant_id=tenant_id,
            event_type=event_type,
            failure_reason=failure_reason,
            subscription_id=subscription_id,
            limit=limit,
            offset=offset,
        )
        return service.list_dlq(params)
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/dlq/{dlq_id}", response_model=dict[str, Any])
async def get_dlq_entry(dlq_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a DLQ entry by ID."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        entry = service.get_dlq_entry(dlq_id, tenant_id)
        return entry.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/dlq/{dlq_id}/resolve", response_model=dict[str, Any])
async def resolve_dlq(
    dlq_id: UUID,
    req: DLQResolveRequest,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Resolve a DLQ entry (RETRIED, IGNORED, FIXED)."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        entry = service.resolve_dlq(dlq_id, req, tenant_id)
        return entry.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/dlq/{dlq_id}/retry", response_model=dict[str, Any])
async def retry_dlq_entry(dlq_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Retry a DLQ entry by resetting its event to PENDING."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        event = service.retry_dlq_entry(dlq_id, tenant_id)
        return event.model_dump(mode="json")
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


# -------------------------------------------------------------------------
# Stats & Health
# -------------------------------------------------------------------------


@router.get("/stats", response_model=EventStatsResponse)
async def get_event_stats(tenant_id: str = "default") -> EventStatsResponse:
    """Get event store statistics."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        return service.get_stats(tenant_id)
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/health", response_model=EventStoreHealthResponse)
async def health_check(tenant_id: str = "default") -> EventStoreHealthResponse:
    """Event store health check."""
    try:
        _check_enabled(tenant_id)
        service = _get_service()
        return service.health_check(tenant_id)
    except FeatureDisabledError as e:
        raise HTTPException(status_code=403, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/types", response_model=dict[str, Any])
async def list_event_types() -> dict[str, Any]:
    """List all supported event types per spec §17."""
    try:
        # This doesn't need feature flag check as it's just metadata
        from common_lib.modules.agent_factory.events.nodes import (
            list_event_types as list_types_fn,
        )

        return list_types_fn()
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
