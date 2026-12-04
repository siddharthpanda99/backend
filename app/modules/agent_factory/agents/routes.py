"""Agent Profile, Instance, Session routes for Agent Factory."""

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
from common_lib.modules.agent_factory.feature_flags import AGENT_FACTORY_AGENTS_ENABLED
from common_lib.modules.agent_factory.agents.models import (
    AgentProfileCreate,
    AgentProfileUpdate,
    AgentInstanceCreate,
    AgentInstanceUpdate,
    AgentSessionCreate,
    AgentSessionUpdate,
    HandoffRecord,
)
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.agents.service import (
    AgentProfileService,
    AgentInstanceService,
    AgentSessionService,
)

router = APIRouter()

# Services (shared nexus_db engine via the Agent Factory engine (psycopg2-pinned))
_profile_service = AgentProfileService(engine=get_agent_factory_engine())
_instance_service = AgentInstanceService(engine=get_agent_factory_engine())
_session_service = AgentSessionService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_AGENTS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Agent management is disabled")


# =============================================================================
# Request/Response Models
# =============================================================================


class AgentProfileCreateRequest(BaseModel):
    name: str
    role: str
    description: str | None = None
    profile: dict[str, Any] | None = None
    model_preferences: dict[str, Any] | None = None
    runtime_preferences: dict[str, Any] | None = None
    memory_scope: dict[str, Any] | None = None
    specialization: str | None = None
    concurrency_policy: dict[str, Any] | None = None
    session_policy: dict[str, Any] | None = None
    lifecycle_policy: dict[str, Any] | None = None
    permissions: dict[str, Any] | None = None
    tenant_id: str = "default"


class AgentProfileUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    role: str | None = None
    profile: dict[str, Any] | None = None
    model_preferences: dict[str, Any] | None = None
    runtime_preferences: dict[str, Any] | None = None
    memory_scope: dict[str, Any] | None = None
    specialization: str | None = None
    concurrency_policy: dict[str, Any] | None = None
    session_policy: dict[str, Any] | None = None
    lifecycle_policy: dict[str, Any] | None = None
    permissions: dict[str, Any] | None = None
    status: str | None = None
    metadata: dict[str, Any] | None = None


class AgentInstanceCreateRequest(BaseModel):
    profile_id: str
    runtime_provider: str
    runtime_instance_id: str | None = None
    model: str | None = None
    execution_environment: dict[str, Any] | None = None
    configuration_hash: str | None = None
    tenant_id: str = "default"


class AgentInstanceUpdateRequest(BaseModel):
    runtime_instance_id: str | None = None
    model: str | None = None
    execution_environment: dict[str, Any] | None = None
    process_id: int | None = None
    status: str | None = None
    resource_usage: dict[str, Any] | None = None
    termination_reason: str | None = None


class AgentSessionCreateRequest(BaseModel):
    agent_id: str
    runtime_provider: str
    runtime_instance_id: str | None = None
    model: str | None = None
    execution_environment: dict[str, Any] | None = None
    process_id: int | None = None
    configuration_hash: str | None = None
    tenant_id: str = "default"


class AgentSessionUpdateRequest(BaseModel):
    runtime_instance_id: str | None = None
    model: str | None = None
    execution_environment: dict[str, Any] | None = None
    process_id: int | None = None
    status: str | None = None
    last_heartbeat: str | None = None
    context_reference: str | None = None
    checkpoint_reference: str | None = None
    parent_session_id: str | None = None
    predecessor_session_id: str | None = None
    resource_usage: dict[str, Any] | None = None
    termination_reason: str | None = None


class TransitionRequest(BaseModel):
    new_status: str


class HandoffRequest(BaseModel):
    previous_session_id: str
    next_session_id: str
    work_item_id: str | None = None
    objective: str = ""
    completed_work: list[str] | None = None
    outstanding_work: list[str] | None = None
    decisions: list[str] | None = None
    discovered_information: list[str] | None = None
    blockers: list[str] | None = None
    artifacts: list[dict[str, Any]] | None = None
    next_actions: list[str] | None = None
    relevant_context: dict[str, Any] | None = None
    tenant_id: str = "default"


# =============================================================================
# Agent Profile Routes
# =============================================================================


@router.post("/profiles", response_model=dict)
async def create_agent_profile(req: AgentProfileCreateRequest) -> dict[str, Any]:
    """Create a new agent profile."""
    try:
        _check_enabled(req.tenant_id)
        profile_data = AgentProfileCreate(
            name=req.name,
            role=req.role,
            description=req.description,
            profile=req.profile or {},
            model_preferences=req.model_preferences or {},
            runtime_preferences=req.runtime_preferences or {},
            memory_scope=req.memory_scope or {},
            specialization=req.specialization,
            concurrency_policy=req.concurrency_policy or {},
            session_policy=req.session_policy or {},
            lifecycle_policy=req.lifecycle_policy or {},
            permissions=req.permissions or {},
            tenant_id=req.tenant_id,
        )
        profile = _profile_service.create_profile(profile_data, req.tenant_id)
        return profile.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/profiles/{profile_id}", response_model=dict)
async def get_agent_profile(
    profile_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get agent profile by ID."""
    try:
        _check_enabled(tenant_id)
        profile = _profile_service.get_profile(UUID(profile_id), tenant_id)
        return profile.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/profiles", response_model=dict)
async def list_agent_profiles(
    tenant_id: str = "default",
    status: str | None = None,
    role: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List agent profiles."""
    try:
        _check_enabled(tenant_id)
        profiles = _profile_service.list_profiles(
            tenant_id, status, role, limit, offset
        )
        return {"profiles": [p.model_dump(mode="json") for p in profiles]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/profiles/{profile_id}", response_model=dict)
async def update_agent_profile(
    profile_id: str, req: AgentProfileUpdateRequest
) -> dict[str, Any]:
    """Update agent profile."""
    try:
        _check_enabled(req.tenant_id if hasattr(req, "tenant_id") else "default")
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )

        update_data = AgentProfileUpdate(
            name=req.name,
            description=req.description,
            role=req.role,
            profile=req.profile,
            model_preferences=req.model_preferences,
            runtime_preferences=req.runtime_preferences,
            memory_scope=req.memory_scope,
            specialization=req.specialization,
            concurrency_policy=req.concurrency_policy,
            session_policy=req.session_policy,
            lifecycle_policy=req.lifecycle_policy,
            permissions=req.permissions,
            status=req.status,
            metadata=req.metadata,
        )
        profile = _profile_service.update_profile(
            UUID(profile_id), update_data, tenant_id
        )
        return profile.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/profiles/{profile_id}/status", response_model=dict)
async def transition_profile_status(
    profile_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition agent profile status."""
    try:
        _check_enabled(tenant_id)
        profile = _profile_service.transition_profile_status(
            UUID(profile_id), req.new_status, tenant_id
        )
        return profile.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/profiles/{profile_id}/clone", response_model=dict)
async def clone_agent_profile(
    profile_id: str, new_name: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Clone an agent profile."""
    try:
        _check_enabled(tenant_id)
        profile = _profile_service.clone_profile(UUID(profile_id), new_name, tenant_id)
        return profile.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/profiles/{profile_id}", response_model=dict)
async def delete_agent_profile(
    profile_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Delete an agent profile."""
    try:
        _check_enabled(tenant_id)
        result = _profile_service.delete_profile(UUID(profile_id), tenant_id)
        return {"success": result}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# =============================================================================
# Agent Instance Routes
# =============================================================================


@router.post("/instances", response_model=dict)
async def create_agent_instance(req: AgentInstanceCreateRequest) -> dict[str, Any]:
    """Create a new agent instance."""
    try:
        _check_enabled(req.tenant_id)
        instance_data = AgentInstanceCreate(
            profile_id=UUID(req.profile_id),
            runtime_provider=req.runtime_provider,
            runtime_instance_id=req.runtime_instance_id,
            model=req.model,
            execution_environment=req.execution_environment or {},
            configuration_hash=req.configuration_hash,
            tenant_id=req.tenant_id,
        )
        instance = _instance_service.create_instance(instance_data, req.tenant_id)
        return instance.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/instances/{instance_id}", response_model=dict)
async def get_agent_instance(
    instance_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get agent instance by ID."""
    try:
        _check_enabled(tenant_id)
        instance = _instance_service.get_instance(UUID(instance_id), tenant_id)
        return instance.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/instances", response_model=dict)
async def list_agent_instances(
    tenant_id: str = "default",
    profile_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List agent instances."""
    try:
        _check_enabled(tenant_id)
        instances = _instance_service.list_instances(
            tenant_id=tenant_id,
            profile_id=UUID(profile_id) if profile_id else None,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {"instances": [i.model_dump(mode="json") for i in instances]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/instances/{instance_id}", response_model=dict)
async def update_agent_instance(
    instance_id: str, req: AgentInstanceUpdateRequest
) -> dict[str, Any]:
    """Update agent instance."""
    try:
        _check_enabled(req.tenant_id if hasattr(req, "tenant_id") else "default")
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )

        update_data = AgentInstanceUpdate(
            runtime_instance_id=req.runtime_instance_id,
            model=req.model,
            execution_environment=req.execution_environment,
            process_id=req.process_id,
            status=req.status,
            resource_usage=req.resource_usage,
            termination_reason=req.termination_reason,
        )
        instance = _instance_service.update_instance(
            UUID(instance_id), update_data, tenant_id
        )
        return instance.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/instances/{instance_id}/status", response_model=dict)
async def transition_instance_status(
    instance_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition agent instance status."""
    try:
        _check_enabled(tenant_id)
        instance = _instance_service.transition_status(
            UUID(instance_id), req.new_status, tenant_id
        )
        return instance.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/instances/{instance_id}/heartbeat", response_model=dict)
async def heartbeat_instance(
    instance_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Update agent instance heartbeat."""
    try:
        _check_enabled(tenant_id)
        instance = _instance_service.heartbeat(UUID(instance_id), tenant_id)
        return instance.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.delete("/instances/{instance_id}", response_model=dict)
async def delete_agent_instance(
    instance_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Delete an agent instance."""
    try:
        _check_enabled(tenant_id)
        result = _instance_service.delete_instance(UUID(instance_id), tenant_id)
        return {"success": result}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


# =============================================================================
# Agent Session Routes
# =============================================================================


@router.post("/sessions", response_model=dict)
async def create_agent_session(req: AgentSessionCreateRequest) -> dict[str, Any]:
    """Create a new agent session."""
    try:
        _check_enabled(req.tenant_id)
        session_data = AgentSessionCreate(
            agent_id=UUID(req.agent_id),
            runtime_provider=req.runtime_provider,
            runtime_instance_id=req.runtime_instance_id,
            model=req.model,
            execution_environment=req.execution_environment or {},
            process_id=req.process_id,
            configuration_hash=req.configuration_hash,
            tenant_id=req.tenant_id,
        )
        session = _session_service.create_session(session_data, req.tenant_id)
        return session.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/sessions/{session_id}", response_model=dict)
async def get_agent_session(
    session_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get agent session by ID."""
    try:
        _check_enabled(tenant_id)
        session = _session_service.get_session(UUID(session_id), tenant_id)
        return session.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/sessions", response_model=dict)
async def list_agent_sessions(
    tenant_id: str = "default",
    agent_id: str | None = None,
    status: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> dict[str, Any]:
    """List agent sessions."""
    try:
        _check_enabled(tenant_id)
        sessions = _session_service.list_sessions(
            tenant_id=tenant_id,
            agent_id=UUID(agent_id) if agent_id else None,
            status=status,
            limit=limit,
            offset=offset,
        )
        return {"sessions": [s.model_dump(mode="json") for s in sessions]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.patch("/sessions/{session_id}", response_model=dict)
async def update_agent_session(
    session_id: str, req: AgentSessionUpdateRequest
) -> dict[str, Any]:
    """Update agent session."""
    try:
        _check_enabled(req.tenant_id if hasattr(req, "tenant_id") else "default")
        tenant_id = (
            getattr(req, "tenant_id", "default")
            if hasattr(req, "tenant_id")
            else "default"
        )

        update_data = AgentSessionUpdate(
            runtime_instance_id=req.runtime_instance_id,
            model=req.model,
            execution_environment=req.execution_environment,
            process_id=req.process_id,
            status=req.status,
            last_heartbeat=req.last_heartbeat,
            context_reference=req.context_reference,
            checkpoint_reference=req.checkpoint_reference,
            parent_session_id=UUID(req.parent_session_id)
            if req.parent_session_id
            else None,
            predecessor_session_id=UUID(req.predecessor_session_id)
            if req.predecessor_session_id
            else None,
            resource_usage=req.resource_usage,
            termination_reason=req.termination_reason,
        )
        session = _session_service.update_session(
            UUID(session_id), update_data, tenant_id
        )
        return session.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/sessions/{session_id}/status", response_model=dict)
async def transition_session_status(
    session_id: str, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition agent session status."""
    try:
        _check_enabled(tenant_id)
        session = _session_service.transition_status(
            UUID(session_id), req.new_status, tenant_id
        )
        return session.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/sessions/handoff", response_model=dict)
async def create_session_handoff(req: HandoffRequest) -> dict[str, Any]:
    """Create a structured session handoff."""
    try:
        _check_enabled(req.tenant_id)
        handoff = HandoffRecord(
            agent_id=UUID("00000000-0000-0000-0000-000000000000"),  # Placeholder
            previous_session_id=UUID(req.previous_session_id),
            next_session_id=UUID(req.next_session_id),
            work_item_id=UUID(req.work_item_id) if req.work_item_id else None,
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
        session = _session_service.create_handoff(
            UUID(req.previous_session_id),
            UUID(req.next_session_id),
            handoff,
            req.tenant_id,
        )
        return session.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.get("/sessions/{session_id}/ancestry", response_model=dict)
async def get_session_ancestry(
    session_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get session ancestry (predecessor chain)."""
    try:
        _check_enabled(tenant_id)
        ancestry = _session_service.get_ancestry(UUID(session_id), tenant_id)
        return {"ancestry": [s.model_dump(mode="json") for s in ancestry]}
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))


@router.post("/sessions/{session_id}/heartbeat", response_model=dict)
async def heartbeat_session(
    session_id: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Update session heartbeat."""
    try:
        _check_enabled(tenant_id)
        session = _session_service.heartbeat(UUID(session_id), tenant_id)
        return session.model_dump(mode="json")
    except AgentFactoryError as exc:
        raise HTTPException(
            status_code=exc.details.get("http_status", 500), detail=str(exc)
        )
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc))
