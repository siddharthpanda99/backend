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
)
from common_lib.modules.app_builder.usecases.apps.hospital_management.intake.service import IntakeService
from common_lib.modules.app_builder.usecases.apps.hospital_management.ordering.service import OrderingService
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


@router.get("/patients/{patient_id}", response_model=RecordOut, summary="Read a patient")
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


# ── workflow ─────────────────────────────────────────────────────────

router.include_router(workflows.router)
router.include_router(graph.router)
