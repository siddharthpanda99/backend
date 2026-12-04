"""Supervision routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    FeatureDisabledError,
    InvalidArgumentError,
    ResourceNotFoundError,
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_ENABLED,
    AGENT_FACTORY_SUPERVISION_ENABLED,
)
from common_lib.modules.agent_factory.supervision.models import (
    DesiredStateEntryCreate,
    DrainRequestCreate,
    HeartbeatBase,
    RecoveryActionCreate,
    SupervisorInstanceCreate,
)
from common_lib.modules.agent_factory.supervision.service import SupervisionService

router = APIRouter()
_service = SupervisionService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Agent Factory is disabled")
    if not AGENT_FACTORY_SUPERVISION_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Supervision is disabled")


def _safe_uuid(value: str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


# Request models
class SupervisorInstanceCreateRequest(BaseModel):
    role: str
    parent_supervisor_id: str | None = None
    agent_instance_id: str | None = None
    config: dict[str, Any] = {}
    status: str = "ACTIVE"
    tenant_id: str = "default"


class HeartbeatRequest(BaseModel):
    session_id: UUID
    execution_state: str
    tenant_id: str = "default"
    supervisor_id: UUID | None = None
    timestamp: str | None = None
    assignment: str | None = None
    progress_timestamp: str | None = None
    runtime_health: str | None = None
    resource_usage: dict[str, Any] = {}
    last_successful_operation: str | None = None
    hb_metadata: dict[str, Any] = {}


class HeartbeatConfigRequest(BaseModel):
    role: str | None = None
    interval_seconds: int = 30
    timeout_seconds: int = 120
    max_missed: int = 3
    warning_threshold_seconds: int = 60
    tenant_id: str = "default"


class RecoveryActionCreateRequest(BaseModel):
    session_id: UUID
    action_type: str
    tenant_id: str = "default"
    triggered_by: str | None = None
    payload: dict[str, Any] = {}


class DesiredStateEntryCreateRequest(BaseModel):
    entry_type: str
    name: str
    tenant_id: str = "default"
    desired_config: dict[str, Any] = {}
    conditions: dict[str, Any] = {}
    priority: int = 0
    is_active: bool = True


class DrainRequestCreateRequest(BaseModel):
    drain_mode: str
    tenant_id: str = "default"
    session_id: str | None = None
    agent_instance_id: str | None = None
    reason: str | None = None
    replacement_session_id: str | None = None
    transfer_assignments: bool = True
    timeout_seconds: int = 300
    persist_handoff: bool = True
    requested_by: str | None = None


class SupervisionConfigRequest(BaseModel):
    key: str
    value: dict[str, Any] = {}
    description: str | None = None
    tenant_id: str = "default"


# Supervisor Instance routes
@router.post("/supervisors", response_model=dict)
async def create_supervisor(req: SupervisorInstanceCreateRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        sup = SupervisorInstanceCreate(
            role=req.role,
            parent_supervisor_id=_safe_uuid(req.parent_supervisor_id),
            agent_instance_id=_safe_uuid(req.agent_instance_id),
            config=req.config,
            status=req.status,
            tenant_id=req.tenant_id,
        )
        return _service.create_supervisor(sup, req.tenant_id).model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/supervisors/{supervisor_id}", response_model=dict)
async def get_supervisor(
    supervisor_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.get_supervisor(supervisor_id, tenant_id).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/supervisors", response_model=dict)
async def list_supervisors(
    role: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        sups = _service.list_supervisors(
            tenant_id=tenant_id,
            role=role,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {
            "supervisors": [s.model_dump(mode="json") for s in sups],
            "count": len(sups),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Heartbeat routes
@router.post("/heartbeats", response_model=dict)
async def record_heartbeat(req: HeartbeatRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        hb = HeartbeatBase(
            session_id=req.session_id,
            execution_state=req.execution_state,
            supervisor_id=req.supervisor_id,
            assignment=req.assignment,
            resource_usage=req.resource_usage,
            runtime_health=req.runtime_health,
            last_successful_operation=req.last_successful_operation,
            hb_metadata=req.hb_metadata,
        )
        return _service.record_heartbeat(hb, req.tenant_id).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/heartbeats/missed", response_model=dict)
async def check_missed_heartbeats(tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return {"missed": _service.check_missed_heartbeats(tenant_id)}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/heartbeat-config", response_model=dict)
async def upsert_heartbeat_config(req: HeartbeatConfigRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        cfg = {
            "role": req.role,
            "interval_seconds": req.interval_seconds,
            "timeout_seconds": req.timeout_seconds,
            "max_missed": req.max_missed,
            "warning_threshold_seconds": req.warning_threshold_seconds,
        }
        return _service.upsert_heartbeat_config(cfg, req.tenant_id).model_dump(
            mode="json"
        )
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/heartbeat-config", response_model=dict)
async def get_heartbeat_config(
    role: str | None = None, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        cfg = _service.get_heartbeat_config(tenant_id, role)
        return cfg.model_dump(mode="json") if cfg else {}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Stalled detection
@router.get("/stalled", response_model=dict)
async def detect_stalled_agents(tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        reports = _service.detect_stalled_agents(tenant_id)
        return {
            "reports": [r.model_dump(mode="json") for r in reports],
            "count": len(reports),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/stalled/{report_id}/resolve", response_model=dict)
async def resolve_stalled_report(
    report_id: UUID, resolution: str | None = None, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.resolve_stalled_report(
            report_id=report_id,
            resolution_action=resolution,
            metadata=None,
            tenant_id=tenant_id,
        ).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Recovery actions
@router.post("/recovery-actions", response_model=dict)
async def create_recovery_action(req: RecoveryActionCreateRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        action = RecoveryActionCreate(
            session_id=req.session_id,
            action_type=req.action_type,
            triggered_by=req.triggered_by,
            payload=req.payload,
            tenant_id=req.tenant_id,
        )
        return _service.create_recovery_action(action, req.tenant_id).model_dump(
            mode="json"
        )
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/recovery-actions/{action_id}/execute", response_model=dict)
async def execute_recovery_action(
    action_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.execute_recovery_action(action_id, tenant_id).model_dump(
            mode="json"
        )
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Crash loop
@router.post("/crashes", response_model=dict)
async def record_crash(
    session_id: UUID,
    agent_instance_id: UUID,
    reason: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        result = _service.record_crash(
            session_id=session_id,
            agent_instance_id=agent_instance_id,
            crash_reason=reason,
            tenant_id=tenant_id,
        )
        return (
            result.model_dump(mode="json") if hasattr(result, "model_dump") else result
        )
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/crash-loop/{agent_instance_id}", response_model=dict)
async def check_crash_loop(
    agent_instance_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.check_crash_loop(agent_instance_id, tenant_id)
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Desired state reconciliation
@router.post("/desired-state", response_model=dict)
async def create_desired_state(req: DesiredStateEntryCreateRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        entry = DesiredStateEntryCreate(
            entry_type=req.entry_type,
            name=req.name,
            desired_config=req.desired_config,
            conditions=req.conditions,
            priority=req.priority,
            is_active=req.is_active,
            tenant_id=req.tenant_id,
        )
        return _service.create_desired_state(entry, req.tenant_id).model_dump(
            mode="json"
        )
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/desired-state", response_model=dict)
async def list_desired_state(
    entry_type: str | None = None, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        entries = _service.list_desired_state(tenant_id, entry_type)
        return {
            "entries": [e.model_dump(mode="json") for e in entries],
            "count": len(entries),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/reconcile", response_model=dict)
async def run_reconciliation(tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        reports = _service.run_reconciliation(tenant_id)
        return {
            "reports": [r.model_dump(mode="json") for r in reports],
            "count": len(reports),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Session adoption
@router.post("/session-adoption", response_model=dict)
async def adopt_session(
    session_id: UUID,
    current_controller_id: UUID,
    adoption_method: str = "HEARTBEAT_DISCOVERY",
    tenant_id: str = "default",
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.adopt_session(
            session_id=session_id,
            current_controller_id=current_controller_id,
            tenant_id=tenant_id,
            adoption_method=adoption_method,
        ).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Graceful draining
@router.post("/drain", response_model=dict)
async def request_drain(req: DrainRequestCreateRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        drain = DrainRequestCreate(
            session_id=_safe_uuid(req.session_id),
            agent_instance_id=_safe_uuid(req.agent_instance_id),
            drain_mode=req.drain_mode,
            reason=req.reason,
            replacement_session_id=_safe_uuid(req.replacement_session_id),
            transfer_assignments=req.transfer_assignments,
            timeout_seconds=req.timeout_seconds,
            persist_handoff=req.persist_handoff,
            requested_by=_safe_uuid(req.requested_by),
            tenant_id=req.tenant_id,
        )
        return _service.request_drain(drain, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/drain/{drain_id}/execute", response_model=dict)
async def execute_drain(drain_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.execute_drain(drain_id, tenant_id).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Config
@router.post("/config", response_model=dict)
async def set_config(req: SupervisionConfigRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        cfg = {
            "key": req.key,
            "value": req.value,
            "description": req.description,
        }
        return _service.set_config(cfg, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/config", response_model=dict)
async def get_config(key: str, tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        cfg = _service.get_config(key, tenant_id)
        return cfg.model_dump(mode="json") if cfg else {}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))
