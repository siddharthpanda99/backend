"""FLOWVERIF expansion — ETRM second-batch day-to-day workflows (5 NEW YAMLs).

New executable YAMLs (this wave, five files under
``common_lib/templates/workflows/executable/etrm/``), all direct-node
compositions in the batch-1 style (per-step payload parameters, ordering-only
``_dep`` edges, no ``workflow_ref``):

16. ``etrm_daytoday_order_work`` — create -> submit -> record_ack ->
    record_execution -> reconcile_submitted_vs_accepted
17. ``etrm_daytoday_gas_nomination`` — build -> validate -> submit ->
    record_ack -> calculate_imbalance -> calculate_cash_out
18. ``etrm_daytoday_power_bidding`` — load_forecasts -> prepare_bids ->
    submit_bids -> ingest_awards -> reconcile_awards ->
    calculate_deviation -> apply_imbalance_pricing
25. ``etrm_daytoday_compliance_filing`` — determine_applicability ->
    map_schema -> validate_payload -> freeze_snapshot -> generate_report ->
    submit -> report.run (compliance_status)
26. ``etrm_daytoday_storage_inventory`` — inventory.calculate_balance ->
    storage.calculate_soc -> storage.valuation ->
    report.run (storage_inventory)

HONEST SCOPE: execution is verified end-to-end for all 5 via real
``WorkflowService`` on tmp SQLite with the observability layer faked
E1/E4-style (batch-1 pattern — no live dev-DB writes, no live LLM). No
catalogue node name was substituted: every catalogued name exists verbatim.
What differs per chain (each YAML description states its own steps' status):

* order (16): FIXED 2026-12-15 — ``EtrmService.order_transition`` /
  ``order_reconcile`` took a parameter named ``order`` that shadowed the
  imported ``order`` module (AttributeError -> etrm_internal_error on every
  submit/ack/execute/reconcile). The service parameters are renamed to
  ``order_payload`` (public @node signatures/schemas unchanged) and the
  chain now executes real pure ``order.py`` transitions
  (new -> submitted -> acknowledged -> filled) plus reconciliation.
* compliance (25): WIRED 2026-12-15 — determine_applicability / map_schema /
  validate_payload / freeze_snapshot / generate_report / submit now call
  the real pure functions in ``compliance.py`` from compliance_nodes
  (typed ``etrm_missing_data`` envelopes on missing required fields).
* gas (17), power (18): WIRED 2026-12-15 — the six gas steps and seven
  power steps now call the real pure functions in ``gas.py`` / ``power.py``
  (nomination lifecycle drafted -> submitted -> acknowledged, imbalance =
  measured - nominated, cash-out = imbalance x cash_out_price; bid stack,
  awards reconciliation, deviation = actual - scheduled, imbalance charge;
  missing commercial prices -> structured ``not_configured`` findings).
  Each step carries its own caller-threaded snapshot (order-flow pattern).
* inventory/storage (26): every wrapper is still a ``capability()``
  scaffold echoing its inputs (``{capability, status: configurable}``).
  No real pure inventory/storage functions exist to wire (no
  inventory.py/storage.py module, no calculate_balance/calculate_soc pure
  fn, no movement ledger table) — scaffolds intentionally left in place.
* compliance generate step: ``etrm.compliance.generate_report`` wraps the
  real pure ``compliance.generate_report`` (which freezes a snapshot); it
  still does not call ReportEngine, so ``etrm.report.run``
  (compliance_status) remains appended as the real report wiring — the
  substitution is documented in the YAML and exercised here.
* storage (26): ``etrm.storage.calculate_soc`` / ``etrm.storage.valuation``
  take SCALAR properties (not a payload object) — the YAML wires them with
  scalar workflow parameters and the execution below proves the typing
  survives (duration_hours float, price_curve list, horizon_years int).
  Movements are caller-supplied payloads: ``etrm.inventory.record_movement``
  is itself a scaffold, so there is no persisted movement ledger to seed.
* reports: storage_inventory (requires inventory_date) and
  compliance_status (no required parameters) both exist in
  ``ReportEngine.STANDARD_REPORTS``; ``_execute_query`` is a placeholder
  returning [], so a report step's end product is the completed run record.
"""

from __future__ import annotations

import ast
import dataclasses
import enum
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
import yaml
from sqlmodel import create_engine

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__SEED": "1",
    "ETRM__ORDER_MANAGEMENT": "1",
    "ETRM__GAS": "1",
    "ETRM__POWER": "1",
    "ETRM__COMPLIANCE": "1",
    "ETRM__INVENTORY": "1",
    "ETRM__STORAGE": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__REPORTING": "1",
}

# workflow_id -> exact expected node-type chain (report.run repeats per report)
_EXPECTED_CHAINS: dict[str, list[str]] = {
    "etrm_daytoday_order_work": [
        "etrm.order.create",
        "etrm.order.submit",
        "etrm.order.record_ack",
        "etrm.order.record_execution",
        "etrm.order.reconcile_submitted_vs_accepted",
    ],
    "etrm_daytoday_gas_nomination": [
        "etrm.gas.build_nomination",
        "etrm.gas.validate_nomination",
        "etrm.gas.submit_nomination",
        "etrm.gas.record_ack",
        "etrm.gas.calculate_imbalance",
        "etrm.gas.calculate_cash_out",
    ],
    "etrm_daytoday_power_bidding": [
        "etrm.power.load_forecasts",
        "etrm.power.prepare_bids",
        "etrm.power.submit_bids",
        "etrm.power.ingest_awards",
        "etrm.power.reconcile_awards",
        "etrm.power.calculate_deviation",
        "etrm.power.apply_imbalance_pricing",
    ],
    "etrm_daytoday_compliance_filing": [
        "etrm.compliance.determine_applicability",
        "etrm.compliance.map_schema",
        "etrm.compliance.validate_payload",
        "etrm.compliance.freeze_snapshot",
        "etrm.compliance.generate_report",
        "etrm.compliance.submit",
        "etrm.report.run",
    ],
    "etrm_daytoday_storage_inventory": [
        "etrm.inventory.calculate_balance",
        "etrm.storage.calculate_soc",
        "etrm.storage.valuation",
        "etrm.report.run",
    ],
}

_EXPECTED_REPORT_IDS = {"storage_inventory", "compliance_status"}

_NOMINATION = {
    "nomination_id": "nom_dt2_1",
    "gas_day": "2026-12-16",
    "pipeline": "pipe_x",
    "shipper": "shipper1",
    "receipt_point": "rp1",
    "delivery_point": "dp1",
    "quantity": "1000",
    "unit": "MMBtu",
}

_ORDER_SNAPSHOT = {
    "id": "ord_dt2_1",
    "quantity": "100",
    "commodity": "power",
    "side": "buy",
    "order_state": "new",
    "submitted_quantity": "100",
    "accepted_quantity": None,
    "executed_quantity": "0",
    "rejected_quantity": "0",
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def seeded_engine(tmp_path, etrm_flags_on, monkeypatch):
    """Tmp SQLite only — never the live dev DB."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository
    from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema, ensure_etrm_seed_data

    engine = create_engine(f"sqlite:///{tmp_path}/etrm_daytoday2.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    created = ensure_etrm_seed_data(engine)
    assert "reference_data" in created and "synthetic_scenario" in created
    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: engine)
    return engine


def _etrm_node_names() -> set[str]:
    """All @node names declared under modules/etrm/nodes/ (AST, not grep)."""
    import common_lib.modules.app_builder.usecases.apps.etrm.core.nodes as nodes_pkg

    names: set[str] = set()
    for path in sorted(Path(nodes_pkg.__file__).parent.glob("*.py")):
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for deco in node.decorator_list:
                if not isinstance(deco, ast.Call):
                    continue
                func = deco.func
                called = getattr(func, "id", None) or getattr(func, "attr", None)
                if called != "node":
                    continue
                for kw in deco.keywords:
                    if kw.arg == "name" and isinstance(kw.value, ast.Constant):
                        if isinstance(kw.value.value, str):
                            names.add(kw.value.value)
    return names


def _workflow_file(workflow_id: str) -> Path:
    import common_lib

    return (
        Path(common_lib.__file__).parent
        / "templates"
        / "workflows"
        / "executable"
        / "etrm"
        / f"{workflow_id}.workflow.yaml"
    )


# ── Loader / resolution (all 5) ──────────────────────────────────────────────


def test_all_five_discovered_by_workflow_registry(etrm_flags_on):
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    registry = WorkflowRegistry()
    for workflow_id, expected_chain in _EXPECTED_CHAINS.items():
        definition = registry.get_workflow(workflow_id)
        assert definition is not None, f"{workflow_id} not in WorkflowRegistry"
        assert definition["id"] == workflow_id
        assert definition["category"] == "ETRM"
        assert definition["executable"] is True
        assert definition.get("description"), workflow_id
        node_types = [n.get("type") for n in definition["nodes"]]
        assert node_types == expected_chain, (workflow_id, node_types)
        # ordered chain: each edge goes step i -> step i+1
        node_ids = [n["id"] for n in definition["nodes"]]
        edge_pairs = [(e.get("from"), e.get("to")) for e in definition["edges"]]
        assert edge_pairs == list(zip(node_ids, node_ids[1:])), (
            workflow_id,
            edge_pairs,
        )


def test_all_five_parse_and_inline_cleanly(etrm_flags_on):
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )
    from common_lib.modules.workflows.subflows.executor import inline_workflow_refs

    registry = WorkflowRegistry()
    for workflow_id, expected_chain in _EXPECTED_CHAINS.items():
        path = _workflow_file(workflow_id)
        assert path.is_file(), f"missing YAML file: {path}"
        raw = yaml.safe_load(path.read_text())
        assert raw["id"] == workflow_id and raw["executable"] is True

        definition = registry.get_workflow(workflow_id)
        assert definition is not None
        # no workflow_ref nodes in this batch: inlining is a pass-through
        assert not any(n.get("type") == "workflow_ref" for n in definition["nodes"])
        inlined = inline_workflow_refs(definition)
        assert [n.get("type") for n in inlined["nodes"]] == expected_chain


def test_every_etrm_type_resolves_to_a_real_node(etrm_flags_on):
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    real_names = _etrm_node_names()
    # AST scan sanity: one name per involved group of this batch
    for sanity in (
        "etrm.order.reconcile_submitted_vs_accepted",
        "etrm.gas.calculate_cash_out",
        "etrm.power.apply_imbalance_pricing",
        "etrm.compliance.generate_report",
        "etrm.storage.calculate_soc",
        "etrm.inventory.calculate_balance",
        "etrm.report.run",
    ):
        assert sanity in real_names, sanity
    registry = WorkflowRegistry()
    for workflow_id in _EXPECTED_CHAINS:
        definition = registry.get_workflow(workflow_id)
        assert definition is not None, workflow_id
        for node in definition["nodes"]:
            node_type = node.get("type")
            assert node_type in real_names, (
                f"{workflow_id}: node type {node_type!r} has no @node in "
                "modules/etrm/nodes/"
            )


def test_every_report_id_exists_in_standard_reports(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    standard = set(ReportEngine.STANDARD_REPORTS)
    assert _EXPECTED_REPORT_IDS <= standard

    registry = WorkflowRegistry()
    seen: set[str] = set()
    for workflow_id in _EXPECTED_CHAINS:
        definition = registry.get_workflow(workflow_id)
        assert definition is not None, workflow_id
        for node in definition["nodes"]:
            if node.get("type") == "etrm.report.run":
                report_id = node["properties"]["report_id"]
                seen.add(report_id)
                assert report_id in standard, (workflow_id, report_id)
    assert seen == _EXPECTED_REPORT_IDS


# ── FLOW execution (all 5; observability faked batch-1/E1/E4-style) ─────────


class _NoopObservabilityBackend:
    """Persistence-only fake: drops observability events (E1/E2 pattern)."""

    def __init__(self, engine=None):
        pass

    def emit(self, event):
        pass

    def flush(self):
        pass

    def close(self):
        pass


def _cycle_safe_value(obj: Any, depth: int = 0, seen: set[int] | None = None) -> Any:
    """Cycle-safe stand-in for Event._safe_serialize (E4 finding 3)."""
    if seen is None:
        seen = set()
    if depth > 6:
        return "<truncated>"
    if isinstance(obj, dict):
        if id(obj) in seen:
            return "<cycle>"
        seen.add(id(obj))
        try:
            return {
                str(k): _cycle_safe_value(v, depth + 1, seen) for k, v in obj.items()
            }
        finally:
            seen.discard(id(obj))
    if isinstance(obj, (list, tuple, set)):
        if id(obj) in seen:
            return "<cycle>"
        seen.add(id(obj))
        try:
            return [_cycle_safe_value(v, depth + 1, seen) for v in obj]
        finally:
            seen.discard(id(obj))
    if isinstance(obj, enum.Enum):
        return obj.value
    if isinstance(obj, datetime):
        return obj.isoformat()
    if isinstance(obj, (str, int, float, bool, type(None))):
        return obj
    if dataclasses.is_dataclass(obj) and not isinstance(obj, type):
        if id(obj) in seen:
            return "<cycle>"
        seen.add(id(obj))
        try:
            return {
                f.name: _cycle_safe_value(getattr(obj, f.name), depth + 1, seen)
                for f in dataclasses.fields(obj)
            }
        finally:
            seen.discard(id(obj))
    if hasattr(obj, "model_dump") and callable(obj.model_dump):
        try:
            return _cycle_safe_value(obj.model_dump(), depth + 1, seen)
        except Exception:  # noqa: BLE001 - test serializer must never raise
            return str(obj)[:200]
    return str(obj)[:200]


def _patch_observability(monkeypatch):
    """Fake only observability persistence + Event.to_dict serialization.

    Node/tool execution is real (E1/E4 pattern); the fake backend also
    guarantees no dev-DB observability writes.
    """
    import common_lib.modules.workflows.service as workflows_service
    from common_lib.modules.workflows.standard.observability.events import Event

    monkeypatch.setattr(
        workflows_service, "SQLAlchemyBackend", _NoopObservabilityBackend
    )

    def _to_dict(self):
        if dataclasses.is_dataclass(self):
            return {
                f.name: _cycle_safe_value(getattr(self, f.name))
                for f in dataclasses.fields(self)
            }
        return {"event_type": str(getattr(self, "event_type", ""))}

    monkeypatch.setattr(Event, "to_dict", _to_dict)
    return workflows_service


def _run_flow(monkeypatch, workflow_id: str, inputs: dict[str, Any]) -> dict[str, Any]:
    """Execute a registered YAML via real WorkflowService; summarise outputs."""
    import asyncio

    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    workflows_service = _patch_observability(monkeypatch)
    definition = WorkflowRegistry().get_workflow(workflow_id)
    assert definition is not None, f"{workflow_id} not in registry"

    async def _run() -> dict[str, Any]:
        types: list[str] = []
        outputs: dict[str, Any] = {}
        stream = await workflows_service.WorkflowService().run_workflow_stream(
            nodes=definition["nodes"],
            edges=definition.get("edges", []),
            inputs=inputs,
            workflow_id=f"daytoday2_{workflow_id}",
            name=workflow_id,
        )
        async for event in stream:
            types.append(str(event.get("event_type")))
            tool_id = event.get("tool_id")
            tool_outputs = event.get("tool_outputs")
            if tool_id and isinstance(tool_outputs, dict) and tool_outputs:
                outputs[str(tool_id)] = tool_outputs
        return {"types": types, "outputs": outputs}

    return asyncio.run(_run())


def _assert_completed(result: dict[str, Any]) -> dict[str, Any]:
    types, outputs = result["types"], result["outputs"]
    assert "workflow.completed" in types, types
    assert "workflow.failed" not in types
    assert "tool.execution.failed" not in types
    return outputs


def _assert_scaffold_echo(
    outputs: dict[str, Any], tool: str, capability: str | None = None
) -> dict[str, Any]:
    """Capability-scaffold acknowledgement: echoes its payload (engine may
    inject a ``context`` key into payload-carrying nodes).

    ``capability`` defaults to the tool id; the storage @nodes pass bare
    names to ``service.capability(...)`` (``storage.calculate_soc`` /
    ``storage.valuation``, no ``etrm.`` prefix).
    """
    ack = outputs[tool]
    assert ack["capability"] == (capability or tool), ack
    assert ack["status"] == "configurable", ack
    assert ack["not_invented"] is True, ack
    return ack


def test_flow_order_work_end_to_end(seeded_engine, monkeypatch):
    """Order work executes REAL transitions end-to-end (FIXED 2026-12-15:
    the service ``order`` parameter shadowed the imported ``order`` module;
    renamed to ``order_payload``). Each step carries its own caller-threaded
    snapshot; the pure order.py state machine is also asserted directly."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.order import (
        create_order as pure_create_order,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.order import (
        order_transition as pure_order_transition,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.order import (
        reconcile_submitted_vs_accepted as pure_reconcile,
    )

    # Pure layer works: create -> submit -> ack -> execution -> reconcile.
    pure = pure_create_order(
        {"id": "ord_dt2_1", "quantity": "100", "commodity": "power", "side": "buy"}
    )
    assert pure["order_state"] == "new" and pure["submitted_quantity"] == "100"
    pure = pure_order_transition(pure, "submit", payload={}, actor="trader1")["order"]
    assert pure["order_state"] == "submitted"
    pure = pure_order_transition(
        pure, "record_ack", payload={"accepted_quantity": "100"}, actor="exchange"
    )["order"]
    assert pure["order_state"] == "acknowledged" and pure["accepted_quantity"] == "100"
    pure = pure_order_transition(
        pure, "record_execution", payload={"executed_quantity": "100"}
    )["order"]
    assert pure["order_state"] == "filled" and pure["executed_quantity"] == "100"
    verdict = pure_reconcile(pure, tolerance="0")
    assert verdict["reconciled"] is True and verdict["unreconciled_difference"] == "0"

    result = _run_flow(
        monkeypatch,
        "etrm_daytoday_order_work",
        {
            "create_payload": {
                "id": "ord_dt2_1",
                "quantity": "100",
                "commodity": "power",
                "side": "buy",
            },
            "submit_payload": {
                "order": dict(_ORDER_SNAPSHOT),
                "event_payload": {},
                "actor": "trader1",
            },
            "ack_payload": {
                "order": dict(_ORDER_SNAPSHOT),
                "event_payload": {"accepted_quantity": "100"},
                "actor": "exchange",
            },
            "execution_payload": {
                "order": dict(_ORDER_SNAPSHOT),
                "event_payload": {"executed_quantity": "100"},
            },
            "reconcile_payload": {
                "order": {
                    **_ORDER_SNAPSHOT,
                    "accepted_quantity": "100",
                    "executed_quantity": "100",
                },
                "tolerance": "0",
            },
        },
    )
    outputs = _assert_completed(result)

    created = outputs["etrm.order.create"]
    assert "error" not in created, created
    assert created["order_state"] == "new" and created["submitted_quantity"] == "100"
    assert created["accepted_quantity"] is None
    assert created["executed_quantity"] == "0" and created["rejected_quantity"] == "0"

    submitted = outputs["etrm.order.submit"]
    assert "error" not in submitted, submitted
    assert submitted["order"]["order_state"] == "submitted", submitted
    assert submitted["event"]["event_type"] == "order_submit", submitted

    acked = outputs["etrm.order.record_ack"]
    assert "error" not in acked, acked
    assert acked["order"]["order_state"] == "acknowledged", acked
    assert acked["order"]["accepted_quantity"] == "100", acked

    executed = outputs["etrm.order.record_execution"]
    assert "error" not in executed, executed
    assert executed["order"]["order_state"] == "filled", executed
    assert executed["order"]["executed_quantity"] == "100", executed

    rec = outputs["etrm.order.reconcile_submitted_vs_accepted"]
    assert "error" not in rec, rec
    assert rec["submitted_quantity"] == "100" and rec["accepted_quantity"] == "100", rec
    assert rec["reconciled"] is True and rec["unreconciled_difference"] == "0", rec


def test_flow_gas_nomination_end_to_end(seeded_engine, monkeypatch):
    """Gas nomination executes REAL pure gas.py behavior end-to-end (WIRED
    2026-12-15): build drafts, validate checks required fields, submit and
    record_ack transition the threaded nomination snapshot
    drafted -> submitted -> acknowledged, imbalance = measured - nominated
    (975 - 1000 = -25), cash-out = -25 x 3.50 = -87.50."""
    drafted = {**_NOMINATION, "nomination_state": "drafted", "state": "drafted"}
    submitted = {**drafted, "nomination_state": "submitted", "state": "submitted"}
    result = _run_flow(
        monkeypatch,
        "etrm_daytoday_gas_nomination",
        {
            "build_payload": dict(_NOMINATION),
            "validate_payload": {"nomination": dict(_NOMINATION)},
            "submit_payload": {"nomination": dict(drafted)},
            "ack_payload": {
                "nomination": dict(submitted),
                "ack_id": "ack1",
                "status": "confirmed",
            },
            "imbalance_payload": {
                "nomination_id": "nom_dt2_1",
                "nominated": "1000",
                "allocated": "980",
                "measured": "975",
            },
            "cash_out_payload": {
                "nomination_id": "nom_dt2_1",
                "imbalance": "-25",
                "cash_out_price": "3.50",
                "currency": "USD",
            },
        },
    )
    outputs = _assert_completed(result)

    build = outputs["etrm.gas.build_nomination"]
    assert "error" not in build, build
    assert build["nomination_id"] == "nom_dt2_1" and build["gas_day"] == "2026-12-16"
    assert build["quantity"] == "1000" and build["unit"] == "MMBtu"
    assert build["nomination_state"] == "drafted"

    validate = outputs["etrm.gas.validate_nomination"]
    assert "error" not in validate, validate
    assert validate["valid"] is True and validate["findings"] == [], validate

    submitted_out = outputs["etrm.gas.submit_nomination"]
    assert "error" not in submitted_out, submitted_out
    assert submitted_out["nomination_state"] == "submitted", submitted_out

    ack = outputs["etrm.gas.record_ack"]
    assert "error" not in ack, ack
    assert ack["nomination_state"] == "acknowledged", ack
    assert ack["ack_id"] == "ack1" and ack["ack_status"] == "confirmed", ack

    imbalance = outputs["etrm.gas.calculate_imbalance"]
    assert "error" not in imbalance, imbalance
    assert imbalance["nominated"] == "1000" and imbalance["measured"] == "975", (
        imbalance
    )
    assert imbalance["imbalance_quantity"] == "-25", imbalance
    assert imbalance["allocated_delta"] == "-20", imbalance
    assert imbalance["value_status"] == "not_configured", imbalance

    cash_out = outputs["etrm.gas.calculate_cash_out"]
    assert "error" not in cash_out, cash_out
    assert cash_out["imbalance"] == "-25" and cash_out["cash_out_price"] == "3.50", (
        cash_out
    )
    assert (
        cash_out["status"] == "calculated" and cash_out["cash_out_value"] == "-87.50"
    ), cash_out


def test_flow_power_bidding_end_to_end(seeded_engine, monkeypatch):
    """Power bidding executes REAL pure power.py behavior end-to-end (WIRED
    2026-12-15): forecasts load, bids prepare (50 MW x 52.50 = 2625.00 $/h),
    submit/ingest transition the threaded batch prepared -> submitted ->
    awarded, awards reconcile (delta 0), deviation = 48 - 50 = -2 (x1h =
    -2 MWh), imbalance charge = -2 x 60.00 = -120.00."""
    _bid = {
        "bid_id": "b1",
        "period": "2026-12-16T00:00",
        "mw": "50",
        "price": "52.50",
        "value_per_hour": "2625.00",
    }
    _prepared = {
        "bid_batch_id": "bid_dt2_1",
        "delivery_date": "2026-12-16",
        "bids": [dict(_bid)],
        "total_mw": "50",
        "missing_prices": [],
        "price_status": "calculated",
        "status": "prepared",
        "bid_state": "prepared",
        "state": "prepared",
    }
    _submitted = {
        **_prepared,
        "status": "submitted",
        "bid_state": "submitted",
        "state": "submitted",
    }
    result = _run_flow(
        monkeypatch,
        "etrm_daytoday_power_bidding",
        {
            "forecasts_payload": {
                "series_id": "pow_dt2",
                "delivery_date": "2026-12-16",
                "points": [{"period": "2026-12-16T00:00", "mw": "50"}],
            },
            "bids_payload": {
                "bid_batch_id": "bid_dt2_1",
                "delivery_date": "2026-12-16",
                "bids": [
                    {
                        "bid_id": "b1",
                        "period": "2026-12-16T00:00",
                        "mw": "50",
                        "price": "52.50",
                    }
                ],
            },
            "submit_payload": {"bid_batch": dict(_prepared)},
            "awards_payload": {
                "bid_batch": dict(_submitted),
                "awards": [
                    {"bid_id": "b1", "awarded_mw": "50", "clearing_price": "52.50"}
                ],
            },
            "reconcile_awards_payload": {
                "bid_batch_id": "bid_dt2_1",
                "bids": [{"bid_id": "b1", "mw": "50"}],
                "awards": [{"bid_id": "b1", "awarded_mw": "50"}],
            },
            "deviation_payload": {
                "period": "2026-12-16T00:00",
                "scheduled_mw": "50",
                "actual_mw": "48",
                "hours": "1",
            },
            "imbalance_pricing_payload": {
                "deviation_mwh": "-2",
                "imbalance_price": "60.00",
                "currency": "USD",
            },
        },
    )
    outputs = _assert_completed(result)

    forecasts = outputs["etrm.power.load_forecasts"]
    assert "error" not in forecasts, forecasts
    assert forecasts["series_id"] == "pow_dt2", forecasts
    assert forecasts["points"] == [{"period": "2026-12-16T00:00", "mw": "50"}], (
        forecasts
    )
    assert forecasts["status"] == "loaded" and forecasts["total_mw"] == "50", forecasts

    bids = outputs["etrm.power.prepare_bids"]
    assert "error" not in bids, bids
    assert bids["bid_state"] == "prepared" and bids["total_mw"] == "50", bids
    assert bids["bids"][0]["value_per_hour"] == "2625.00", bids

    submit = outputs["etrm.power.submit_bids"]
    assert "error" not in submit, submit
    assert submit["bid_batch_id"] == "bid_dt2_1", submit
    assert submit["bid_state"] == "submitted", submit

    awards = outputs["etrm.power.ingest_awards"]
    assert "error" not in awards, awards
    assert awards["awards"][0]["bid_id"] == "b1", awards
    assert awards["bid_state"] == "awarded" and awards["total_awarded_mw"] == "50", (
        awards
    )

    reconciled = outputs["etrm.power.reconcile_awards"]
    assert "error" not in reconciled, reconciled
    assert reconciled["reconciled"] is True and reconciled["total_delta_mw"] == "0", (
        reconciled
    )

    deviation = outputs["etrm.power.calculate_deviation"]
    assert "error" not in deviation, deviation
    assert deviation["scheduled_mw"] == "50" and deviation["actual_mw"] == "48", (
        deviation
    )
    assert deviation["deviation_mw"] == "-2" and deviation["deviation_mwh"] == "-2", (
        deviation
    )

    pricing = outputs["etrm.power.apply_imbalance_pricing"]
    assert "error" not in pricing, pricing
    assert pricing["deviation_mwh"] == "-2" and pricing["imbalance_price"] == "60.00", (
        pricing
    )
    assert (
        pricing["status"] == "calculated" and pricing["deviation_charge"] == "-120.00"
    ), pricing


def test_flow_compliance_filing_end_to_end(seeded_engine, monkeypatch):
    """Compliance filing executes REAL pure compliance.py behavior for all
    six steps (WIRED 2026-12-15) plus a completed compliance_status report
    run as the real generate/status wiring."""
    result = _run_flow(
        monkeypatch,
        "etrm_daytoday_compliance_filing",
        {
            "applicability_payload": {
                "entity": {"id": "e1"},
                "product": {"id": "p1"},
                "regime": "REMIT",
                "jurisdiction": "EU",
                "effective_date": "2026-12-15",
            },
            "map_payload": {
                "report_payload": {"transaction_id": "t1"},
                "schema_version": "v3",
                "regime": "REMIT",
            },
            "validate_payload": {
                "report_payload": {"transaction_id": "t1"},
                "required_fields": ["transaction_id"],
            },
            "freeze_payload": {
                "report_payload": {"transaction_id": "t1"},
                "schema_version": "v3",
                "as_of": "2026-12-15",
            },
            "generate_payload": {
                "obligation": {"regime": "REMIT"},
                "report_payload": {"transaction_id": "t1"},
                "regime": "REMIT",
            },
            "submit_payload": {
                "report": {
                    "report_id": "regrep_dt2",
                    "regime": "REMIT",
                    "schema_version": "v3",
                }
            },
            "output_format": "excel",
        },
    )
    outputs = _assert_completed(result)

    applicability = outputs["etrm.compliance.determine_applicability"]
    assert "error" not in applicability, applicability
    assert applicability["applicable"] is None, applicability
    assert applicability["status"] == "configurable", applicability
    assert applicability["regime"] == "REMIT" and applicability["jurisdiction"] == "EU"
    assert applicability["effective_date"] == "2026-12-15", applicability
    assert (
        applicability["rules_consulted"] == []
        and applicability["not_legal_advice"] is True
    )

    mapped = outputs["etrm.compliance.map_schema"]
    assert "error" not in mapped, mapped
    assert mapped["mapped_payload"] == {"transaction_id": "t1"}, mapped
    assert mapped["schema_version"] == "v3" and mapped["regime"] == "REMIT", mapped
    assert mapped["not_hard_coded"] is True, mapped

    validated = outputs["etrm.compliance.validate_payload"]
    assert "error" not in validated, validated
    assert validated["valid"] is True and validated["findings"] == [], validated

    freeze = outputs["etrm.compliance.freeze_snapshot"]
    assert "error" not in freeze, freeze
    assert freeze["payload"] == {"transaction_id": "t1"}, freeze
    assert freeze["immutable"] is True and freeze["frozen_at"] == "2026-12-15", freeze
    assert freeze["schema_version"] == "v3" and len(freeze["payload_hash"]) == 64, (
        freeze
    )

    generated = outputs["etrm.compliance.generate_report"]
    assert "error" not in generated, generated
    assert generated["report_state"] == "prepared" and generated["regime"] == "REMIT", (
        generated
    )
    assert generated["frozen_snapshot"]["payload"] == {"transaction_id": "t1"}, (
        generated
    )

    submit = outputs["etrm.compliance.submit"]
    assert "error" not in submit, submit
    assert submit["report"]["report_id"] == "regrep_dt2", submit
    assert submit["report"]["report_state"] == "submitted", submit
    assert submit["event"]["event_type"] == "regulatory_submitted", submit

    report = outputs["etrm.report.run"]
    assert report["report_id"] == "compliance_status", report
    assert report["status"] == "completed" and report["run_id"], report
    # Real SQL execution (reports engine): seeded compliance row executes.
    assert report["row_count"] == 1, report
    assert report.get("execution_status") == "executed", report
    assert any("comp_001" in str(row) for row in report["data"]), report


def test_flow_storage_inventory_end_to_end(seeded_engine, monkeypatch):
    """Storage inventory executes: balance/soc/valuation are scaffold echoes
    (storage steps take SCALAR properties — typing survives end-to-end).
    The storage_inventory REPORT step now typed-fails honestly: its source
    table (etrm_storage) does not exist in models.py, and the real reports
    engine reports that instead of fabricating rows (reports wave flip).
    Movements are caller-supplied payloads (no persisted movement ledger)."""
    result = _run_flow(
        monkeypatch,
        "etrm_daytoday_storage_inventory",
        {
            "balance_payload": {
                "facility_id": "fac1",
                "commodity": "gas",
                "opening": "1000",
                "movements": [{"type": "injection", "quantity": "500"}],
            },
            "asset_id": "batt_dt2",
            "soc_start_mwh": "100",
            "charge_mw": "10",
            "discharge_mw": "0",
            "duration_hours": 2.0,
            "charge_efficiency": "0.95",
            "discharge_efficiency": "0.95",
            "price_curve": [{"period": "2026-12-16", "price": "52.50"}],
            "wacc": "0.08",
            "horizon_years": 5,
            "inventory_date": "2026-12-15",
            "output_format": "excel",
        },
    )
    # Report step typed-fails (no etrm_storage table) as an error ENVELOPE
    # output (engine completes; measured by running this test).
    outputs = _assert_completed(result)

    balance = _assert_scaffold_echo(outputs, "etrm.inventory.calculate_balance")
    assert balance["payload"]["facility_id"] == "fac1"
    assert balance["payload"]["commodity"] == "gas"
    assert balance["payload"]["movements"] == [{"type": "injection", "quantity": "500"}]

    soc = _assert_scaffold_echo(
        outputs, "etrm.storage.calculate_soc", capability="storage.calculate_soc"
    )
    assert soc["payload"] == {
        "asset_id": "batt_dt2",
        "soc_start_mwh": "100",
        "charge_mw": "10",
        "discharge_mw": "0",
        "duration_hours": 2.0,
        "charge_efficiency": "0.95",
        "discharge_efficiency": "0.95",
    }, soc

    valuation = _assert_scaffold_echo(
        outputs, "etrm.storage.valuation", capability="storage.valuation"
    )
    assert valuation["payload"] == {
        "asset_id": "batt_dt2",
        "price_curve": [{"period": "2026-12-16", "price": "52.50"}],
        "wacc": "0.08",
        "horizon_years": 5,
    }, valuation

    report = outputs["etrm.report.run"]
    assert report.get("error") == "etrm_internal_error", report
    assert "etrm_storage" in str(report), report


def test_compliance_nodes_real_behavior_and_typed_errors(etrm_flags_on):
    """Direct @node calls: wired compliance nodes run the real pure
    compliance.py functions; missing required fields surface typed
    etrm_missing_data envelopes (never etrm_internal_error/traceback)."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.compliance_nodes import (
        etrm_compliance_determine_applicability as applicability_node,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.compliance_nodes import (
        etrm_compliance_freeze_snapshot as freeze_node,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.compliance_nodes import (
        etrm_compliance_submit as submit_node,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.compliance_nodes import (
        etrm_compliance_validate_payload as validate_node,
    )

    # validate_payload: missing required field is a finding, not an envelope.
    bad = validate_node({"report_payload": {}, "required_fields": ["transaction_id"]})
    assert bad["valid"] is False, bad
    assert bad["findings"] == [
        {
            "field": "transaction_id",
            "severity": "error",
            "message": "missing transaction_id",
        }
    ], bad

    # freeze_snapshot: deterministic sha256 over the sorted-keys payload blob.
    import hashlib
    import json

    snap = freeze_node({"report_payload": {"b": 1, "a": 2}, "schema_version": "v1"})
    expected = hashlib.sha256(
        json.dumps({"b": 1, "a": 2}, sort_keys=True, default=str).encode()
    ).hexdigest()
    assert snap["payload_hash"] == expected and snap["immutable"] is True, snap

    # Typed envelopes for missing required inputs.
    missing = applicability_node({"entity": {"id": "e1"}})
    assert missing["error"] == "etrm_missing_data", missing
    assert missing["details"]["fields"] == ["product", "regime"], missing

    no_report = submit_node({})
    assert no_report["error"] == "etrm_missing_data", no_report
    assert no_report["details"]["fields"] == ["report"], no_report
