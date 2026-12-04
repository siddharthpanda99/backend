"""Refinery routes for Agent Factory."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.exceptions import (
    AgentFactoryError,
    InvalidArgumentError,
    ResourceNotFoundError,
)
from common_lib.modules.agent_factory.feature_flags import (
    AGENT_FACTORY_ENABLED,
    AGENT_FACTORY_REFINERY_ENABLED,
)
from common_lib.modules.agent_factory.refinery.models import (
    ArtifactAdapter,
    ArtifactAdapterCreate,
    IntegrationSubmissionCreate,
)
from common_lib.modules.agent_factory.refinery.service import RefineryService

router = APIRouter()
_service = RefineryService(engine=get_agent_factory_engine())


def _check_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Agent Factory is disabled")
    if not AGENT_FACTORY_REFINERY_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Refinery is disabled")


def _safe_uuid(value: str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


class IntegrationSubmissionCreateRequest(BaseModel):
    source_type: str
    source_reference: str
    artifact_type: str
    artifact_name: str
    artifact_content: dict[str, Any] = {}
    provenance: dict[str, Any] = {}
    dependencies: list[dict[str, Any]] = []
    submission_metadata: dict[str, Any] = {}
    submitted_by: str | None = None
    mission_id: str | None = None
    convoy_id: str | None = None
    work_item_id: str | None = None
    tenant_id: str = "default"


class ProvenanceRequest(BaseModel):
    validator: str
    result: str
    details: dict[str, Any] | None = None
    tenant_id: str = "default"


class DependencyValidationRequest(BaseModel):
    validations: list[dict[str, Any]]
    tenant_id: str = "default"


class RecordBuildRequest(BaseModel):
    stage: str
    status: str
    builder: str
    logs: str | None = None
    artifacts: list[dict[str, Any]] | None = None
    metrics: dict[str, Any] | None = None
    tenant_id: str = "default"


class ResolveConflictRequest(BaseModel):
    action: str
    details: dict[str, Any] | None = None
    tenant_id: str = "default"


class EnqueueRequest(BaseModel):
    priority: int = 5
    tenant_id: str = "default"


class ArtifactAdapterCreateRequest(BaseModel):
    artifact_type: str
    adapter_name: str
    adapter_config: dict[str, Any] = {}
    validation_rules: list[dict[str, Any]] = []
    merge_strategy: str = "THREE_WAY"
    tenant_id: str = "default"


class RemediationRequest(BaseModel):
    action: str
    details: dict[str, Any] | None = None
    performed_by: str | None = None
    tenant_id: str = "default"


@router.post("/submissions", response_model=dict)
async def submit_artifact(req: IntegrationSubmissionCreateRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        submission = IntegrationSubmissionCreate(
            source_type=req.source_type,
            source_reference=req.source_reference,
            artifact_type=req.artifact_type,
            artifact_name=req.artifact_name,
            artifact_content=req.artifact_content,
            provenance=req.provenance,
            dependencies=req.dependencies,
            submission_metadata=req.submission_metadata,
            submitted_by=_safe_uuid(req.submitted_by),
            mission_id=_safe_uuid(req.mission_id),
            convoy_id=_safe_uuid(req.convoy_id),
            work_item_id=_safe_uuid(req.work_item_id),
            tenant_id=req.tenant_id,
        )
        return _service.submit_artifact(submission, req.tenant_id).model_dump(
            mode="json"
        )
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/submissions/{submission_id}", response_model=dict)
async def get_submission(
    submission_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.get_submission(submission_id, tenant_id).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/submissions", response_model=dict)
async def list_submissions(
    status: str | None = None,
    artifact_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        subs = _service.list_submissions(
            tenant_id=tenant_id,
            status=status,
            artifact_type=artifact_type,
            limit=limit,
            offset=offset,
        )
        return {
            "submissions": [s.model_dump(mode="json") for s in subs],
            "count": len(subs),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/submissions/{submission_id}/status", response_model=dict)
async def update_submission_status(
    submission_id: UUID,
    new_status: str,
    stage: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.update_submission_status(
            submission_id=submission_id,
            status=new_status,
            stage=stage,
            tenant_id=tenant_id,
        ).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/submissions/{submission_id}/provenance", response_model=dict)
async def validate_provenance(
    submission_id: UUID, req: ProvenanceRequest
) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        return _service.validate_provenance(
            submission_id=submission_id,
            validator=req.validator,
            result=req.result,
            details=req.details,
            tenant_id=req.tenant_id,
        )
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/submissions/{submission_id}/dependencies", response_model=dict)
async def validate_dependencies(
    submission_id: UUID, req: DependencyValidationRequest
) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        results = _service.validate_dependencies(
            submission_id=submission_id,
            validations=req.validations,
            tenant_id=req.tenant_id,
        )
        return {
            "validations": [v.model_dump(mode="json") for v in results],
            "count": len(results),
        }
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/submissions/{submission_id}/builds", response_model=dict)
async def record_build(submission_id: UUID, req: RecordBuildRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        return _service.record_build(
            submission_id=submission_id,
            stage=req.stage,
            status=req.status,
            builder=req.builder,
            logs=req.logs,
            artifacts=req.artifacts,
            metrics=req.metrics,
            tenant_id=req.tenant_id,
        ).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/submissions/{submission_id}/enqueue", response_model=dict)
async def enqueue_submission(
    submission_id: UUID, req: EnqueueRequest
) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        return _service.enqueue_submission(
            submission_id=submission_id,
            priority=req.priority,
            tenant_id=req.tenant_id,
        ).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/queue/process", response_model=dict)
async def process_queue(limit: int = 10, tenant_id: str = "default") -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        entries = _service.process_queue(tenant_id=tenant_id, limit=limit)
        return {"entries": entries, "count": len(entries)}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/conflicts/{submission_id}", response_model=dict)
async def get_conflicts(
    submission_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        conflicts = _service.get_conflicts(tenant_id=tenant_id)
        conflicts = [c for c in conflicts if c.submission_id == submission_id]
        return {
            "conflicts": [c.model_dump(mode="json") for c in conflicts],
            "count": len(conflicts),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/conflicts/{conflict_id}/resolve", response_model=dict)
async def resolve_conflict(
    conflict_id: UUID, req: ResolveConflictRequest
) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        return _service.resolve_conflict(
            conflict_id=conflict_id,
            action=req.action,
            details=req.details,
            tenant_id=req.tenant_id,
        )
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/adapters", response_model=dict)
async def register_adapter(req: ArtifactAdapterCreateRequest) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        adapter = ArtifactAdapterCreate(
            artifact_type=req.artifact_type,
            adapter_name=req.adapter_name,
            adapter_config=req.adapter_config,
            validation_rules=req.validation_rules,
            merge_strategy=req.merge_strategy,
            tenant_id=req.tenant_id,
        )
        return _service.register_adapter(adapter, req.tenant_id).model_dump(mode="json")
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/adapters/{artifact_type}", response_model=dict)
async def get_adapter(
    artifact_type: str,
    adapter_name: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        result = _service.get_adapter(
            artifact_type=artifact_type,
            adapter_name=adapter_name,
            tenant_id=tenant_id,
        )
        if isinstance(result, ArtifactAdapter):
            return result.model_dump(mode="json")
        if isinstance(result, list):
            return {
                "adapters": [a.model_dump(mode="json") for a in result],
                "count": len(result),
            }
        return (
            result.model_dump(mode="json") if hasattr(result, "model_dump") else result
        )
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/conflicts/{conflict_id}/remediation", response_model=dict)
async def create_remediation(
    conflict_id: UUID, req: RemediationRequest
) -> dict[str, Any]:
    try:
        _check_enabled(req.tenant_id)
        return _service.create_remediation(
            conflict_id=conflict_id,
            action=req.action,
            details=req.details,
            performed_by=_safe_uuid(req.performed_by),
            tenant_id=req.tenant_id,
        ).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/remediation/{remediation_id}/execute", response_model=dict)
async def execute_remediation(
    remediation_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.execute_remediation(
            remediation_id=remediation_id, tenant_id=tenant_id
        ).model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/submissions/{submission_id}/pipeline", response_model=dict)
async def get_submission_pipeline(
    submission_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    try:
        _check_enabled(tenant_id)
        return _service.get_submission_pipeline(
            submission_id=submission_id, tenant_id=tenant_id
        )
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))
