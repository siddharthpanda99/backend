"""Hospital management API routes — a thin transport layer.

Each handler takes a schema from ``common_lib``, calls ONE service method, and
returns the shaped result. No business logic, no direct database queries
(rule 16).
"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.modules.hospital_management.routes import graph, workflows
from app.modules.hospital_management.routes._errors import error_response
from app.modules.hospital_management.routes._flags import (
    flag_state,
    require_intake,
    require_orders,
    require_persistence,
    require_schema,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.intake.service import (
    IntakeService,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering.service import (
    OrderingService,
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.schemas import (
    IntakeIn,
    IntakeOut,
    OrderIn,
    OrderOut,
    PatientIn,
    RecordOut,
)

# NO own prefix: ROUTER_DEFINITIONS adds /hospital (single layer), like ETRM.
router = APIRouter(tags=["Hospital Management"])

# The services are stateless; each opens one session per call.
_intake_service = IntakeService()
_ordering_service = OrderingService()


# ── meta ─────────────────────────────────────────────────────────────


@router.get("/health", summary="Module health and flag state")
def health() -> dict[str, Any]:
    """Ungated: an operator must be able to ask 'is it on?' while it is off."""
    return {
        "module": "hospital_management",
        "enabled": flag_state().get("hospital_management.enabled", False),
        "flags": flag_state(),
        "tables": [],
        "schema": "hospital",
    }


@router.get("/flags", summary="All hospital management feature flags")
def flags() -> dict[str, bool]:
    """Ungated flag introspection."""
    return flag_state()


# ── patients ─────────────────────────────────────────────────────────


@router.post("/patients", response_model=RecordOut, summary="Create a patient")
def create_patient(payload: PatientIn) -> dict[str, Any]:
    try:
        require_persistence()
        return _intake_service.create_patient(payload.model_dump(exclude_none=True))
    except Exception as exc:
        return error_response(exc)


@router.get(
    "/patients/{patient_id}", response_model=RecordOut, summary="Read a patient"
)
def get_patient(patient_id: str) -> dict[str, Any]:
    try:
        require_persistence()
        return _intake_service.get_patient(patient_id)
    except Exception as exc:
        return error_response(exc)


# ── intake ───────────────────────────────────────────────────────────


@router.post("/intake", response_model=IntakeOut, summary="Run one patient intake")
def intake(payload: IntakeIn) -> dict[str, Any]:
    try:
        require_intake()
        return _intake_service.intake(payload.model_dump(exclude_none=True))
    except Exception as exc:
        return error_response(exc)


# ── orders ───────────────────────────────────────────────────────────


@router.post("/orders", response_model=OrderOut, summary="Create a medication order")
def create_order(payload: OrderIn) -> dict[str, Any]:
    """A blocked order is 200, not an error: it was stored, as blocked."""
    try:
        require_orders()
        return _ordering_service.create_order(payload.model_dump(exclude_none=True))
    except Exception as exc:
        return error_response(exc)


@router.get("/orders", summary="List orders, optionally for one patient")
def list_orders(patient_id: str | None = None, limit: int = 200) -> dict[str, Any]:
    """Newest first. ``count`` always matches the returned ``orders`` length."""
    try:
        require_orders()
        orders = _ordering_service.list_orders(patient_id=patient_id, limit=limit)
        return {"orders": orders, "count": len(orders)}
    except Exception as exc:
        return error_response(exc)


@router.get("/orders/{order_id}", response_model=RecordOut, summary="Read an order")
def get_order(order_id: str) -> dict[str, Any]:
    try:
        require_orders()
        return _ordering_service.get_order(order_id)
    except Exception as exc:
        return error_response(exc)


# ── schema / data sources / endpoints (App Builder DATA tab) ─────────


def _engine():
    from common_lib.modules.integration.adapters.database_adapter import get_db_port

    return get_db_port().get_engine()


@router.get(
    "/schema-definition",
    summary="Editable JSON schema document for the hospital schema",
)
def get_schema_definition() -> dict[str, Any]:
    try:
        require_schema()
        from common_lib.modules.app_builder.usecases.apps.hospital_management.schema_service import (
            build_definition,
        )

        return build_definition()
    except Exception as exc:
        return error_response(exc)


@router.post(
    "/schema-definition", summary="Apply an edited schema document (additive only)"
)
def apply_schema_definition(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        require_schema()
        from common_lib.modules.app_builder.usecases.apps.hospital_management.schema_service import (
            apply_definition,
        )

        return apply_definition(payload, _engine())
    except Exception as exc:
        return error_response(exc)


@router.get(
    "/data-sources", summary="Live hospital-schema tables with columns and row counts"
)
def get_data_sources() -> dict[str, Any]:
    try:
        require_persistence()
        from common_lib.modules.app_builder.usecases.apps.hospital_management.schema_service import (
            list_data_sources,
        )

        return list_data_sources(_engine())
    except Exception as exc:
        return error_response(exc)


@router.get("/api-endpoints", summary="REST endpoints this app exposes")
def get_api_endpoints() -> dict[str, Any]:
    try:
        require_hospital()
        endpoints: list[dict[str, Any]] = []
        for route in router.routes:
            methods = sorted(getattr(route, "methods", []) or [])
            if not methods:
                continue
            endpoints.append(
                {
                    "method": methods[0],
                    "path": f"/api/v1/hospital{getattr(route, 'path', '')}",
                    "summary": getattr(route, "summary", "") or "",
                }
            )
        return {"endpoints": endpoints}
    except Exception as exc:
        return error_response(exc)


# ── workflow ─────────────────────────────────────────────────────────

router.include_router(workflows.router)
router.include_router(graph.router)
