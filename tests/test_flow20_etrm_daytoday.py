"""FLOWVERIF expansion — ETRM first-batch day-to-day workflows (9 NEW YAMLs).

New executable YAMLs (this wave, nine files under
``common_lib/templates/workflows/executable/etrm/``), all direct-node
compositions in the E4 style (per-step payload parameters, ordering-only
``_dep`` edges, no ``workflow_ref``):

1. ``etrm_daytoday_position_pack`` — position.generate + 3 reports
2. ``etrm_daytoday_curve_refresh`` — ingest -> build -> publish -> snapshot
3. ``etrm_daytoday_mtm_run`` — freeze -> calculate_mtm -> validate -> publish
4. ``etrm_daytoday_limit_monitor`` — utilisation -> monitor_breach -> report
5. ``etrm_daytoday_credit_pfe`` — exposure -> pfe -> net_exposure -> report
6. ``etrm_daytoday_margin_call`` — required -> compare -> haircut -> call
7. ``etrm_daytoday_recon_sweep`` — run -> detect -> list -> assign_owner
8. ``etrm_daytoday_accounting_journals`` — post -> accrue -> export -> reconcile_gl
9. ``etrm_daytoday_audit_replay`` — replay -> audit_trail -> report

HONEST SCOPE: execution is verified end-to-end for 2 representatives only
(curve refresh + limit monitor, via real ``WorkflowService`` on tmp SQLite
with the observability layer faked E1/E4-style — no live dev-DB writes, no
live LLM). The other 7 are verified at loader + node-resolution level
(registry discovery, YAML parse/inline, every ``etrm.*`` type AST-resolved
against ``modules/etrm/nodes/``, every report_id present in
``ReportEngine.STANDARD_REPORTS``); full state-machine execution of all 9
was not attempted — several chains are capability() scaffolds whose
outputs are echoes, and executing them would assert little beyond the
loader checks here.

Verified 2026-12-15 (no substitutions, no dropped steps — every catalogued
node name exists): real — position.generate, marketdata ingest, curve.build,
valuation.calculate_mtm, limit utilisation/monitor, credit
exposure/net_exposure, reconciliation run/detect/list, report.run
(completed run records; ``_execute_query`` is a placeholder returning []).
Capability scaffolds echoing payload — curve.publish/snapshot,
valuation.freeze_inputs/validate/publish, credit.calculate_pfe,
all collateral.*, reconciliation.assign_owner, all accounting.*,
events.replay/audit_trail. Each YAML description states its own steps'
status. ``etrm.accounting.*`` is defined twice (accounting_nodes vs
settlement_nodes payload versions) — the accounting YAML documents this
and uses scalar period/format properties that are safe under either.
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
    "ETRM__POSITION_ENGINE": "1",
    "ETRM__MARKET_DATA": "1",
    "ETRM__CURVE_CONSTRUCTION": "1",
    "ETRM__VALUATION": "1",
    "ETRM__LIMITS": "1",
    "ETRM__CREDIT": "1",
    "ETRM__COLLATERAL": "1",
    "ETRM__RECONCILIATION": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__ACCOUNTING": "1",
    "ETRM__INVOICE": "1",
    "ETRM__EVENTS": "1",
    "ETRM__REPORTING": "1",
}

# workflow_id -> exact expected node-type chain (report.run repeats per report)
_EXPECTED_CHAINS: dict[str, list[str]] = {
    "etrm_daytoday_position_pack": [
        "etrm.position.generate",
        "etrm.report.run",
        "etrm.report.run",
        "etrm.report.run",
    ],
    "etrm_daytoday_curve_refresh": [
        "etrm.marketdata.ingest_observation",
        "etrm.curve.build",
        "etrm.curve.publish",
        "etrm.curve.snapshot",
    ],
    "etrm_daytoday_mtm_run": [
        "etrm.valuation.freeze_inputs",
        "etrm.valuation.calculate_mtm",
        "etrm.valuation.validate",
        "etrm.valuation.publish",
    ],
    "etrm_daytoday_limit_monitor": [
        "etrm.limit.calculate_utilisation",
        "etrm.limit.monitor_breach",
        "etrm.report.run",
    ],
    "etrm_daytoday_credit_pfe": [
        "etrm.credit.calculate_exposure",
        "etrm.credit.calculate_pfe",
        "etrm.credit.calculate_net_exposure",
        "etrm.report.run",
    ],
    "etrm_daytoday_margin_call": [
        "etrm.collateral.calculate_required",
        "etrm.collateral.compare_held_posted",
        "etrm.collateral.apply_haircut",
        "etrm.collateral.generate_margin_call",
    ],
    "etrm_daytoday_recon_sweep": [
        "etrm.reconciliation.run",
        "etrm.reconciliation.detect_break",
        "etrm.reconciliation.list_breaks",
        "etrm.reconciliation.assign_owner",
    ],
    "etrm_daytoday_accounting_journals": [
        "etrm.accounting.post_journal",
        "etrm.accounting.accrue",
        "etrm.accounting.export_subledger",
        "etrm.accounting.reconcile_gl",
    ],
    "etrm_daytoday_audit_replay": [
        "etrm.events.replay",
        "etrm.events.audit_trail",
        "etrm.report.run",
    ],
}

_EXPECTED_REPORT_IDS = {
    "physical_position",
    "net_open_position",
    "forecast_vs_contracted",
    "limit_utilisation",
    "credit_exposure",
    "audit_trail",
}

_CURVE_POINTS = [
    {"period": "2026-12-16", "price": "52.50"},
    {"period": "2026-12-17", "price": "53.00"},
]
_CURVE_DICT = {
    "commodity": "power",
    "currency": "USD",
    "unit": "MWh",
    "as_of": "2026-12-15",
    "source": "daytoday-test",
    "points": _CURVE_POINTS,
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

    engine = create_engine(f"sqlite:///{tmp_path}/etrm_daytoday.db")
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


# ── Loader / resolution (all 9) ──────────────────────────────────────────────


def test_all_nine_discovered_by_workflow_registry(etrm_flags_on):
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


def test_all_nine_parse_and_inline_cleanly(etrm_flags_on):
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
    assert "etrm.curve.build" in real_names  # AST scan sanity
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


# ── FLOW execution (2 representatives; observability faked E1/E4-style) ─────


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
            workflow_id=f"daytoday_{workflow_id}",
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


def test_flow_curve_refresh_end_to_end(seeded_engine, monkeypatch):
    """Curve refresh executes: real ingest + real immutable curve build are
    the end product; publish/snapshot are capability-scaffold echoes."""
    result = _run_flow(
        monkeypatch,
        "etrm_daytoday_curve_refresh",
        {
            "observation_payload": {
                "id": "obs_daytoday_1",
                "series_id": "pow_hub_dayahead",
                "value": "52.50",
                "price": "52.50",
                "unit": "MWh",
                "currency": "USD",
                "observed_at": "2026-12-15",
                "source": "daytoday-test",
            },
            "curve_payload": dict(_CURVE_DICT),
            "publish_payload": {"curve": dict(_CURVE_DICT)},
            "snapshot_payload": {"curve": dict(_CURVE_DICT)},
        },
    )
    types, outputs = result["types"], result["outputs"]
    assert "workflow.completed" in types, types
    assert "workflow.failed" not in types
    assert "tool.execution.failed" not in types

    obs = outputs["etrm.marketdata.ingest_observation"]
    assert "error" not in obs, obs
    assert (
        obs["original_value"] == "52.50" and obs["series_id"] == "pow_hub_dayahead"
    ), obs
    assert obs["quality_status"] == "unverified" and obs["corrected"] is False

    curve = outputs["etrm.curve.build"]
    assert "error" not in curve, curve
    assert curve["commodity"] == "power" and curve["curve_version"] == 1
    assert curve["immutable"] is True and curve["published"] is False
    assert curve["points"] == _CURVE_POINTS, curve["points"]
    assert curve["inputs_hash"], curve

    for tool in ("etrm.curve.publish", "etrm.curve.snapshot"):
        ack = outputs[tool]
        assert ack["capability"] == tool and ack["status"] == "configurable", ack
        assert ack["payload"]["curve"]["commodity"] == "power", ack


def test_flow_limit_monitor_end_to_end(seeded_engine, monkeypatch):
    """Limit monitor executes against a persisted tmp limit: utilisation
    1.98/exceeded, one evaluated breach, completed report run."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.limit_nodes import etrm_limit_define

    defined = etrm_limit_define(
        payload={
            "counterparty": "cp_daytoday",
            "book": "bk_daytoday",
            "limit": "5000000",
            "warn_threshold": "0.8",
        }
    )
    assert defined["persisted"] is True, defined

    result = _run_flow(
        monkeypatch,
        "etrm_daytoday_limit_monitor",
        {
            "utilisation_payload": {"exposure": "9900000", "limit": "5000000"},
            "monitor_payload": {
                "counterparty": "cp_daytoday",
                "book": "bk_daytoday",
                "exposure_after": "9900000",
            },
            "as_of_date": "2026-12-15",
            "output_format": "excel",
        },
    )
    types, outputs = result["types"], result["outputs"]
    assert "workflow.completed" in types, types
    assert "workflow.failed" not in types
    assert "tool.execution.failed" not in types

    util = outputs["etrm.limit.calculate_utilisation"]
    assert "error" not in util, util
    assert util["utilisation"] == "1.98" and util["exceeded"] is True, util
    assert util["limit"] == "5000000" and util["limit_source"] == "payload"

    monitor = outputs["etrm.limit.monitor_breach"]
    assert monitor["evaluated_count"] == 1 and monitor["breached_count"] == 1, monitor
    assert monitor["breaches"][0]["utilisation"] == "1.98"
    assert monitor["breaches"][0]["limit_id"] == defined["id"]

    report = outputs["etrm.report.run"]
    assert report["report_id"] == "limit_utilisation", report
    assert report["status"] == "completed" and report["run_id"], report
