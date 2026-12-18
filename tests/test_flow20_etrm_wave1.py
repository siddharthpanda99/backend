"""FLOWVERIF Wave-1 — ETRM flows E2 + E5 triple-run verification.

* **E2 ``etrm_valuation_mtm``** — ``etrm.valuation.run`` ->
  ``etrm.valuation.calculate_mtm`` (+ freeze/approve) over the seeded
  ``trd_power_swap_001`` trade and seeded ERCOT curve
  (``crv_ercot_rt_v1``, present in the seed). Refusal: missing curve /
  missing price are blocked with typed envelopes (never crash); the
  stale-curve path is probed at the pure ``curve.detect_stale`` level.
  FLOW: subflow ``etrm_valuation`` via ``WorkflowService`` direct (correct
  payload). The ``etrm`` stage pack binds only capture / matching /
  lifecycle / settlement — neither Wave-1 subflow binds to a pack stage,
  so there is no pack-level E2/E5 walk to assert.
* **E5 ``etrm_coal_cargo_lifecycle``** — NODE chain on a NEW synthetic
  coal cargo built via ``etrm.coal.*`` nodes (create_contract ->
  create_cargo -> nominate_vessel -> record_loading -> record_discharge ->
  finalise_quantity_quality -> calculate_price/freight/demurrage/despatch/
  cv -> transfer_title). FLOW: subflow ``etrm_coal_cargo_lifecycle``
  direct, asserting the priced-cargo outcome.
* **CHAT** (no LLM) — ``flow20`` orchestrator plan (snapshot-injected,
  E1-pilot pattern) includes ``etrm.valuation.run``; universal_search
  smoke over the snapshot catalog.

Findings encoded honestly (probed 2026-12-15, tmp SQLite + fake
observability backend, no live dev-DB writes, no live LLM):

1. **Coal was 100% BLOCKED before Wave-1 fixes** — three stacked defects:
   (a) ``coal_nodes.py`` resolved ``_service_or_error("physical")`` ->
   ``EtrmService`` (no coal methods) instead of ``CoalService``;
   (b) ``coal.py`` imported non-existent names (``EtrmInvalidRequest`` /
   ``EtrmUnknownEntity`` from ``errors.py``, ``convert_quantity`` /
   ``Quantity`` from ``units.py``, ``GasDayCalendar`` renamed
   ``MarketCalendar`` in ``calendar.py``) making ``CoalService``
   unimportable. Minimal fixes applied in ``coal_nodes.py`` /
   ``coal.py`` (same-module, no invented logic); the identical stale
   imports in ``lng.py`` / ``refined.py`` / ``renewable.py`` /
   ``structured.py`` / ``reports.py`` are out of scope — reported, not fixed.
2. **Valuation FLOW was blocked** by engine-injected kwargs (``context``)
   leaking through ``etrm_valuation_run`` into ``run_valuation``; fixed
   with a declared-param allowlist in ``valuation_nodes.py``.
3. **Freeze/approve/stale refusals are scaffolds, not gates**:
   ``etrm.valuation.freeze_inputs`` / ``.approve`` /
   ``etrm.curve.detect_stale`` still route to ``EtrmService.capability()``
   -> ``{"status": "configurable", ...}`` (a stale curve does NOT block
   freeze at the node layer; pure ``curve.detect_stale`` works).
   FLIPPED (solids #4): ``etrm.cargo.apply_tolerance`` and coal finalise
   now compute a real discharged-vs-loaded tolerance check when loaded +
   tolerance are supplied (outside -> ``blocked_tolerance``).
4. FLIPPED (solids #4): ``CoalService.calculate_freight/demurrage/
   despatch/cv_conversion`` are real arithmetic now; missing charter
   rate/quantity -> structured ``not_configured`` finding, never "0".
5. CHAT search: the task query ``"value this trade mark-to-market"``
   ranks NO ``etrm.valuation.*`` in top-10 (snapshot *and* DB catalog,
   probed 2026-12-15) — encoded as xfail; ``"calculate MTM value trade"``
   surfaces ``etrm.valuation.calculate_mtm`` at #1.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from sqlmodel import Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmCurve, EtrmTrade
from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema, ensure_etrm_seed_data

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__SEED": "1",
    "ETRM__REFERENCE_DATA": "1",
    "ETRM__TRADE_CAPTURE": "1",
    "ETRM__TRADE_LIFECYCLE": "1",
    "ETRM__CONFIRMATION_MATCHING": "1",
    "ETRM__VALUATION": "1",
    "ETRM__CURVE_CONSTRUCTION": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__COAL": "1",
}

_TRADE_ID = "trd_power_swap_001"
_AS_OF = "2026-11-20T00:00:00+00:00"
_PRICE = "55.00"  # 72000 MWh x $55 = $3,960,000.00 MTM
_EXPECTED_MTM = "3960000.00"

_COAL_CONTRACT_PAYLOAD: dict[str, Any] = {
    "grade": "thermal",
    "calorific_value": 6000,
    "quantity_tonnes": 50000,
    "price_usd_per_tonne": 120,
    "origin": "Newcastle",
    "destination": "Rotterdam",
    "basis": "FOB",
    "incoterms": "FOB Newcastle",
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def seeded_engine(tmp_path, etrm_flags_on):
    """Tmp SQLite only — never the live dev DB."""
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_wave1.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    created = ensure_etrm_seed_data(engine)
    assert "reference_data" in created and "synthetic_scenario" in created
    return engine


def _seeded_trade_and_curve(engine) -> tuple[dict[str, Any], dict[str, Any]]:
    """Seeded trade dict (valuation shape) + seeded ERCOT curve row."""
    with Session(engine) as session:
        trade_row = session.get(EtrmTrade, _TRADE_ID)
        assert trade_row is not None, "seeded trd_power_swap_001 missing"
        curve_row = session.get(EtrmCurve, "crv_ercot_rt_v1")
        assert curve_row is not None, "seeded crv_ercot_rt_v1 missing"
        assert curve_row.commodity == "power"
        assert curve_row.approved is True and curve_row.published is True
        trade = trade_row.model_dump(mode="json")
        curve = curve_row.model_dump(mode="json")
    trade_dict = {
        "id": trade["id"],
        "quantity": trade.get("quantity_canonical") or trade.get("quantity_original"),
        "currency": trade.get("currency"),
        "conversion_factor": "1",
    }
    return trade_dict, curve


# ── E2 NODE mode ─────────────────────────────────────────────────────────────


def test_e2_node_valuation_run_and_mtm_from_seed(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.curve_nodes import etrm_curve_build
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
        etrm_valuation_run,
    )

    trade_dict, seeded_curve = _seeded_trade_and_curve(seeded_engine)
    assert trade_dict["quantity"] == "72000"

    # Seed curves exist (crv_ercot_rt_v1); rebuild via etrm.curve.build in
    # node shape (tenor -> period) to prove the build path end-to-end.
    points = [
        {"period": p.get("tenor"), "price": p["price"]}
        for p in seeded_curve.get("points") or []
    ]
    points.append({"period": "2026-11-20", "price": _PRICE})
    built = etrm_curve_build(
        payload={
            "commodity": "power",
            "currency": "USD",
            "unit": "MWh",
            "as_of": "2026-11-20",
            "points": points,
        }
    )
    assert built.get("commodity") == "power", built
    assert built.get("immutable") is True
    assert built.get("inputs_hash"), built

    run = etrm_valuation_run(
        payload={"trade": trade_dict, "price": _PRICE, "as_of": _AS_OF, "curve": built}
    )
    assert run["valuation_state"] == "calculated", run
    assert run["trade_id"] == _TRADE_ID
    assert str(run["result_pv"]) == _EXPECTED_MTM  # Decimal in-process
    assert run["currency"] == "USD"
    assert run["inputs_frozen"] is True
    assert len(run["inputs_hash"]) == 64
    assert run["indicative_not_official"] is True
    assert run["price_is_final_settlement"] is False

    mtm = etrm_valuation_calculate_mtm(
        payload={"quantity": "72000", "price": _PRICE, "currency": "USD"}
    )
    assert str(mtm["mtm"]) == _EXPECTED_MTM, mtm  # Decimal in-process
    assert mtm["indicative_not_final"] is True
    assert mtm["conversions_pending"] is False


def test_e2_node_freeze_and_approve_are_scaffold_capabilities_finding(etrm_flags_on):
    """FINDING: freeze/approve route to the capability() scaffold.

    There is no real InputsFrozen/approve gate at the node layer today —
    both return {"status": "configurable", "not_invented": True} echoing
    the payload. Asserted as-is so a future real implementation fails
    this test loudly instead of silently changing behaviour.
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import (
        etrm_valuation_approve,
        etrm_valuation_freeze_inputs,
    )

    frozen = etrm_valuation_freeze_inputs(
        payload={"trade_id": _TRADE_ID, "as_of": "2026-11-20"}
    )
    assert frozen["capability"] == "etrm.valuation.freeze_inputs", frozen
    assert frozen["status"] == "configurable"
    assert frozen["not_invented"] is True

    approved = etrm_valuation_approve(payload={"trade_id": _TRADE_ID})
    assert approved["capability"] == "etrm.valuation.approve", approved
    assert approved["status"] == "configurable"
    assert approved["not_invented"] is True


def test_e2_refusal_missing_curve_and_price_blocked_not_crash_finding(etrm_flags_on):
    """Refusal (real paths): missing curve / missing price -> typed envelope.

    FINDING on the stale path: ``etrm.curve.detect_stale`` NODE is also a
    capability scaffold (a stale observation does NOT block freeze at the
    node layer); the pure ``curve.detect_stale`` predicate itself works
    (None/old -> True, fresh -> False).
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.curve import detect_stale as pure_detect_stale
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.curve_nodes import (
        etrm_curve_build,
        etrm_curve_detect_stale,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
    )

    missing_curve = etrm_curve_build(payload={"commodity": "power", "points": []})
    assert missing_curve["error"] == "etrm_missing_data", missing_curve
    assert missing_curve["code"] == "etrm_missing_data"
    assert missing_curve["status_hint"] == 424

    missing_price = etrm_valuation_calculate_mtm(
        payload={"quantity": "72000", "currency": "USD"}
    )
    assert missing_price["error"] == "etrm_missing_data", missing_price
    assert missing_price["details"] == {"field": "price"}

    # Pure stale predicate: missing/stale -> True (blocked semantics exist
    # in the engine), fresh -> False. Never raises, never zero-fills.
    assert pure_detect_stale(None, now=_AS_OF) is True
    assert pure_detect_stale("2020-01-01T00:00:00+00:00", now=_AS_OF) is True
    assert (
        pure_detect_stale("2026-11-20T00:00:00+00:00", now="2026-11-20T00:30:00+00:00")
        is False
    )

    # FINDING: the NODE wrapper does not call that predicate — scaffold echo.
    node_stale = etrm_curve_detect_stale(
        payload={"obs_time": "2020-01-01T00:00:00+00:00", "now": _AS_OF}
    )
    assert node_stale["capability"] == "etrm.curve.detect_stale", node_stale
    assert node_stale["status"] == "configurable"
    assert node_stale["not_invented"] is True


# ── E5 NODE mode ─────────────────────────────────────────────────────────────


def _coal_chain_up_to_finalise(final_quantity: str = "49800") -> dict[str, Any]:
    """Run the E5 node chain; return every step's output keyed by node."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.coal_nodes import (
        etrm_coal_create_cargo,
        etrm_coal_create_contract,
        etrm_coal_finalise_quantity_quality,
        etrm_coal_nominate_vessel,
        etrm_coal_record_discharge,
        etrm_coal_record_loading,
    )

    contract = etrm_coal_create_contract(payload=dict(_COAL_CONTRACT_PAYLOAD))
    cargo = etrm_coal_create_cargo(
        contract_id=contract["contract_id"],
        quantity_tonnes=50000,
        load_port="Newcastle",
        discharge_port="Rotterdam",
        laycan_start="2026-12-01",
        laycan_end="2026-12-10",
        incoterms="FOB Newcastle",
    )
    cargo_id = cargo["cargo_id"]
    return {
        "contract": contract,
        "cargo": cargo,
        "nominated": etrm_coal_nominate_vessel(
            cargo_id=cargo_id, vessel_id="MV Probe", eta="2026-12-05", etd="2026-12-03"
        ),
        "loading": etrm_coal_record_loading(
            cargo_id=cargo_id, quantity_loaded="50000", quality_cert={"cv": 6000}
        ),
        "discharge": etrm_coal_record_discharge(
            cargo_id=cargo_id, quantity_discharged="49800", quality_cert={"cv": 5950}
        ),
        "finalised": etrm_coal_finalise_quantity_quality(
            cargo_id=cargo_id, final_quantity=final_quantity, quality_cert={"cv": 5950}
        ),
    }


def test_e5_node_coal_chain_priced_cargo(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.coal_nodes import (
        etrm_coal_calculate_cv_conversion,
        etrm_coal_calculate_demurrage,
        etrm_coal_calculate_despatch,
        etrm_coal_calculate_freight,
        etrm_coal_calculate_price,
        etrm_coal_transfer_title,
    )

    steps = _coal_chain_up_to_finalise()
    assert steps["contract"]["status"] == "draft"
    assert steps["contract"]["contract_id"]
    assert steps["cargo"]["status"] == "planned"
    cargo_id = steps["cargo"]["cargo_id"]
    assert steps["nominated"] == {
        "cargo_id": cargo_id,
        "vessel_id": "MV Probe",
        "status": "vessel_nominated",
    }
    assert steps["loading"]["event"] == "loading_completed"
    assert steps["loading"]["quantity_loaded"] == "50000"
    assert steps["discharge"]["event"] == "discharge_completed"
    assert steps["discharge"]["quantity_discharged"] == "49800"
    assert steps["finalised"]["status"] == "quantity_final"
    assert steps["finalised"]["final_quantity"] == "49800"

    price = etrm_coal_calculate_price(index_price="120", quality_adjustment="-2")
    assert price["price_per_tonne"] == "118", price  # 120 + (-2), real arithmetic
    assert price["currency"] == "USD"

    # FLIPPED (solids #4): freight/demurrage/despatch/CV are real arithmetic.
    # Rate-only charter (no quantity) -> honest not_configured, never "0".
    freight = etrm_coal_calculate_freight(
        cargo_id=cargo_id, charter_party={"rate": "10"}
    )
    assert freight["cargo_id"] == cargo_id and freight["status"] == "not_configured", (
        freight
    )
    assert "freight_usd" not in freight and "quantity_tonnes" in freight["missing"]
    freight_full = etrm_coal_calculate_freight(
        cargo_id=cargo_id,
        charter_party={"rate": "10", "quantity_tonnes": "50000"},
    )
    assert freight_full["freight_usd"] == "500000.00", freight_full  # 10 * 50000
    demurrage = etrm_coal_calculate_demurrage(
        cargo_id=cargo_id, laytime_allowed=48, laytime_used=60, demurrage_rate="10000"
    )
    assert demurrage["cargo_id"] == cargo_id, demurrage
    assert demurrage["demurrage_usd"] == "120000.00"  # 12h excess * 10000
    despatch = etrm_coal_calculate_despatch(
        cargo_id=cargo_id, laytime_saved=10, despatch_rate="5000"
    )
    assert despatch["cargo_id"] == cargo_id, despatch
    assert despatch["despatch_usd"] == "50000.00"  # 10h * 5000
    cv = etrm_coal_calculate_cv_conversion(cv_kcal_kg="6000", cargo_id=cargo_id)
    assert cv["cargo_id"] == cargo_id and cv["status"] == "not_configured", cv
    assert "energy_mmbtu" not in cv and "quantity_tonnes" in cv["missing"]
    cv_full = etrm_coal_calculate_cv_conversion(
        cv_kcal_kg="6000", cargo_id=cargo_id, quantity_tonnes="50000"
    )
    assert cv_full["energy_mmbtu"] == "1190495.0872", cv_full

    title = etrm_coal_transfer_title(cargo_id=cargo_id, incoterms="FOB Newcastle")
    assert title["title_transferred"] is True
    assert title["incoterms"] == "FOB Newcastle"


def test_e5_refusal_missing_field_blocked_not_crash(etrm_flags_on):
    """Refusal (real path): missing mandatory contract field -> envelope."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.coal_nodes import etrm_coal_create_contract

    refused = etrm_coal_create_contract(payload={"calorific_value": 6000})
    assert refused["error"] == "etrm_invalid_argument", refused
    assert refused["code"] == "etrm_invalid_argument"
    assert "grade" in refused["message"]
    assert refused["status_hint"] == 400


def test_e5_refusal_tolerance_not_enforced_finding(etrm_flags_on):
    """FLIPPED (solids #4): discharged-vs-loaded tolerance refusal is real.

    With loaded quantity + tolerance supplied, finalising 30000t against
    50000t loaded (0.5% tolerance) is ``blocked_tolerance`` (NOT finalised);
    without tolerance data the check reports ``not_configured`` and the
    pass-case status is unchanged. ``etrm.cargo.apply_tolerance`` computes
    the same check directly.
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.coal_nodes import (
        etrm_coal_finalise_quantity_quality,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.physical_nodes import etrm_cargo_apply_tolerance

    steps = _coal_chain_up_to_finalise(final_quantity="30000")
    cargo_id = steps["cargo"]["cargo_id"]
    # Stateless pass-case: no loaded/tolerance supplied -> unchanged status.
    assert steps["finalised"]["status"] == "quantity_final", steps["finalised"]
    assert steps["finalised"]["final_quantity"] == "30000"

    blocked = etrm_coal_finalise_quantity_quality(
        cargo_id=cargo_id,
        final_quantity="30000",
        quality_cert={"loaded_quantity": "50000", "tolerance": "0.005"},
    )
    assert blocked["status"] == "blocked_tolerance", blocked
    assert blocked["tolerance_check"]["blocked"] is True

    inside = etrm_coal_finalise_quantity_quality(
        cargo_id=cargo_id,
        final_quantity="49800",
        quality_cert={"loaded_quantity": "50000", "tolerance": "0.005"},
    )
    assert inside["status"] == "quantity_final", inside

    tol = etrm_cargo_apply_tolerance(
        payload={"loaded": "50000", "discharged": "30000", "tolerance": "0.005"}
    )
    assert tol["blocked"] is True and tol["status"] == "outside_tolerance", tol
    assert tol["allowed_difference"] == "250.000"


# ── FLOW mode (direct subflows; fake observability backend, E1 pattern) ─────


class _NoopObservabilityBackend:
    """Persistence-only fake: drops observability events (no dev-DB writes)."""

    def __init__(self, engine=None):
        pass

    def emit(self, event):
        pass

    def flush(self):
        pass

    def close(self):
        pass


def _patch_observability_backend(monkeypatch):
    import common_lib.modules.workflows.service as workflows_service

    monkeypatch.setattr(
        workflows_service, "SQLAlchemyBackend", _NoopObservabilityBackend
    )
    return workflows_service


def _run_subflow_events(
    monkeypatch, subflow: str, inputs: dict[str, Any]
) -> list[dict[str, Any]]:
    """Real WorkflowService execution, sentinel-stripped exactly as
    StageRunService._run_subflow does; only persistence is faked."""
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    workflows_service = _patch_observability_backend(monkeypatch)
    definition = WorkflowRegistry().get_workflow(subflow)
    assert definition is not None, f"subflow {subflow} not in registry"
    nodes = [
        n
        for n in definition["nodes"]
        if n.get("type") not in {"workflow.input", "workflow.output"}
    ]
    edges = [
        e
        for e in definition.get("edges", [])
        if not str(e.get("from", "")).startswith("wf_in_")
        and not str(e.get("to", "")).startswith("wf_out_")
    ]

    async def _run() -> list[dict[str, Any]]:
        events: list[dict[str, Any]] = []
        stream = await workflows_service.WorkflowService().run_workflow_stream(
            nodes=nodes,
            edges=edges,
            inputs=inputs,
            workflow_id=f"wave1_{subflow}",
            name=subflow,
        )
        async for event in stream:
            events.append(event)
        return events

    return asyncio.run(_run())


def _all_tool_outputs(events: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        e["tool_outputs"]
        for e in events
        if isinstance(e.get("tool_outputs"), dict) and e["tool_outputs"]
    ]


def test_e2_flow_valuation_subflow_direct(seeded_engine, monkeypatch):
    """Subflow ``etrm_valuation`` (single valuation.run node) direct.

    Pack note: pack ``etrm`` stages are capture/matching/lifecycle/
    settlement — ``etrm_valuation`` binds to no pack stage, so direct
    WorkflowService execution is the FLOW evidence (no pack walk).
    """
    trade_dict, _curve = _seeded_trade_and_curve(seeded_engine)
    events = _run_subflow_events(
        monkeypatch,
        "etrm_valuation",
        {"payload": {"trade": trade_dict, "price": _PRICE, "as_of": _AS_OF}},
    )
    types = [e.get("event_type") for e in events]
    assert "workflow.completed" in types, types
    assert "workflow.failed" not in types
    assert "tool.execution.failed" not in types, events

    outputs = _all_tool_outputs(events)
    assert outputs, "valuation subflow produced no tool outputs"
    result = outputs[-1]
    assert result["valuation_state"] == "calculated", result
    assert result["trade_id"] == _TRADE_ID
    assert result["result_pv"] == _EXPECTED_MTM
    assert result["inputs_frozen"] is True
    assert len(result["inputs_hash"]) == 64
    assert result["indicative_not_official"] is True


def test_e5_flow_coal_cargo_subflow_direct(etrm_flags_on, monkeypatch):
    """Subflow ``etrm_coal_cargo_lifecycle`` direct -> priced cargo.

    Inputs follow the subflow YAML parameters (cargo_payload + scalars).
    The contract is created via the NODE first (the subflow starts at
    create_cargo); cargo_id originates inside the subflow and propagates
    via edges to loading/discharge/finalise/price/freight/title nodes.
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.coal_nodes import etrm_coal_create_contract

    contract = etrm_coal_create_contract(payload=dict(_COAL_CONTRACT_PAYLOAD))
    cargo_payload = {
        "contract_id": contract["contract_id"],
        "quantity_tonnes": 50000,
        "load_port": "Newcastle",
        "discharge_port": "Rotterdam",
        "laycan_start": "2026-12-01",
        "laycan_end": "2026-12-10",
        "incoterms": "FOB Newcastle",
    }
    events = _run_subflow_events(
        monkeypatch,
        "etrm_coal_cargo_lifecycle",
        {
            "cargo_payload": cargo_payload,
            "payload": cargo_payload,
            "vessel_id": "MV Probe",
            "eta": "2026-12-05",
            "etd": "2026-12-03",
            "loading_qty": "50000",
            "discharge_qty": "49800",
            "quality_cert": {"cv": 6000},
            "final_qty": "49800",
            "index_price": "120",
            "quality_adjustment": "-2",
            "charter_party": {"rate": "10"},
            "laytime_allowed": 48,
            "laytime_used": 60,
            "demurrage_rate": "10000",
            "laytime_saved": 5,
            "despatch_rate": "5000",
            "incoterms": "FOB Newcastle",
            "cv_kcal_kg": "6000",
        },
    )
    types = [e.get("event_type") for e in events]
    assert "workflow.completed" in types, types
    assert "tool.execution.failed" not in types, [
        (e.get("tool_id"), e.get("error"))
        for e in events
        if e.get("event_type") == "tool.execution.failed"
    ]

    outputs = _all_tool_outputs(events)
    assert outputs, "coal subflow produced no tool outputs"
    by_key = {}
    for out in outputs:
        for key in (
            "cargo_id",
            "price_per_tonne",
            "final_quantity",
            "title_transferred",
            "event",
        ):
            if key in out:
                by_key.setdefault(key, []).append(out)

    assert by_key["price_per_tonne"], outputs
    assert by_key["price_per_tonne"][-1]["price_per_tonne"] == "118"
    assert by_key["price_per_tonne"][-1]["currency"] == "USD"
    assert by_key["final_quantity"][-1]["final_quantity"] == "49800"
    assert by_key["final_quantity"][-1]["status"] == "quantity_final"
    assert by_key["title_transferred"][-1]["title_transferred"] is True
    events_seen = {o["event"] for o in by_key["event"]}
    assert {"loading_completed", "discharge_completed"} <= events_seen
    cargo_ids = {o["cargo_id"] for o in by_key["cargo_id"]}
    # The subflow-created cargo id propagates via edges; only the two CV
    # nodes fall back to the "placeholder" cargo (their edges carry no
    # cargo_id — FINDING, probed: create_cargo->cv edge unresolvable).
    assert any(cid != "placeholder" for cid in cargo_ids), cargo_ids


# ── CHAT mode (no LLM; snapshot-injected, deterministic) ─────────────────────


@pytest.fixture(scope="module")
def snapshot_nodes():
    from common_lib.modules.nodes_registry import load_snapshot_nodes

    nodes = load_snapshot_nodes()
    if not nodes:
        pytest.skip("node snapshot unavailable — CHAT catalog prerequisite missing")
    return nodes


def _universal_search(nodes, query: str, limit: int = 10) -> list[str]:
    from common_lib.modules.orchestration.toolchain.universal_search import (
        UniversalSearchService,
    )

    service = UniversalSearchService(
        node_provider=lambda: nodes,
        workflow_provider=lambda: [],
        kb_provider=lambda q, k: [],
        kg_provider=lambda q, k: [],
        skill_provider=lambda: [],
        prompt_provider=lambda: [],
        pipeline_provider=lambda: [],
        pm_ticket_filer=lambda capability, description: None,
    )
    result = service.search(query, limit=limit, file_gap_ticket=False)
    assert result["sources_status"]["nodes"] == "ok"
    json.dumps(result, default=str)  # chat consumers need serialisable results
    return [c.get("id") for c in result["candidates"]]


def test_e2_chat_flow20_plan_includes_valuation_and_coal_nodes(snapshot_nodes):
    from common_lib.modules.cli.orchestrator_yaml import (
        ResolutionContext,
        load_orchestrator,
        plan_orchestrator,
    )

    spec, _path = load_orchestrator("flow20")
    assert spec.tools is not None and spec.tools.allow is not None
    assert "etrm.*" in spec.tools.allow

    plan = plan_orchestrator(
        spec, ctx=ResolutionContext(catalog_nodes=snapshot_nodes, mirrored_counts={})
    )
    assert plan["ok"] is True, plan.get("unresolved")
    tools = plan["resolved"]["resolved_tools"]
    assert "etrm.valuation.run" in tools
    assert "etrm.valuation.calculate_mtm" in tools
    assert "etrm.coal.create_cargo" in tools
    assert "etrm.coal.finalise_quantity_quality" in tools


def test_e2_chat_search_mtm_query_surfaces_valuation(snapshot_nodes):
    """Loose-rank smoke: an MTM-calculation query surfaces the MTM node."""
    ids = _universal_search(snapshot_nodes, "calculate MTM value trade")
    assert "etrm.valuation.calculate_mtm" in ids[:3], ids


# Flipped 2026-12-15: Wave-2 chat-vocabulary fix (valuation.run/calculate_mtm
# gained mark-to-market vocabulary) + snapshot regen (29,156 nodes) + DB
# rescan put etrm.valuation.run at #1 for this query (was xfail: absent
# top-10 in snapshot 27,243 + DB 29,715 catalogs).
def test_e2_chat_search_task_query_finds_valuation(snapshot_nodes):
    ids = _universal_search(snapshot_nodes, "value this trade mark-to-market")
    assert any(str(i).startswith("etrm.valuation.") for i in ids[:10]), ids
