"""Unified orchestration execution API (NAOE §20).

Thin transport over ``common_lib.modules.agent_factory.orchestration``.
Provides execution lifecycle, subresources, and an execution-scoped SSE stream
whose first frame is a reconnect snapshot.
"""

from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from common_lib.modules.agent_factory.communication.models import MailboxMessageCreate
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
    StateTransitionError,
)
from common_lib.modules.agent_factory.orchestration.models import (
    OrchestrationExecutionCreate,
    OrchestrationExecutionUpdate,
)
from common_lib.modules.agent_factory.orchestration.service import OrchestrationService
from common_lib.modules.agent_factory.work_items.models import WorkItemCreate

router = APIRouter()


def get_orchestration_service() -> OrchestrationService:
    """Resolve per request so tests can override the engine."""
    return OrchestrationService(engine=get_agent_factory_engine())


class ExecutionMessageRequest(BaseModel):
    sender_agent_id: UUID | None = None
    recipient_agent_id: UUID
    subject: str
    body: dict[str, Any] = Field(default_factory=dict)
    message_type: str = "INFORMATION"
    priority: int = 5
    work_item_id: UUID | None = None
    correlation_id: str | None = None
    tenant_id: str = "default"


class ExecutionAgentRequest(BaseModel):
    agent_instance_id: UUID
    tenant_id: str = "default"


class ExecutionTaskRequest(BaseModel):
    title: str
    description: str | None = None
    work_type: str = "TASK"
    priority: int = 0
    assignee_agent_id: UUID | None = None
    dependencies: list[dict[str, Any]] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    tenant_id: str = "default"


def _raise_http(exc: Exception) -> None:
    if isinstance(exc, FeatureDisabledError):
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if isinstance(exc, ResourceNotFoundError):
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    if isinstance(exc, StateTransitionError):
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    if isinstance(exc, InvalidArgumentError):
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    raise HTTPException(status_code=500, detail=str(exc)) from exc


@router.post("/executions", response_model=dict)
def create_execution(
    req: OrchestrationExecutionCreate,
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        execution = service.create_execution(req, req.tenant_id)
        return execution.model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions", response_model=dict)
def list_executions(
    tenant_id: str = "default",
    status: str | None = None,
    kind: str | None = None,
    mission_id: UUID | None = None,
    convoy_id: UUID | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        executions = service.list_executions(
            tenant_id,
            status=status,
            kind=kind,
            mission_id=mission_id,
            convoy_id=convoy_id,
            limit=limit,
            offset=offset,
        )
        return {
            "items": [execution.model_dump(mode="json") for execution in executions],
            "count": len(executions),
        }
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions/{execution_id}", response_model=dict)
def get_execution(
    execution_id: UUID,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        return service.get_execution(execution_id, tenant_id).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.patch("/executions/{execution_id}", response_model=dict)
def update_execution(
    execution_id: UUID,
    req: OrchestrationExecutionUpdate,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        return service.update_execution(execution_id, req, tenant_id).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.post("/executions/{execution_id}/pause", response_model=dict)
def pause_execution(
    execution_id: UUID,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        return service.pause(execution_id, tenant_id).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.post("/executions/{execution_id}/resume", response_model=dict)
def resume_execution(
    execution_id: UUID,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        return service.resume(execution_id, tenant_id).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.post("/executions/{execution_id}/cancel", response_model=dict)
def cancel_execution(
    execution_id: UUID,
    tenant_id: str = "default",
    reason: str | None = None,
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        return service.cancel(execution_id, tenant_id, reason=reason).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions/{execution_id}/agents", response_model=dict)
def list_execution_agents(
    execution_id: UUID,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        agents = service.list_agents(execution_id, tenant_id)
        return {"items": agents, "count": len(agents)}
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.post("/executions/{execution_id}/agents", response_model=dict)
def add_execution_agent(
    execution_id: UUID,
    req: ExecutionAgentRequest,
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        execution = service.add_agent(execution_id, req.agent_instance_id, req.tenant_id)
        return execution.model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions/{execution_id}/tasks", response_model=dict)
def list_execution_tasks(
    execution_id: UUID,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        tasks = service.list_tasks(execution_id, tenant_id)
        return {
            "items": [task.model_dump(mode="json") for task in tasks],
            "count": len(tasks),
        }
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.post("/executions/{execution_id}/tasks", response_model=dict)
def add_execution_task(
    execution_id: UUID,
    req: ExecutionTaskRequest,
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        task = WorkItemCreate(
            title=req.title,
            description=req.description,
            work_type=req.work_type,
            priority=req.priority,
            assignee_agent_id=req.assignee_agent_id,
            dependencies=req.dependencies,
            acceptance_criteria=req.acceptance_criteria,
            tenant_id=req.tenant_id,
        )
        return service.add_task(execution_id, task, req.tenant_id).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions/{execution_id}/graph", response_model=dict)
def get_execution_graph(
    execution_id: UUID,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        return service.get_graph(execution_id, tenant_id)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions/{execution_id}/board", response_model=dict)
def get_execution_board(
    execution_id: UUID,
    tenant_id: str = "default",
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        board = service.get_board(execution_id, tenant_id)
        return {"board": board}
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions/{execution_id}/events", response_model=dict)
def list_execution_events(
    execution_id: UUID,
    tenant_id: str = "default",
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        return service.list_events(
            execution_id, tenant_id, limit=limit, offset=offset
        ).model_dump(mode="json")
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.post("/executions/{execution_id}/messages", response_model=dict)
def create_execution_message(
    execution_id: UUID,
    req: ExecutionMessageRequest,
    service: OrchestrationService = Depends(get_orchestration_service),
) -> dict[str, Any]:
    try:
        message = MailboxMessageCreate(
            sender_agent_id=req.sender_agent_id,
            recipient_agent_id=req.recipient_agent_id,
            mission_id=None,
            work_item_id=req.work_item_id,
            correlation_id=req.correlation_id,
            message_type=req.message_type,
            priority=req.priority,
            subject=req.subject,
            body=req.body,
            tenant_id=req.tenant_id,
        )
        result = service.create_message(execution_id, message, req.tenant_id)
        payload = result.message.model_dump(mode="json")
        payload["fanout"] = result.fanout.model_dump(mode="json")
        return payload
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)


@router.get("/executions/{execution_id}/events/stream")
async def stream_execution_events(
    request: Request,
    execution_id: UUID,
    tenant_id: str = "default",
    last_event_id: UUID | None = None,
    heartbeat_interval: int = Query(default=30, ge=5, le=300),
    service: OrchestrationService = Depends(get_orchestration_service),
):
    """SSE stream: first frame is a snapshot, then execution-filtered events."""
    try:
        # Validate before starting the streaming response.
        service.get_execution(execution_id, tenant_id)
    except Exception as exc:  # noqa: BLE001
        _raise_http(exc)

    async def event_generator():
        async for event in service.stream_execution(
            execution_id,
            tenant_id,
            last_event_id=last_event_id,
            heartbeat_interval=heartbeat_interval,
        ):
            if await request.is_disconnected():
                break
            kind = event.get("event", "message")
            data = event.get("data", {})
            if kind == "heartbeat":
                yield f": heartbeat {data.get('timestamp')}\n\n"
                continue
            yield f"event: {kind}\ndata: {json.dumps(data, default=str)}\n\n"

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
