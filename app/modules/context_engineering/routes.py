"""Context Engineering routes — thin transport layer (rule 07).

All business logic lives in ``common_lib.modules.context_engineering``.
This module is purely additive — no existing code is modified.

Endpoints (mounted at ``/api/v1/context-engineering``):

Layers
    POST /layer/create         — create a context layer
    GET  /layer/{layer_id}     — get a context layer by id
    GET  /layers               — list context layers (filters: tenant_id, kind, active_only, limit)
    POST /layer/update         — update a context layer (additive: only supplied fields)
    DELETE /layer/{layer_id}   — soft-delete a context layer (is_active=False)

Entries
    POST /entry/create         — create a context entry inside a layer
    GET  /entry/{entry_id}     — get a context entry by id
    GET  /entries              — list context entries (scoped to layer_id)
    POST /entry/update         — update a context entry (additive)
    DELETE /entry/{entry_id}   — soft-delete a context entry

Context
    POST /context/assemble     — assemble a context bundle for a task
    POST /context/compress     — compress context entries into a record
    POST /context/offload      — offload a context entry value to an artifact store
    POST /context/reconstruct  — reconstruct a task's context from stored artifacts

Quality
    POST /quality/record       — record a context quality-metric sample
    GET  /quality/metrics      — list context quality metrics

Feature flag: ``context_engineering.enabled`` (master switch, OFF by default).
Every handler is fail-closed — if the master flag is off the handler returns
403 before calling the service. Sub-capability flags (layered_context,
selection_assembly, compression_offloading, reconstruction, quality_metrics)
are enforced inside the service layer (raises typed Context*Error → translated
at this boundary).
"""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from common_lib.modules.context_engineering.exceptions import (
    ContextAssemblyError,
    ContextCompressionError,
    ContextError,
    ContextQualityError,
    ContextReconstructionError,
)
from common_lib.modules.context_engineering.feature_flags import (
    is_context_engineering_enabled,
)
from common_lib.modules.context_engineering.schemas import (
    ContextCompressionRecordCreate,
    ContextCompressionRecordList,
    ContextCompressionRecordRead,
    ContextEntryCreate,
    ContextEntryList,
    ContextEntryRead,
    ContextEntryUpdate,
    ContextLayerCreate,
    ContextLayerList,
    ContextLayerRead,
    ContextLayerUpdate,
    ContextQualityMetricCreate,
    ContextQualityMetricList,
    ContextQualityMetricRead,
)
from common_lib.modules.context_engineering.service import ContextEngineeringService

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/context-engineering", tags=["context_engineering"])

# ---------------------------------------------------------------------------
# Feature flag guard — fail-closed, OFF by default (rule 13 / G9)
# ---------------------------------------------------------------------------

_FLAG_DETAIL = (
    "context_engineering is disabled (context_engineering.enabled flag is OFF)"
)


def _require_enabled() -> None:
    if not is_context_engineering_enabled():
        raise HTTPException(status_code=403, detail=_FLAG_DETAIL)


# ---------------------------------------------------------------------------
# Service instance
# ---------------------------------------------------------------------------

_service = ContextEngineeringService()


# ---------------------------------------------------------------------------
# Request models (combined bodies where the service takes scalar args)
# ---------------------------------------------------------------------------


class LayerUpdateRequest(BaseModel):
    layer_id: str = Field(..., min_length=1)
    name: str | None = Field(default=None, min_length=1, max_length=128)
    kind: str | None = Field(default=None, max_length=32)
    tenant_id: str | None = Field(default=None, max_length=128)
    description: str | None = Field(default=None, max_length=1024)
    version: int | None = Field(default=None, ge=1)
    is_active: bool | None = None


class EntryUpdateRequest(BaseModel):
    entry_id: str = Field(..., min_length=1)
    key: str | None = Field(default=None, min_length=1, max_length=256)
    value: dict[str, Any] | None = None
    relevance_score: float | None = None
    importance_rank: int | None = None
    recency_score: float | None = None
    token_count: int | None = Field(default=None, ge=0)
    provenance: str | None = Field(default=None, max_length=256)
    version: int | None = Field(default=None, ge=1)
    parent_entry_id: str | None = None
    dependencies: list[str] | None = None
    permissions: list[str] | None = None
    is_active: bool | None = None


class AssembleRequest(BaseModel):
    task_id: str = Field(..., min_length=1)
    layer_ids: list[str] | None = None
    token_budget: int = Field(default=4096, ge=1)
    include_inherited: bool = True
    user_permissions: list[str] | None = None
    version_pin: int | None = Field(default=None, ge=1)


class CompressRequest(BaseModel):
    trace_id: str = Field(..., min_length=1)
    layer_id: str | None = None
    method: str = Field(default="summarization", max_length=64)
    target_token_count: int = Field(default=1024, ge=1)
    source_preserved: bool = True


class OffloadRequest(BaseModel):
    entry_id: str = Field(..., min_length=1)
    artifact_uri: str = Field(..., min_length=1)


class ReconstructRequest(BaseModel):
    trace_id: str = Field(..., min_length=1)
    from_checkpoint: str | None = None
    include_recent_events: bool = True


class QualityRecordRequest(BaseModel):
    trace_id: str = Field(..., min_length=1)
    metric_name: str = Field(..., min_length=1, max_length=64)
    metric_value: float = Field(default=0.0)
    layer_id: str | None = None
    details: dict[str, Any] | None = None


# ---------------------------------------------------------------------------
# Exception translation — ContextError hierarchy → HTTP status codes (rule 10)
# ---------------------------------------------------------------------------


def _translate_error(exc: Exception) -> HTTPException:
    if isinstance(exc, ContextAssemblyError):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, ContextCompressionError):
        return HTTPException(status_code=422, detail=exc.message)
    if isinstance(exc, ContextReconstructionError):
        return HTTPException(status_code=404, detail=exc.message)
    if isinstance(exc, ContextQualityError):
        return HTTPException(status_code=400, detail=exc.message)
    if isinstance(exc, ContextError):
        return HTTPException(status_code=500, detail=exc.message)
    return HTTPException(status_code=500, detail=str(exc))


# ---------------------------------------------------------------------------
# Layers
# ---------------------------------------------------------------------------


@router.post("/layer/create", response_model=ContextLayerRead)
def create_layer(body: ContextLayerCreate) -> ContextLayerRead:
    _require_enabled()
    try:
        return _service.create_context_layer(body)
    except Exception as exc:  # translate typed errors at the boundary
        raise _translate_error(exc) from exc


@router.get("/layer/{layer_id}", response_model=ContextLayerRead | None)
def get_layer(layer_id: str) -> ContextLayerRead | None:
    _require_enabled()
    try:
        return _service.get_context_layer(layer_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/layers", response_model=ContextLayerList)
def list_layers(
    tenant_id: str | None = None,
    kind: str | None = None,
    active_only: bool = True,
    limit: int = 100,
) -> ContextLayerList:
    _require_enabled()
    try:
        return _service.list_context_layers(
            tenant_id=tenant_id, kind=kind, active_only=active_only, limit=limit
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/layer/update", response_model=ContextLayerRead | None)
def update_layer(body: LayerUpdateRequest) -> ContextLayerRead | None:
    _require_enabled()
    try:
        update = ContextLayerUpdate(
            name=body.name,
            kind=body.kind,
            tenant_id=body.tenant_id,
            description=body.description,
            version=body.version,
            is_active=body.is_active,
        )
        return _service.update_context_layer(body.layer_id, update)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.delete("/layer/{layer_id}", response_model=dict[str, Any])
def delete_layer(layer_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        ok = _service.delete_context_layer(layer_id)
        return {"ok": ok, "layer_id": layer_id}
    except Exception as exc:
        raise _translate_error(exc) from exc


# ---------------------------------------------------------------------------
# Entries
# ---------------------------------------------------------------------------


@router.post("/entry/create", response_model=ContextEntryRead)
def create_entry(body: ContextEntryCreate) -> ContextEntryRead:
    _require_enabled()
    try:
        return _service.create_context_entry(body)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/entry/{entry_id}", response_model=ContextEntryRead | None)
def get_entry(entry_id: str) -> ContextEntryRead | None:
    _require_enabled()
    try:
        return _service.get_context_entry(entry_id)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/entries", response_model=ContextEntryList)
def list_entries(
    layer_id: str | None = None,
    active_only: bool = True,
    limit: int = 200,
) -> ContextEntryList:
    _require_enabled()
    try:
        return _service.list_context_entries(
            layer_id=layer_id, active_only=active_only, limit=limit
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/entry/update", response_model=ContextEntryRead | None)
def update_entry(body: EntryUpdateRequest) -> ContextEntryRead | None:
    _require_enabled()
    try:
        update = ContextEntryUpdate(
            key=body.key,
            value=body.value,
            relevance_score=body.relevance_score,
            importance_rank=body.importance_rank,
            recency_score=body.recency_score,
            token_count=body.token_count,
            provenance=body.provenance,
            version=body.version,
            parent_entry_id=body.parent_entry_id,
            dependencies=body.dependencies,
            permissions=body.permissions,
            is_active=body.is_active,
        )
        return _service.update_context_entry(body.entry_id, update)
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.delete("/entry/{entry_id}", response_model=dict[str, Any])
def delete_entry(entry_id: str) -> dict[str, Any]:
    _require_enabled()
    try:
        ok = _service.delete_context_entry(entry_id)
        return {"ok": ok, "entry_id": entry_id}
    except Exception as exc:
        raise _translate_error(exc) from exc


# ---------------------------------------------------------------------------
# Context
# ---------------------------------------------------------------------------


@router.post("/context/assemble", response_model=dict[str, Any])
def assemble_context(body: AssembleRequest) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.assemble_context(
            task_id=body.task_id,
            layer_ids=body.layer_ids,
            token_budget=body.token_budget,
            include_inherited=body.include_inherited,
            user_permissions=body.user_permissions,
            version_pin=body.version_pin,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/context/compress", response_model=ContextCompressionRecordRead)
def compress_context(body: CompressRequest) -> ContextCompressionRecordRead:
    _require_enabled()
    try:
        return _service.compress_context(
            trace_id=body.trace_id,
            layer_id=body.layer_id,
            method=body.method,
            target_token_count=body.target_token_count,
            source_preserved=body.source_preserved,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/context/offload", response_model=dict[str, Any])
def offload_context(body: OffloadRequest) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.offload_context_artifact(
            entry_id=body.entry_id,
            artifact_uri=body.artifact_uri,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.post("/context/reconstruct", response_model=dict[str, Any])
def reconstruct_context(body: ReconstructRequest) -> dict[str, Any]:
    _require_enabled()
    try:
        return _service.reconstruct_context(
            trace_id=body.trace_id,
            from_checkpoint=body.from_checkpoint,
            include_recent_events=body.include_recent_events,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


# ---------------------------------------------------------------------------
# Quality
# ---------------------------------------------------------------------------


@router.post("/quality/record", response_model=ContextQualityMetricRead)
def record_quality(body: QualityRecordRequest) -> ContextQualityMetricRead:
    _require_enabled()
    try:
        return _service.record_context_quality_metric(
            trace_id=body.trace_id,
            metric_name=body.metric_name,
            metric_value=body.metric_value,
            layer_id=body.layer_id,
            details=body.details,
        )
    except Exception as exc:
        raise _translate_error(exc) from exc


@router.get("/quality/metrics", response_model=ContextQualityMetricList)
def list_quality_metrics(
    trace_id: str | None = None,
    layer_id: str | None = None,
    metric_name: str | None = None,
    limit: int = 100,
) -> ContextQualityMetricList:
    _require_enabled()
    try:
        return _service.get_context_quality_metrics(
            trace_id=trace_id, layer_id=layer_id, metric_name=metric_name, limit=limit
        )
    except Exception as exc:
        raise _translate_error(exc) from exc
