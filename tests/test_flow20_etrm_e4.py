"""FLOWVERIF Wave-2 E4 — ``etrm_settlement_invoice_recon`` NEW composition.

New executable YAML (this wave, one file):
``common_lib/templates/workflows/executable/etrm/etrm_settlement_invoice_recon.workflow.yaml``
composing the existing ``etrm_settlement`` + ``etrm_reconciliation`` subflows
(via ``workflow_ref``) with direct ``etrm.invoice.draft/.validate/.issue`` and
``etrm.reconciliation.detect_break`` nodes. The heavy master
``etrm_e2e_pipeline`` is deliberately NOT reused. Required chain:
``etrm.settlement.calculate`` -> ``etrm.invoice.validate`` ->
``etrm.invoice.issue`` -> ``etrm.reconciliation.run`` ->
``etrm.reconciliation.detect_break`` (plus the invoice draft step the
``etrm_invoice`` subflow carries).

Modes verified (no live LLM, no live dev DB; tmp SQLite only):

* **NODE** — ``ensure_etrm_schema`` + ``ensure_etrm_seed_data`` -- seeded
  ``trd_power_swap_001`` (72000 x $50), ``stl_001`` ($3,600,000.00) and
  ``inv_001`` ($3,600,000.00, approved) drive direct @node calls:
  settlement.calculate (real), invoice draft->validate->issue (real
  ``invoice_transition``), reconciliation.run/.detect_break and
  ``etrm.dispute.open`` (scaffolds). Refusal amount mismatch is checked
  against the pure ``etrm.reconciliation`` engine functions.
* **FLOW** — the new YAML executed via real ``WorkflowService`` with only
  the observability layer faked: the ``SQLAlchemyBackend`` persistence
  backend (E1/E2 pattern) and ``Event.to_dict`` replaced with a
  cycle-safe serializer (see finding 3). Node execution is real.
* **CHAT** (no LLM) — ``flow20`` orchestrator plan (snapshot-injected)
  includes every chain node; ``UniversalSearchService`` over the snapshot
  catalog for "settle and invoice this trade" (loose) + a keyword-rich
  variant.

Findings encoded honestly (probed 2026-12-15, tmp SQLite, fake
observability backend/serializer, no live dev-DB writes, no live LLM):

1. **Settlement FLOW ``context`` kwarg leak — FIXED (FLOWVERIF sweep).**
   ``etrm.settlement.calculate`` previously merged ``**kwargs`` into
   payload and spread every non-``trade`` key into
   ``settlement.calculate()``; the workflow engine injects ``context``
   into every ``**kwargs`` node (``execution/core.py``), so in-engine
   the node returned an ``etrm_internal_error`` envelope ("unexpected
   keyword argument 'context'") while the workflow still completed.
   The wrapper now forwards only ``settlement.calculate``'s declared
   kwargs (mirroring the Wave-1 valuation allowlist) and filters
   engine/tracing keys out of the kwargs merge, so in-engine the node
   returns the real gross/net $3,600,000.00 (asserted in the FLOW pass
   case below).
2. **``etrm_invoice`` subflow cannot be ``workflow_ref``-composed.** Its
   edges reference a non-existent ``transition_invoice`` node (real node
   id is ``draft_invoice``): inlining cannot forward the ref payload to
   the draft node (probed: draft then drafts an empty invoice from the
   settlement-propagated payload) and parent edges resolve to a
   nonexistent namespaced node. The new YAML therefore uses the
   subflow's own ``etrm.invoice.draft`` node directly (documented in the
   YAML description); the other two subflows are genuine refs.
3. **Chaining the two recon scaffolds hangs stock observability
   serialization.** ``etrm.reconciliation.run``/``.detect_break`` echo
   their payload including the engine-injected ``context`` object, whose
   ``workflow_state`` contains the other scaffold's output;
   ``Event.to_dict``'s ``_safe_serialize`` recurses that cycle
   (branching explosion, faulthandler-probed in the worker thread) and
   the full-YAML run never completes. Recon+detect alone complete (small
   state). The FLOW tests therefore patch only ``Event.to_dict`` with a
   cycle-safe serializer (observability layer, like the E1/E2 backend
   fake) — tool/node execution is untouched.
4. **FLIPPED (FLOWVERIF solids #3/#5).** Previously: no amount gate, and
   recon/dispute nodes were ``capability()`` scaffold echoes. Now:
   ``invoice.validate``/``.issue`` block (typed ``EtrmValidationError``)
   when the invoice carries a settlement amount that mismatches its total
   (gate inactive when no settlement amount is carried — the FLOW refusal
   case here); ``etrm.reconciliation.run``/``detect_break`` compute real
   open append-only breaks (``amount_difference`` $100,000.00 mismatch,
   ``breaks=[]`` pass) and persist them to ``etrm_reconciliation_break``;
   ``etrm.dispute.open`` returns a structured dispute linked to the break.
   Still no payment hold: ``paid`` stays False on issue.
5. CHAT search: the task query "settle and invoice this trade" ranks
   ``etrm.reconciliation.level_contract_settlement_vs_invoice`` #2 but
   no ``etrm.settlement.calculate``/``etrm.invoice.*`` chain node in
   top-10 (snapshot probed 2026-12-15) — encoded as xfail; the
   keyword-rich variant surfaces settlement.calculate / invoice.issue /
   invoice.validate in top-10.
"""

from __future__ import annotations

import asyncio
import dataclasses
import json
from datetime import datetime
from enum import Enum
from typing import Any

import pytest
from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmInvoice, EtrmSettlement, EtrmTrade
from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema, ensure_etrm_seed_data
from sqlmodel import Session, create_engine

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__SEED": "1",
    "ETRM__REFERENCE_DATA": "1",
    "ETRM__SETTLEMENT": "1",
    "ETRM__INVOICE": "1",
    "ETRM__RECONCILIATION": "1",
    "ETRM__COMPLIANCE": "1",
}

_TRADE_ID = "trd_power_swap_001"
_SETTLEMENT_ID = "stl_001"
_INVOICE_ID = "inv_001"
_EXPECTED_NET = "3600000.00"  # 72000 x $50.00, seeded stl_001 / inv_001
_MISMATCH_TOTAL = "3500000.00"
_LEVEL = "contract_settlement_vs_invoice"
_KEYS = ["settlement_id", "invoice_id"]


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def seeded_engine(tmp_path, etrm_flags_on):
    """Tmp SQLite only — never the live dev DB."""
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_e4.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    created = ensure_etrm_seed_data(engine)
    assert "reference_data" in created and "synthetic_scenario" in created
    return engine


def _seeded_trade(engine) -> dict[str, Any]:
    """Settlement-shaped trade dict built from the seeded DB row."""
    with Session(engine) as session:
        trade = session.get(EtrmTrade, _TRADE_ID)
        assert trade is not None, "seeded trd_power_swap_001 missing"
        row = trade.model_dump(mode="json")
    return {
        "id": row["id"],
        "quantity": row.get("quantity_canonical") or row.get("quantity_original"),
        "price": row.get("price_original"),
        "currency": row.get("currency"),
    }


def _seeded_invoice(
    engine, *, state: str = "draft", total: str | None = None
) -> dict[str, Any]:
    """Invoice-transition-shaped dict from the seeded inv_001 row."""
    with Session(engine) as session:
        inv = session.get(EtrmInvoice, _INVOICE_ID)
        assert inv is not None, "seeded inv_001 missing"
        row = inv.model_dump(mode="json")
    return {
        "id": row["id"],
        "invoice_state": state,
        "total": total if total is not None else row.get("total"),
        "currency": row.get("currency"),
        "paid": False,
    }


def _recon_records(
    amount_right: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    left = [
        {
            "settlement_id": _SETTLEMENT_ID,
            "invoice_id": _INVOICE_ID,
            "amount": _EXPECTED_NET,
        }
    ]
    right = [
        {
            "settlement_id": _SETTLEMENT_ID,
            "invoice_id": _INVOICE_ID,
            "amount": amount_right,
        }
    ]
    return left, right


def _flow_inputs(invoice_total: str) -> dict[str, Any]:
    left, right = _recon_records(invoice_total)
    recon = {
        "level": _LEVEL,
        "settlement_id": _SETTLEMENT_ID,
        "invoice_id": _INVOICE_ID,
        "left": left,
        "right": right,
    }
    return {
        "settlement_payload": {
            "trade": {
                "id": _TRADE_ID,
                "quantity": "72000",
                "price": "50.00",
                "currency": "USD",
            }
        },
        "invoice_payload": {
            "invoice": {
                "id": _INVOICE_ID,
                "invoice_state": "draft",
                "total": invoice_total,
                "currency": "USD",
                "paid": False,
            }
        },
        "reconciliation_payload": dict(recon),
        "detect_break_payload": {
            **recon,
            "left": dict(left[0]),
            "right": dict(right[0]),
        },
    }


# ── NODE mode ────────────────────────────────────────────────────────────────


def test_node_settlement_calculate_from_seed(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.settlement_nodes import etrm_settlement_calculate

    with Session(seeded_engine) as session:
        settlement_row = session.get(EtrmSettlement, _SETTLEMENT_ID)
        invoice_row = session.get(EtrmInvoice, _INVOICE_ID)
        assert settlement_row is not None and invoice_row is not None
        assert settlement_row.net_amount == _EXPECTED_NET
        assert invoice_row.total == _EXPECTED_NET
        assert invoice_row.invoice_state == "approved"

    trade = _seeded_trade(seeded_engine)
    assert trade == {
        "id": _TRADE_ID,
        "quantity": "72000",
        "price": "50.00",
        "currency": "USD",
    }

    result = etrm_settlement_calculate(payload={"trade": trade})
    assert str(result["gross_amount"]) == _EXPECTED_NET, result  # Decimal in-process
    assert str(result["net_amount"]) == _EXPECTED_NET, result
    assert result["currency"] == "USD"
    assert result["lineage"] == [_TRADE_ID]
    assert result["immutable_original"] is True
    assert result["kind"] == "financial_settlement"


def test_node_invoice_draft_validate_issue_from_seed(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.invoice_nodes import (
        etrm_invoice_draft,
        etrm_invoice_issue,
        etrm_invoice_validate,
    )

    draft = etrm_invoice_draft(payload={"invoice": _seeded_invoice(seeded_engine)})
    assert draft["invoice"]["id"] == _INVOICE_ID
    assert draft["invoice"]["invoice_state"] == "draft"
    assert draft["erp_event"] is None

    validated = etrm_invoice_validate(payload={"invoice": draft["invoice"]})
    assert validated["invoice"]["invoice_state"] == "validated"
    assert validated["invoice"]["total"] == _EXPECTED_NET

    issued = etrm_invoice_issue(payload={"invoice": validated["invoice"]})
    assert issued["invoice"]["invoice_state"] == "issued"
    assert issued["invoice"]["paid"] is False  # issued != paid; no payment recorded
    assert issued["erp_event"]["type"] == "invoice_issue"
    assert issued["erp_event"]["invoice_id"] == _INVOICE_ID
    assert issued["erp_event"]["amount"] == _EXPECTED_NET
    assert [e["event_type"] for e in issued["invoice"]["events"]] == [
        "invoice_draft",
        "invoice_validate",
        "invoice_issue",
    ]


def test_node_recon_and_dispute_nodes_are_scaffold_echoes_finding(
    seeded_engine, monkeypatch
):
    """FLIPPED (FLOWVERIF solids #3): run/detect_break/dispute.open are real.

    ``run``/``detect_break`` wire the pure reconciliation engine (mismatch
    -> open break persisted to ``etrm_reconciliation_break``); ``dispute.open``
    persists a dispute row to ``etrm_dispute`` linked to the break
    (FLOWVERIF peripherals added that table).
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reconciliation_nodes import (
        etrm_dispute_open,
        etrm_reconciliation_detect_break,
        etrm_reconciliation_run,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository

    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: seeded_engine)

    left, right = _recon_records(_MISMATCH_TOTAL)
    payload = {"level": _LEVEL, "left": left, "right": right}

    run = etrm_reconciliation_run(payload=payload)
    assert run["matched"] == 0 and len(run["breaks"]) == 1, run
    assert run["breaks"][0]["amount_difference"] == "100000.00"
    assert run["persisted_break_ids"] == [run["breaks"][0]["id"]]

    detect = etrm_reconciliation_detect_break(
        payload={"level": _LEVEL, "left": left[0], "right": right[0]}
    )
    assert detect["matched"] is False and detect["break"] is not None, detect
    assert detect["break"]["amount_difference"] == "100000.00"

    dispute = etrm_dispute_open(
        payload={
            "invoice_id": _INVOICE_ID,
            "kind": "invoice",
            "reason": "E4 refusal",
            "break": run["breaks"][0],
        }
    )
    assert dispute["status"] == "open", dispute
    assert dispute["linked_break_id"] == run["breaks"][0]["id"]
    assert dispute["invoice_id"] == _INVOICE_ID
    assert dispute["persisted"] is True  # etrm_dispute table (FLOWVERIF peripherals)


def test_node_refusal_amount_mismatch_real_break_in_pure_recon_engine(seeded_engine):
    """Refusal (real path, pure engine below the scaffold nodes): mismatched
    invoice vs settlement -> open append-only break; matched -> breaks=[].

    Also encodes finding 4 as flipped by solids #5: the amount gate only
    engages when the invoice carries a settlement amount (asserted below);
    without one the mismatched invoice still validates and issues."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.invoice import invoice_transition
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reconciliation import detect_break, run

    left, right = _recon_records(_EXPECTED_NET)
    passed = run(left, right, level=_LEVEL, keys=_KEYS)
    assert passed["matched"] == 1 and passed["breaks"] == [], passed
    assert detect_break(left[0], right[0], level=_LEVEL, keys=_KEYS) == {
        "break": None,
        "matched": True,
        "level": _LEVEL,
    }

    left, right = _recon_records(_MISMATCH_TOTAL)
    refused = run(left, right, level=_LEVEL, keys=_KEYS)
    assert refused["matched"] == 0, refused
    assert len(refused["breaks"]) == 1
    brk = refused["breaks"][0]
    assert brk["level"] == _LEVEL
    assert brk["amount_difference"] == "100000.00", brk
    assert brk["resolution_state"] == "open"
    assert brk["append_only"] is True
    assert str(brk["id"]).startswith("recbrk_")

    # No settlement amount carried -> gate inactive: mismatch still issues.
    invoice = _seeded_invoice(seeded_engine, total=_MISMATCH_TOTAL)
    validated = invoice_transition(invoice=invoice, verb="validate")
    issued = invoice_transition(invoice=validated["invoice"], verb="issue")
    assert issued["invoice"]["invoice_state"] == "issued"
    assert issued["invoice"]["total"] == _MISMATCH_TOTAL
    assert issued["invoice"]["paid"] is False  # no payment hold exists either
    assert issued["erp_event"]["amount"] == _MISMATCH_TOTAL

    # FLIPPED (solids #5): with a settlement amount carried, validate blocks.
    from common_lib.modules.app_builder.usecases.apps.etrm.core.errors import EtrmValidationError

    gated = _seeded_invoice(seeded_engine, total=_MISMATCH_TOTAL)
    gated["settlement_amount"] = _EXPECTED_NET
    with pytest.raises(EtrmValidationError):
        invoice_transition(invoice=gated, verb="validate")
    gated_ok = _seeded_invoice(seeded_engine)
    gated_ok["settlement_amount"] = _EXPECTED_NET
    ok = invoice_transition(invoice=gated_ok, verb="validate")
    assert ok["invoice"]["invoice_state"] == "validated"


# ── FLOW mode (real WorkflowService; observability layer faked) ─────────────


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
    """Cycle-safe stand-in for Event._safe_serialize (finding 3)."""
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
    if isinstance(obj, Enum):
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

    Node/tool execution is real. The stock ``_safe_serialize`` hangs on the
    recon scaffold's echoed ``context`` cycle in a rich workflow state
    (finding 3, faulthandler-probed); this cycle-safe replacement preserves
    every event field tool_outputs assertions need.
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


def _run_e4_flow(
    monkeypatch, inputs: dict[str, Any], workflow_id: str
) -> dict[str, Any]:
    """Execute the new YAML via real WorkflowService; summarise outputs by tool."""
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    workflows_service = _patch_observability(monkeypatch)
    definition = WorkflowRegistry().get_workflow("etrm_settlement_invoice_recon")
    assert definition is not None, "etrm_settlement_invoice_recon not in registry"

    async def _run() -> dict[str, Any]:
        types: list[str] = []
        outputs: dict[str, Any] = {}
        stream = await workflows_service.WorkflowService().run_workflow_stream(
            nodes=definition["nodes"],
            edges=definition.get("edges", []),
            inputs=inputs,
            workflow_id=workflow_id,
            name="etrm_settlement_invoice_recon",
        )
        async for event in stream:
            types.append(str(event.get("event_type")))
            tool_id = event.get("tool_id")
            tool_outputs = event.get("tool_outputs")
            if tool_id and isinstance(tool_outputs, dict) and tool_outputs:
                outputs[str(tool_id)] = tool_outputs
        return {"types": types, "outputs": outputs}

    return asyncio.run(_run())


def test_flow_yaml_discovered_with_required_chain_shape(etrm_flags_on):
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )
    from common_lib.modules.workflows.subflows.executor import inline_workflow_refs

    definition = WorkflowRegistry().get_workflow("etrm_settlement_invoice_recon")
    assert definition is not None, "etrm_settlement_invoice_recon not discovered"
    assert definition["category"] == "ETRM"
    assert definition["executable"] is True

    node_types = [n.get("type") for n in definition["nodes"]]
    assert node_types.count("workflow_ref") == 2
    refs = {
        n["properties"]["workflow_ref_id"]
        for n in definition["nodes"]
        if n.get("type") == "workflow_ref"
    }
    assert refs == {"etrm_settlement", "etrm_reconciliation"}
    direct = [t for t in node_types if t and t.startswith("etrm.")]
    assert direct == [
        "etrm.invoice.draft",
        "etrm.invoice.validate",
        "etrm.invoice.issue",
        "etrm.reconciliation.detect_break",
    ]

    inlined = inline_workflow_refs(definition)
    inlined_types = {n.get("type") for n in inlined["nodes"]}
    assert {
        "etrm.settlement.calculate",
        "etrm.invoice.draft",
        "etrm.invoice.validate",
        "etrm.invoice.issue",
        "etrm.reconciliation.run",
        "etrm.reconciliation.detect_break",
    } <= inlined_types

    edge_pairs = [(e.get("from"), e.get("to")) for e in definition.get("edges", [])]
    assert edge_pairs == [
        ("settlement", "draft_invoice"),
        ("draft_invoice", "validate_invoice"),
        ("validate_invoice", "issue_invoice"),
        ("issue_invoice", "reconciliation"),
        ("reconciliation", "detect_break"),
    ]
    assert set(definition["parameters"]) >= {
        "settlement_payload",
        "invoice_payload",
        "reconciliation_payload",
        "detect_break_payload",
    }


def test_flow_pass_case_issued_invoice_and_recon_scaffolds(seeded_engine, monkeypatch):
    """Pass case: draft->validated->issued (real), recon scaffolds echo the
    matched records, settlement calculate returns its real $3,600,000.00
    result in-engine (finding 1 fixed). Break list for the pass case is
    empty at the pure-engine level (NODE test)."""
    result = _run_e4_flow(monkeypatch, _flow_inputs(_EXPECTED_NET), "e4_flow_pass")
    types, outputs = result["types"], result["outputs"]

    assert "workflow.completed" in types, types
    assert "workflow.failed" not in types
    assert "tool.execution.failed" not in types

    # Finding 1 FIXED: no context leak — real settlement result in-engine.
    settlement = outputs["etrm.settlement.calculate"]
    assert "error" not in settlement, settlement
    assert settlement["gross_amount"] == _EXPECTED_NET, settlement
    assert settlement["net_amount"] == _EXPECTED_NET, settlement
    assert settlement["currency"] == "USD"
    assert settlement["lineage"] == [_TRADE_ID]
    assert settlement["immutable_original"] is True
    assert settlement["kind"] == "financial_settlement"

    # Invoice chain is real and propagates validated -> issued.
    assert outputs["etrm.invoice.draft"]["invoice"]["invoice_state"] == "draft"
    assert outputs["etrm.invoice.draft"]["invoice"]["id"] == _INVOICE_ID
    validated = outputs["etrm.invoice.validate"]["invoice"]
    assert validated["invoice_state"] == "validated"
    issued = outputs["etrm.invoice.issue"]
    assert issued["invoice"]["invoice_state"] == "issued"
    assert issued["invoice"]["total"] == _EXPECTED_NET
    assert issued["invoice"]["paid"] is False
    assert issued["erp_event"]["type"] == "invoice_issue"
    assert issued["erp_event"]["amount"] == _EXPECTED_NET

    # FLIPPED (solids #3): recon nodes are real — matched case, no breaks.
    run_out = outputs["etrm.reconciliation.run"]
    assert run_out["level"] == _LEVEL and run_out["matched"] == 1, run_out
    assert run_out["breaks"] == [] and run_out["persisted_break_ids"] == []
    detect_out = outputs["etrm.reconciliation.detect_break"]
    assert detect_out["matched"] is True and detect_out["break"] is None, detect_out


def test_flow_refusal_amount_mismatch_issues_anyway_finding(seeded_engine, monkeypatch):
    """Refusal FLOW: mismatched invoice total still issues (no settlement
    amount carried -> gate inactive; no payment hold); recon is now REAL
    (solids #3): the mismatch produces an open break, persisted to the tmp
    engine patched in below."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository

    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: seeded_engine)
    result = _run_e4_flow(monkeypatch, _flow_inputs(_MISMATCH_TOTAL), "e4_flow_refusal")
    types, outputs = result["types"], result["outputs"]
    assert "workflow.completed" in types, types
    assert "workflow.failed" not in types

    issued = outputs["etrm.invoice.issue"]
    assert issued["invoice"]["invoice_state"] == "issued", issued
    assert issued["invoice"]["total"] == _MISMATCH_TOTAL
    assert issued["invoice"]["paid"] is False
    assert issued["erp_event"]["amount"] == _MISMATCH_TOTAL

    # FLIPPED (solids #3): real break for the mismatch, persisted in-engine.
    run = outputs["etrm.reconciliation.run"]
    assert run["matched"] == 0 and len(run["breaks"]) == 1, run
    assert run["breaks"][0]["amount_difference"] == "100000.00"
    assert run["breaks"][0]["level"] == _LEVEL
    assert run["persisted_break_ids"] == [run["breaks"][0]["id"]], run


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
        workflow_provider=list,
        kb_provider=lambda q, k: [],
        kg_provider=lambda q, k: [],
        skill_provider=list,
        prompt_provider=list,
        pipeline_provider=list,
        pm_ticket_filer=lambda capability, description: None,
    )
    result = service.search(query, limit=limit, file_gap_ticket=False)
    assert result["sources_status"]["nodes"] == "ok"
    json.dumps([c.get("id") for c in result["candidates"]])  # serialisable ids
    return [c.get("id") for c in result["candidates"]]


def test_chat_flow20_plan_includes_e4_chain_nodes(snapshot_nodes):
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
    for tool in (
        "etrm.settlement.calculate",
        "etrm.invoice.draft",
        "etrm.invoice.validate",
        "etrm.invoice.issue",
        "etrm.reconciliation.run",
        "etrm.reconciliation.detect_break",
        "etrm.dispute.open",
    ):
        assert tool in tools, tool


def test_chat_search_task_query_surfaces_etrm_recon_level_loose(snapshot_nodes):
    """Loose task-query evidence (probed): 'settle and invoice this trade'
    ranks etrm.reconciliation.level_contract_settlement_vs_invoice #2."""
    ids = _universal_search(snapshot_nodes, "settle and invoice this trade")
    assert "etrm.reconciliation.level_contract_settlement_vs_invoice" in ids[:3], ids


def test_chat_search_keyword_query_surfaces_chain_nodes(snapshot_nodes):
    ids = _universal_search(
        snapshot_nodes,
        "etrm settlement calculate invoice validate issue reconciliation",
    )
    for tool in (
        "etrm.settlement.calculate",
        "etrm.invoice.issue",
        "etrm.invoice.validate",
    ):
        assert tool in ids[:10], (tool, ids)


@pytest.mark.xfail(
    reason=(
        "FINDING (probed 2026-12-15, snapshot 27,243): the natural task query "
        "'settle and invoice this trade' ranks no etrm.settlement.calculate / "
        "etrm.invoice.* chain node in top-10 (top etrm hit is "
        "etrm.reconciliation.level_contract_settlement_vs_invoice at #2). "
        "The keyword-rich variant surfaces the chain nodes (see passing "
        "test above) and flow20 plan resolution includes every chain node — "
        "search wording sensitivity, not catalog absence."
    ),
    strict=False,
)
def test_chat_search_task_query_finds_chain_nodes(snapshot_nodes):
    ids = _universal_search(snapshot_nodes, "settle and invoice this trade")
    assert "etrm.settlement.calculate" in ids[:10], ids
    assert "etrm.invoice.issue" in ids[:10], ids
