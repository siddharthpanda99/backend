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


@router.get(
    "/er/{table_name}/rows",
    summary="Read paginated rows from any hospital ER table",
)
def get_er_table_rows(
    table_name: str, limit: int = 50, offset: int = 0
) -> dict[str, Any]:
    try:
        from sqlalchemy import text
        from common_lib.modules.app_builder.usecases.apps.hospital_management.models_er_150 import (
            ER_150_MODELS,
            SCHEMA,
        )

        if table_name not in ER_150_MODELS:
            return {"error": f"Unknown table: {table_name}", "rows": [], "total": 0}
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        engine = _engine()
        with engine.connect() as conn:
            total = conn.execute(
                text(f'SELECT COUNT(*) FROM "{SCHEMA}"."{table_name}"')
            ).scalar() or 0
            res = conn.execute(
                text(
                    f'SELECT * FROM "{SCHEMA}"."{table_name}" '
                    f"LIMIT :lim OFFSET :off"
                ),
                {"lim": safe_limit, "off": safe_offset},
            )
            rows = [dict(r._mapping) for r in res]
        return {
            "table": table_name,
            "schema": SCHEMA,
            "total": int(total),
            "limit": safe_limit,
            "offset": safe_offset,
            "rows": rows,
        }
    except Exception as exc:
        return error_response(exc)


@router.get("/workflow-runs", summary="List hospital workflow runs from hospital.hm_workflow_runs")
def list_hospital_workflow_runs(limit: int = 50, offset: int = 0) -> dict[str, Any]:
    try:
        from sqlalchemy import text

        engine = _engine()
        safe_limit = max(1, min(limit, 200))
        safe_offset = max(0, offset)
        with engine.connect() as conn:
            total = (
                conn.execute(
                    text('SELECT COUNT(*) FROM "hospital"."hm_workflow_runs"')
                ).scalar()
                or 0
            )
            res = conn.execute(
                text(
                    'SELECT * FROM "hospital"."hm_workflow_runs" '
                    "ORDER BY started_at DESC LIMIT :lim OFFSET :off"
                ),
                {"lim": safe_limit, "off": safe_offset},
            )
            runs = [dict(r._mapping) for r in res]
        return {"runs": runs, "total": int(total)}
    except Exception as exc:
        return error_response(exc)


@router.get(
    "/workflow-runs/{run_id}",
    summary="Get one hospital workflow run with its full distributed trace tree",
)
def get_hospital_workflow_run_detail(run_id: str) -> dict[str, Any]:
    try:
        from sqlalchemy import text

        engine = _engine()
        with engine.connect() as conn:
            run_row = (
                conn.execute(
                    text(
                        'SELECT * FROM "hospital"."hm_workflow_runs" WHERE id = :rid'
                    ),
                    {"rid": run_id},
                )
                .mappings()
                .first()
            )
            if not run_row:
                return {"error": f"Run not found: {run_id}", "run": None, "traces": []}
            trace_rows = (
                conn.execute(
                    text(
                        'SELECT * FROM "hospital"."hm_workflow_traces" '
                        "WHERE run_id = :rid ORDER BY started_at ASC, parent_step_id NULLS FIRST"
                    ),
                    {"rid": run_id},
                )
                .mappings()
                .all()
            )
        return {"run": dict(run_row), "traces": [dict(t) for t in trace_rows]}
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
