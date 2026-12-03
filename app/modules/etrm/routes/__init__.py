"""ETRM API routes — thin transport layer. Single prefix `/etrm` (ROUTER_DEFINITIONS); no double-prefix."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.modules.etrm.routes._errors import http_error
from app.modules.etrm.routes._flags import (
    flag_state,
    require_capability,
    require_etrm,
    require_persistence,
    require_schema,
)
from common_lib.modules.etrm import service as service_mod
from common_lib.modules.etrm.errors import EtrmError

router = APIRouter(
    tags=["ETRM"]
)  # NO own prefix; ROUTER_DEFINITIONS adds /etrm (single layer)

_service = service_mod.EtrmService()


@router.get("/health", summary="ETRM health + flag state (ungated)")
def health() -> dict[str, Any]:
    return _service.health()


@router.get("/flags", summary="ETRM flags (ungated)")
def flags_route() -> dict[str, Any]:
    return flag_state()


@router.get("/open-decisions", summary="§23 20 open decisions register (not invented)")
def open_decisions() -> dict[str, Any]:
    return _service.open_decisions()


@router.get("/vocabulary", summary="List ETRM vocabularies")
def vocabulary() -> dict[str, Any]:
    require_etrm()
    return _service.list_vocabulary()


@router.post("/ensure-schema", summary="Create etrm_* tables (scoped; no Alembic)")
def ensure_schema(body: dict[str, Any] | None = None) -> dict[str, Any]:
    require_schema()
    try:
        created = _service.ensure_schema(force=bool((body or {}).get("force", False)))
        return {"created": created, "count": len(created)}
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/validate", summary="Validate an object")
def validate(body: dict[str, Any]) -> dict[str, Any]:
    require_etrm()
    try:
        return _service.validate(
            object_type=body.get("object_type", "trade"),
            payload=body.get("payload", {}),
        )
    except EtrmError as exc:
        raise http_error(exc) from exc


# Trade capture + lifecycle (thin; one service call)
@router.post("/trades/capture", summary="Capture a trade")
def trade_capture(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("trade_capture")
    try:
        return _service.trade_capture(body)
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/trades/{verb}", summary="Trade lifecycle verb")
def trade_transition(verb: str, body: dict[str, Any]) -> dict[str, Any]:
    require_capability("trade_lifecycle")
    try:
        return _service.trade_transition(
            trade=body.get("trade", {}),
            verb=verb,
            actor=body.get("actor"),
            reason=body.get("reason"),
            override_evidence=body.get("override_evidence"),
            payload=body.get("event_payload"),
        )
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/trades/validate", summary="Validate a trade")
def trade_validate(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("trade_capture")
    try:
        return _service.trade_validate(body)
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/confirmation/match", summary="Confirmation matching")
def confirmation_match(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("confirmation_matching")
    try:
        return _service.confirmation_match(
            trade=body.get("trade", {}),
            confirmation=body.get("confirmation", {}),
            tolerances=body.get("tolerances"),
        )
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/positions/generate", summary="Generate a position")
def position_generate(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("position_engine")
    try:
        return _service.position_generate(body.get("trade", body))
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/marketdata/ingest", summary="Ingest market data")
def marketdata_ingest(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("market_data")
    try:
        return _service.marketdata_ingest(body)
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/valuation/run", summary="Run valuation")
def valuation_run(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("valuation")
    try:
        return _service.valuation_run(
            body.get("trade", {}), **{k: v for k, v in body.items() if k != "trade"}
        )
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/pnl/explain", summary="P&L explain")
def pnl_explain(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("pnl")
    try:
        return _service.pnl_explain(
            body.get("opening", 0), body.get("closing", 0), body.get("movements")
        )
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.post("/settlement/calculate", summary="Settlement calculation")
def settlement_calculate(body: dict[str, Any]) -> dict[str, Any]:
    require_capability("settlement")
    try:
        return _service.settlement_calculate(
            body.get("trade", {}), **{k: v for k, v in body.items() if k != "trade"}
        )
    except EtrmError as exc:
        raise http_error(exc) from exc


@router.get("/events", summary="List events")
def events(
    object_id: str | None = None, event_type: str | None = None
) -> dict[str, Any]:
    require_capability("events")
    return {"events": _service.event_list(object_id=object_id, event_type=event_type)}
