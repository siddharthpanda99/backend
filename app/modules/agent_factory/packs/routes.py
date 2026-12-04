"""Packs and Orders routes for Agent Factory."""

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
    AGENT_FACTORY_PACKS_ENABLED,
    AGENT_FACTORY_ORDERS_ENABLED,
)
from common_lib.modules.agent_factory.packs.models import (
    PackManifestCreate,
    PackManifestUpdate,
    OrderCreate,
    OrderUpdate,
    TriggerType,
    OrderStatus,
    DeduplicationStrategy,
)
from common_lib.modules.agent_factory.db import get_agent_factory_engine
from common_lib.modules.agent_factory.packs.service import PackService

router = APIRouter()


# Request/Response models
class PackManifestCreateRequest(BaseModel):
    name: str
    version: str
    description: str | None = None
    pack_type: str = "FACTORY"
    agents: list[dict[str, Any]] | None = None
    formulas: list[dict[str, Any]] | None = None
    orders: list[dict[str, Any]] | None = None
    skills: list[dict[str, Any]] | None = None
    policies: list[dict[str, Any]] | None = None
    templates: list[dict[str, Any]] | None = None
    configuration: dict[str, Any] | None = None
    imports: list[str] | None = None
    dependencies: list[str] | None = None
    status: str = "DRAFT"
    tenant_id: str = "default"


class PackManifestUpdateRequest(BaseModel):
    name: str | None = None
    version: str | None = None
    description: str | None = None
    agents: list[dict[str, Any]] | None = None
    formulas: list[dict[str, Any]] | None = None
    orders: list[dict[str, Any]] | None = None
    skills: list[dict[str, Any]] | None = None
    policies: list[dict[str, Any]] | None = None
    templates: list[dict[str, Any]] | None = None
    configuration: dict[str, Any] | None = None
    imports: list[str] | None = None
    dependencies: list[str] | None = None
    status: str | None = None


class PackImportRequest(BaseModel):
    pack_data: dict[str, Any]
    source_type: str
    source_reference: str
    imported_by: str | None = None
    tenant_id: str = "default"


class PackExportRequest(BaseModel):
    export_format: str = "JSON"
    destination_type: str = "FILE"
    destination_reference: str = ""
    exported_by: str | None = None
    tenant_id: str = "default"


class OrderCreateRequest(BaseModel):
    name: str
    description: str | None = None
    trigger_type: str
    formula_id: str | None = None
    pack_id: str | None = None
    trigger_config: dict[str, Any] | None = None
    cron_expression: str | None = None
    timezone: str = "UTC"
    event_filter: dict[str, Any] | None = None
    deduplication_key: str | None = None
    deduplication_strategy: str = "NONE"
    priority: int = 5
    max_retries: int = 3
    retry_delay_seconds: int = 60
    timeout_seconds: int | None = None
    depends_on: list[str] | None = None
    metadata: dict[str, Any] | None = None
    created_by: str | None = None
    tenant_id: str = "default"


class OrderUpdateRequest(BaseModel):
    name: str | None = None
    description: str | None = None
    formula_id: str | None = None
    pack_id: str | None = None
    trigger_config: dict[str, Any] | None = None
    cron_expression: str | None = None
    timezone: str | None = None
    event_filter: dict[str, Any] | None = None
    deduplication_key: str | None = None
    deduplication_strategy: str | None = None
    priority: int | None = None
    max_retries: int | None = None
    retry_delay_seconds: int | None = None
    timeout_seconds: int | None = None
    depends_on: list[str] | None = None
    metadata: dict[str, Any] | None = None
    status: str | None = None


class ScheduledTriggerCreateRequest(BaseModel):
    order_id: str
    cron_expression: str
    timezone: str = "UTC"
    tenant_id: str = "default"


class EventTriggerCreateRequest(BaseModel):
    order_id: str
    event_type: str
    event_filter: dict[str, Any] | None = None
    is_webhook: bool = False
    webhook_secret: str | None = None
    tenant_id: str = "default"


class TriggerEventRequest(BaseModel):
    event_type: str
    event_data: dict[str, Any]
    tenant_id: str = "default"


class TransitionRequest(BaseModel):
    new_status: str


# Service instance (shared nexus_db engine via the Agent Factory engine (psycopg2-pinned))
_service = PackService(engine=get_agent_factory_engine())


def _check_packs_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_PACKS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Packs are disabled")


def _check_orders_enabled(tenant_id: str = "default") -> None:
    if not AGENT_FACTORY_ORDERS_ENABLED.is_enabled(tenant_id):
        raise HTTPException(status_code=403, detail="Orders are disabled")


def _safe_uuid(value: str | None) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(value)
    except ValueError:
        return None


# Pack Manifest routes
@router.post("", response_model=dict)
async def create_pack(req: PackManifestCreateRequest) -> dict[str, Any]:
    """Create a pack manifest."""
    try:
        _check_packs_enabled(req.tenant_id)
        pack = PackManifestCreate(
            name=req.name,
            version=req.version,
            description=req.description,
            pack_type=req.pack_type,
            agents=req.agents or [],
            formulas=req.formulas or [],
            orders=req.orders or [],
            skills=req.skills or [],
            policies=req.policies or [],
            templates=req.templates or [],
            configuration=req.configuration or {},
            imports=req.imports or [],
            dependencies=req.dependencies or [],
            status=req.status,
        )
        result = _service.create_pack(pack, req.tenant_id)
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/{pack_id}", response_model=dict)
async def get_pack(pack_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get a pack manifest."""
    try:
        _check_packs_enabled(tenant_id)
        result = _service.get_pack(pack_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("", response_model=dict)
async def list_packs(
    status: str | None = None,
    pack_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List pack manifests."""
    try:
        _check_packs_enabled(tenant_id)
        packs = _service.list_packs(tenant_id, status, pack_type, limit, offset)
        return {
            "packs": [p.model_dump(mode="json") for p in packs],
            "count": len(packs),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/packs/{pack_id}", response_model=dict)
async def update_pack(
    pack_id: UUID, req: PackManifestUpdateRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Update a pack manifest."""
    try:
        _check_packs_enabled(tenant_id)
        update = PackManifestUpdate(
            name=req.name,
            version=req.version,
            description=req.description,
            agents=req.agents,
            formulas=req.formulas,
            orders=req.orders,
            skills=req.skills,
            policies=req.policies,
            templates=req.templates,
            configuration=req.configuration,
            imports=req.imports,
            dependencies=req.dependencies,
            status=req.status,
        )
        result = _service.update_pack(pack_id, update, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/packs/{pack_id}/status", response_model=dict)
async def transition_pack_status(
    pack_id: UUID, req: TransitionRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Transition pack status."""
    try:
        _check_packs_enabled(tenant_id)
        result = _service.transition_pack_status(pack_id, req.new_status, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/packs/{pack_id}/versions", response_model=dict)
async def list_pack_versions(
    pack_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """List pack versions."""
    try:
        _check_packs_enabled(tenant_id)
        versions = _service.list_pack_versions(pack_id, tenant_id)
        return {
            "versions": [v.model_dump(mode="json") for v in versions],
            "count": len(versions),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/packs/import", response_model=dict)
async def import_pack(req: PackImportRequest) -> dict[str, Any]:
    """Import a pack from serialized data."""
    try:
        _check_packs_enabled(req.tenant_id)
        result = _service.import_pack(
            req.pack_data,
            req.source_type,
            req.source_reference,
            req.tenant_id,
            _safe_uuid(req.imported_by),
        )
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/packs/{pack_id}/export", response_model=dict)
async def export_pack(
    pack_id: UUID, req: PackExportRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Export a pack to serialized data."""
    try:
        _check_packs_enabled(req.tenant_id)
        result = _service.export_pack(
            pack_id,
            req.export_format,
            req.destination_type,
            req.destination_reference,
            req.tenant_id,
            _safe_uuid(req.exported_by),
        )
        return result
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Order routes
@router.post("/orders", response_model=dict)
async def create_order(req: OrderCreateRequest) -> dict[str, Any]:
    """Create an order."""
    try:
        _check_orders_enabled(req.tenant_id)
        _check_packs_enabled(req.tenant_id)
        order = OrderCreate(
            name=req.name,
            description=req.description,
            trigger_type=TriggerType(req.trigger_type),
            formula_id=_safe_uuid(req.formula_id),
            pack_id=_safe_uuid(req.pack_id),
            trigger_config=req.trigger_config or {},
            cron_expression=req.cron_expression,
            timezone=req.timezone,
            event_filter=req.event_filter or {},
            deduplication_key=req.deduplication_key,
            deduplication_strategy=DeduplicationStrategy(req.deduplication_strategy),
            priority=req.priority,
            max_retries=req.max_retries,
            retry_delay_seconds=req.retry_delay_seconds,
            timeout_seconds=req.timeout_seconds,
            depends_on=req.depends_on or [],
            pack_pack_metadata=req.metadata or {},
            created_by=_safe_uuid(req.created_by),
        )
        result = _service.create_order(order, req.tenant_id)
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/orders/{order_id}", response_model=dict)
async def get_order(order_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Get an order."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.get_order(order_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/orders", response_model=dict)
async def list_orders(
    status: str | None = None,
    trigger_type: str | None = None,
    formula_id: str | None = None,
    pack_id: str | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List orders."""
    try:
        _check_orders_enabled(tenant_id)
        orders = _service.list_orders(
            tenant_id,
            status,
            trigger_type,
            _safe_uuid(formula_id),
            _safe_uuid(pack_id),
            limit,
            offset,
        )
        return {
            "orders": [o.model_dump(mode="json") for o in orders],
            "count": len(orders),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/orders/{order_id}", response_model=dict)
async def update_order(
    order_id: UUID, req: OrderUpdateRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Update an order."""
    try:
        _check_orders_enabled(tenant_id)
        update = OrderUpdate(
            name=req.name,
            description=req.description,
            formula_id=_safe_uuid(req.formula_id),
            pack_id=_safe_uuid(req.pack_id),
            trigger_config=req.trigger_config,
            cron_expression=req.cron_expression,
            timezone=req.timezone,
            event_filter=req.event_filter,
            deduplication_key=req.deduplication_key,
            deduplication_strategy=DeduplicationStrategy(req.deduplication_strategy)
            if req.deduplication_strategy
            else None,
            priority=req.priority,
            max_retries=req.max_retries,
            retry_delay_seconds=req.retry_delay_seconds,
            timeout_seconds=req.timeout_seconds,
            depends_on=req.depends_on,
            pack_pack_metadata=req.metadata,
            status=OrderStatus(req.status) if req.status else None,
        )
        result = _service.update_order(order_id, update, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/orders/{order_id}/status", response_model=dict)
async def transition_order_status(
    order_id: UUID,
    req: TransitionRequest,
    error: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Transition order status."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.transition_order_status(
            order_id, req.new_status, tenant_id, error
        )
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/orders/{order_id}/execute", response_model=dict)
async def execute_order(order_id: UUID, tenant_id: str = "default") -> dict[str, Any]:
    """Manually execute an order."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.execute_order(order_id, tenant_id)
        return result
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Scheduled Trigger routes
@router.post("/orders/{order_id}/scheduled-triggers", response_model=dict)
async def create_scheduled_trigger(
    order_id: UUID, req: ScheduledTriggerCreateRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Create a scheduled trigger for an order."""
    try:
        _check_orders_enabled(req.tenant_id)
        result = _service.create_scheduled_trigger(
            order_id, req.cron_expression, req.timezone, req.tenant_id
        )
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/orders/{order_id}/scheduled-triggers", response_model=dict)
async def list_scheduled_triggers(
    order_id: UUID | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List scheduled triggers."""
    try:
        _check_orders_enabled(tenant_id)
        triggers = _service.list_scheduled_triggers(tenant_id, is_active, limit, offset)
        items = [t.model_dump(mode="json") for t in triggers]
        if order_id:
            items = [t for t in items if t.get("order_id") == str(order_id)]
        return {"triggers": items, "count": len(items)}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/scheduled-triggers/{trigger_id}", response_model=dict)
async def get_scheduled_trigger(
    trigger_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get a scheduled trigger."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.get_scheduled_trigger(trigger_id, tenant_id)
        return result
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/scheduled-triggers/{trigger_id}", response_model=dict)
async def update_scheduled_trigger(
    trigger_id: UUID,
    cron_expression: str | None = None,
    timezone: str | None = None,
    is_active: bool | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Update a scheduled trigger."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.update_scheduled_trigger(
            trigger_id, cron_expression, timezone, is_active, tenant_id
        )
        return result
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/scheduled-triggers/{trigger_id}", response_model=dict)
async def delete_scheduled_trigger(
    trigger_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Delete a scheduled trigger."""
    try:
        _check_orders_enabled(tenant_id)
        _service.delete_scheduled_trigger(trigger_id, tenant_id)
        return {"success": True}
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Event Trigger routes
@router.post("/orders/{order_id}/event-triggers", response_model=dict)
async def create_event_trigger(
    order_id: UUID, req: EventTriggerCreateRequest, tenant_id: str = "default"
) -> dict[str, Any]:
    """Create an event trigger for an order."""
    try:
        _check_orders_enabled(req.tenant_id)
        result = _service.create_event_trigger(
            order_id,
            req.event_type,
            req.event_filter,
            req.is_webhook,
            req.webhook_secret,
            req.tenant_id,
        )
        return result.model_dump(mode="json")
    except InvalidArgumentError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/orders/{order_id}/event-triggers", response_model=dict)
async def list_event_triggers(
    order_id: UUID | None = None,
    is_active: bool | None = None,
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List event triggers."""
    try:
        _check_orders_enabled(tenant_id)
        triggers = _service.list_event_triggers(tenant_id, is_active, limit, offset)
        items = [t.model_dump(mode="json") for t in triggers]
        if order_id:
            items = [t for t in items if t.get("order_id") == str(order_id)]
        return {"triggers": items, "count": len(items)}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/event-triggers/{trigger_id}", response_model=dict)
async def get_event_trigger(
    trigger_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Get an event trigger."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.get_event_trigger(trigger_id, tenant_id)
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.patch("/event-triggers/{trigger_id}", response_model=dict)
async def update_event_trigger(
    trigger_id: UUID,
    event_filter: dict[str, Any] | None = None,
    is_active: bool | None = None,
    webhook_secret: str | None = None,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """Update an event trigger."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.update_event_trigger(
            trigger_id, event_filter, is_active, webhook_secret, tenant_id
        )
        return result.model_dump(mode="json")
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.delete("/event-triggers/{trigger_id}", response_model=dict)
async def delete_event_trigger(
    trigger_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Delete an event trigger."""
    try:
        _check_orders_enabled(tenant_id)
        _service.delete_event_trigger(trigger_id, tenant_id)
        return {"success": True}
    except ResourceNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e))
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Event Trigger execution
@router.post("/events/trigger", response_model=dict)
async def trigger_event(req: TriggerEventRequest) -> dict[str, Any]:
    """Trigger an event to execute matching orders."""
    try:
        _check_orders_enabled(req.tenant_id)
        result = _service.trigger_event(req.event_type, req.event_data, req.tenant_id)
        return {"triggered_orders": result, "count": len(result)}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


# Deduplication routes
@router.get("/deduplication/check/{deduplication_key}", response_model=dict)
async def check_deduplication(
    deduplication_key: str, tenant_id: str = "default"
) -> dict[str, Any]:
    """Check if a deduplication key exists."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.check_deduplication(deduplication_key, tenant_id)
        return result.model_dump(mode="json") if result else {"exists": False}
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/deduplication/update", response_model=dict)
async def update_deduplication(
    deduplication_key: str, order_id: UUID, tenant_id: str = "default"
) -> dict[str, Any]:
    """Update or create a deduplication record."""
    try:
        _check_orders_enabled(tenant_id)
        result = _service.update_deduplication(deduplication_key, order_id, tenant_id)
        return result.model_dump(mode="json")
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/deduplication", response_model=dict)
async def list_deduplication_records(
    limit: int = 50,
    offset: int = 0,
    tenant_id: str = "default",
) -> dict[str, Any]:
    """List deduplication records."""
    try:
        _check_orders_enabled(tenant_id)
        records = _service.list_deduplication_records(tenant_id, limit, offset)
        return {
            "records": [r.model_dump(mode="json") for r in records],
            "count": len(records),
        }
    except AgentFactoryError as e:
        raise HTTPException(status_code=500, detail=str(e))
