"""FLOWVERIF Wave-0 Pilot E1 — ``etrm_power_swap_stagepack`` triple-run.

Modes verified (no live LLM, no live dev DB):

* **NODE** — throwaway SQLite engine -> ``ensure_etrm_schema`` +
  ``ensure_etrm_seed_data`` -> real ``@node`` callables
  ``etrm.trade.capture`` -> ``etrm.contract.match_confirmation`` ->
  ``etrm.trade.record_event`` with the seeded ``trd_power_swap_001`` trade.
* **FLOW** — real ``StageRunService`` pack ``etrm`` walk
  (capture -> matching -> lifecycle checkpoints) with *only* persistence
  faked (in-memory run/review storage following
  ``workflows/tests/test_stage_runtime.py``, a no-op observability
  ``SQLAlchemyBackend``, a stub ``_chat`` so no LLM turn happens, and a
  stub RBAC role check). Subflow/node execution is real. A direct
  subflow-chain test (real ``WorkflowService``, correct payload shapes)
  isolates node/subflow correctness from stage-pack propagation.
* **CHAT** (no LLM) — ``flow20`` orchestrator resolution and
  ``UniversalSearchService`` keyword search, driven deterministically
  from the committed node snapshot (``load_snapshot_nodes()``, a pure
  file read: no DB-first discovery, no AST rescan, no DB persist).

Live probe 2026-12-15 (reported, not encoded as live tests): the dev-DB
catalog (29,709 ``node_definitions`` rows, 476 ``etrm.*`` by
``display_name``/``module_path``) serves ``etrm.trade.capture`` through
both production paths — ``plan_orchestrator(flow20)`` resolved it among
588 tools (476 etrm) and production ``universal_search`` ranked it #2
(score 20, 29,688 nodes scanned). DB-first discovery has **no** fallback
for a populated-but-stale DB: snapshot/AST paths run only when the DB is
empty/unavailable (see ``nodes_registry.discover_nodes`` docstring), so
these tests deliberately inject the snapshot instead of calling the
DB-backed default provider (which could trigger a background snapshot
persist on an empty DB).

Cross-module imports (workflows/cli/orchestration) are deliberate: this
pilot exercises those production entrypoints directly — no integration
port exposes ``StageRunService`` or the orchestrator plan APIs — so the
cross-module guard reports them in the *test* tier only (shipped=0).

Stage-pack propagation (fixed in the generic stage runtime): ``_run_subflow``
harvests the subflow's real node/sentinel outputs into the stage result,
``_advance`` applies the declared ``stage.outputs`` mapping into the run
context (``context.trade``), and ``{{payload}}``-templating subflows
receive the accumulated inputs/context mapping as their ``payload``
fallback. The pack still declares no confirmation input for matching and
no lifecycle fields on the lifecycle stage, so the walk below supplies
the lifecycle fields as run inputs and asserts the matching node's real
outcome (material mismatch against the missing confirmation, with the
captured trade's fields present) rather than a vacuous ``match``.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

import pytest
from sqlmodel import Session, create_engine

from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmProduct, EtrmTrade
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
}

_SEEDED_TRADE_ID = "trd_power_swap_001"

# Capture-shaped payload mirroring the seeded row (seed DB field names ->
# MIN_TRADE_FIELDS names: product_id->product, quantity_canonical->quantity,
# price_original->price, location->delivery_location, payload.trade_type).
_TRADE_PAYLOAD: dict[str, Any] = {
    "id": "trd_power_swap_001",
    "commodity": "power",
    "product": "prod_power_da",
    "contract_type": "ctr_master_efet",
    "trade_type": "fixed_price_swap",
    "buyer": "ent_etrm_trader",
    "seller": "ent_counterparty",
    "book": "bk_power",
    "legal_entity": "ent_etrm_trader",
    "counterparty": "ent_counterparty",
    "trade_date": "2026-11-10T00:00:00+00:00",
    "delivery_start": "2026-11-15T00:00:00+00:00",
    "delivery_end": "2026-12-15T00:00:00+00:00",
    "delivery_location": "ERCOT_HOUSTON",
    "quantity": "72000",
    "unit": "MWh",
    "price": "50.00",
    "currency": "USD",
    "price_formula": "fixed",
    "settlement_type": "financial",
    "physical_or_financial": "financial",
    "trade_state": "active",
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def seeded_engine(tmp_path, etrm_flags_on):
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_e1_pilot.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    created = ensure_etrm_seed_data(engine)
    assert "reference_data" in created and "synthetic_scenario" in created
    return engine


def _seeded_capture_payload(engine) -> dict[str, Any]:
    """Build the capture payload from the seeded DB row (field mapping above)."""
    with Session(engine) as session:
        trade = session.get(EtrmTrade, _SEEDED_TRADE_ID)
        assert trade is not None, "seeded trd_power_swap_001 missing"
        product = session.get(EtrmProduct, trade.product_id)
        assert product is not None, "seeded product for the trade missing"
        row = trade.model_dump(mode="json")
    payload = {
        "id": row["id"],
        "commodity": row["commodity"],
        "product": row["product_id"],
        "contract_type": row.get("contract_id"),
        "trade_type": (row.get("payload") or {}).get("trade_type"),
        "buyer": row.get("buyer_id"),
        "seller": row.get("seller_id"),
        "book": row.get("book_id"),
        "legal_entity": row.get("legal_entity_id"),
        "counterparty": row.get("counterparty_id"),
        "trade_date": row.get("trade_date"),
        "delivery_start": row.get("delivery_start"),
        "delivery_end": row.get("delivery_end"),
        "delivery_location": row.get("location"),
        "quantity": row.get("quantity_canonical") or row.get("quantity_original"),
        "unit": row.get("unit_canonical") or row.get("unit_original"),
        "price": row.get("price_original"),
        "currency": row.get("currency"),
        "price_formula": row.get("price_formula"),
        "settlement_type": "financial",
        "physical_or_financial": row.get("physical_or_financial"),
        "trade_state": row.get("trade_state"),
    }
    return payload


# ── NODE mode ────────────────────────────────────────────────────────────────


def test_node_capture_match_and_record_event_from_seed(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.contract_nodes import (
        etrm_contract_match_confirmation,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.trade_nodes import (
        etrm_trade_capture,
        etrm_trade_record_event,
    )

    payload = _seeded_capture_payload(seeded_engine)
    # The DB-derived payload is the seed scenario the FLOW beacon uses.
    assert payload["id"] == _TRADE_PAYLOAD["id"]
    assert payload["quantity"] == _TRADE_PAYLOAD["quantity"]
    assert payload["price"] == _TRADE_PAYLOAD["price"]
    assert payload["product"] == "prod_power_da"

    captured = etrm_trade_capture(payload=payload)
    assert captured["trade"]["id"] == _SEEDED_TRADE_ID
    assert captured["trade"]["unit_canonical"] == "MWh"
    assert captured["trade_state"] == "active"
    assert captured["validation"]["valid"] is True, captured["validation"]

    trade = captured["trade"]
    matched = etrm_contract_match_confirmation(
        payload={"trade": trade, "confirmation": dict(trade)}
    )
    assert matched == {"result": "match", "mismatches": [], "tolerances_used": {}}

    # Negative control: matching is not vacuous — a price break is material.
    broken = dict(trade)
    broken["price"] = "51.00"
    mismatch = etrm_contract_match_confirmation(payload={"trade": trade, "confirmation": broken})
    assert mismatch["result"] == "material_mismatch"
    assert [m["field"] for m in mismatch["mismatches"]] == ["price"]

    event = etrm_trade_record_event(
        payload={
            "trade_id": _SEEDED_TRADE_ID,
            "event_type": "TradeCaptured",
            "actor": "trader_001",
            "reason": "E1 pilot capture",
            "event_payload": {"method": "pilot"},
        }
    )
    assert event["event_type"] == "TradeCaptured"
    assert event["object_id"] == _SEEDED_TRADE_ID
    assert event["object_type"] == "trade"
    assert str(event["event_id"]).startswith("evt_")


# ── FLOW mode ────────────────────────────────────────────────────────────────


class _NoopObservabilityBackend:
    """Persistence-only fake: drops observability events instead of DB rows."""

    def __init__(self, engine=None):
        pass

    def emit(self, event):
        pass

    def flush(self):
        pass

    def close(self):
        pass


def _patch_observability_backend(monkeypatch):
    """Fake only the observability persistence backend (node execution is real)."""
    import common_lib.modules.workflows.service as workflows_service

    monkeypatch.setattr(workflows_service, "SQLAlchemyBackend", _NoopObservabilityBackend)
    return workflows_service


def _stage_service(monkeypatch):
    """StageRunService with faked persistence/chat/RBAC only (real subflows)."""
    from common_lib.modules.workflows.stage_runtime.service import StageRunService

    _patch_observability_backend(monkeypatch)

    svc = StageRunService()
    runs: dict[str, dict[str, Any]] = {}
    reviews: list[dict[str, Any]] = []

    monkeypatch.setattr(
        StageRunService, "_save", lambda self, record: runs.update({record["run_id"]: dict(record)})
    )
    monkeypatch.setattr(StageRunService, "_load", lambda self, run_id: dict(runs[run_id]))
    monkeypatch.setattr(StageRunService, "_list_records", lambda self: list(runs.values()))

    def _save_review(self, run_id, stage_id, decision, actor, comment):
        reviews.append(
            {"run_id": run_id, "stage_id": stage_id, "decision": decision, "actor": actor}
        )

    monkeypatch.setattr(StageRunService, "_save_review", _save_review)
    monkeypatch.setattr(
        StageRunService,
        "_reviews",
        lambda self, run_id: [r for r in reviews if r["run_id"] == run_id],
    )
    # No LLM turn in the pilot: the stage agent brief is stubbed, the
    # deterministic subflow result on the stage record is untouched.
    monkeypatch.setattr(
        StageRunService,
        "_chat",
        staticmethod(lambda messages, model: {"text": "stub brief", "error": None}),
    )
    monkeypatch.setattr(
        StageRunService, "_actor_has_role", lambda self, actor, role, **kwargs: True
    )
    return svc, reviews


_WALK_CACHE: dict[str, Any] = {}


def _walk_etrm_pack(monkeypatch):
    """Run the real pack once per process; cache the plain-data snapshot."""
    if "final" in _WALK_CACHE:
        return _WALK_CACHE["final"], _WALK_CACHE["reviews"]
    svc, reviews = _stage_service(monkeypatch)

    # Lifecycle fields the pack does not declare per-stage are supplied as
    # run inputs; the payload fallback carries them into the lifecycle
    # subflow's ``{{payload}}`` (explicit stage inputs still win).
    run = svc.start(
        "etrm",
        {
            "payload": dict(_TRADE_PAYLOAD),
            "trade_id": _SEEDED_TRADE_ID,
            "event_type": "TradeCaptured",
            "actor": "trader_001",
            "reason": "E1 pilot lifecycle",
            "event_payload": {"method": "pilot"},
        },
    )
    assert run["run"]["status"] == "awaiting_review"
    assert run["run"]["current_stage"] == "capture"

    for stage_id in ("capture", "matching", "lifecycle"):
        run = svc.decide(run["run"]["id"], stage_id, "approved", "Reviewer", "ok")

    _WALK_CACHE["final"] = run
    _WALK_CACHE["reviews"] = list(reviews)
    return run, list(reviews)


def test_flow_stage_pack_real_walk_completes_checkpoints(etrm_flags_on, monkeypatch):
    final, reviews = _walk_etrm_pack(monkeypatch)

    assert final["run"]["pack"] == "etrm"
    assert final["run"]["status"] == "completed"
    assert [r["stage_id"] for r in reviews] == ["capture", "matching", "lifecycle"]
    assert all(r["decision"] == "approved" for r in reviews)

    by_id = {s["id"]: s for s in final["stages"]}
    for stage_id in ("capture", "matching", "lifecycle"):
        assert by_id[stage_id]["status"] == "done"
        result = by_id[stage_id]["result"] or {}
        assert result["status"] == "completed", (stage_id, result)
        assert result["error"] is None


def test_flow_direct_subflows_produce_real_node_results(etrm_flags_on, monkeypatch):
    """Subflows fed their declared ``payload`` shape produce real results.

    This is the FLOW evidence fallback for the pack-propagation blocker:
    the same nodes, reached through the real WorkflowService graph
    execution (sentinel input/output nodes stripped exactly as
    ``StageRunService._run_subflow`` strips them), with only the
    observability persistence backend faked.
    """
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    workflows_service = _patch_observability_backend(monkeypatch)
    WorkflowService = workflows_service.WorkflowService

    async def _run(subflow: str, inputs: dict[str, Any]) -> list[dict[str, Any]]:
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
        events: list[dict[str, Any]] = []
        stream = await WorkflowService().run_workflow_stream(
            nodes=nodes,
            edges=edges,
            inputs=inputs,
            workflow_id=f"e1_pilot_{subflow}",
            name=subflow,
        )
        async for event in stream:
            events.append(event)
        return events

    def _tool_outputs(subflow: str, inputs: dict[str, Any]) -> dict[str, Any]:
        events = asyncio.run(_run(subflow, inputs))
        types = [e.get("event_type") for e in events]
        assert "workflow.completed" in types, (subflow, types)
        assert "workflow.failed" not in types, (subflow, events)
        outputs = [
            e["tool_outputs"]
            for e in events
            if isinstance(e.get("tool_outputs"), dict) and e["tool_outputs"]
        ]
        assert outputs, (subflow, "no tool_outputs in events")
        return outputs[-1]

    captured = _tool_outputs("etrm_trade_capture", {"payload": dict(_TRADE_PAYLOAD)})
    assert captured["trade"]["id"] == _SEEDED_TRADE_ID
    assert captured["validation"]["valid"] is True

    matched = _tool_outputs(
        "etrm_confirmation_matching",
        {"payload": {"trade": captured["trade"], "confirmation": dict(captured["trade"])}},
    )
    assert matched["result"] == "match"
    assert matched["mismatches"] == []

    event = _tool_outputs(
        "etrm_trade_lifecycle",
        {
            "payload": {
                "trade_id": _SEEDED_TRADE_ID,
                "event_type": "TradeCaptured",
                "actor": "trader_001",
                "reason": "E1 pilot lifecycle",
                "event_payload": {"method": "pilot"},
            }
        },
    )
    assert str(event["event_id"]).startswith("evt_")
    assert event["object_id"] == _SEEDED_TRADE_ID


def test_flow_stage_pack_propagates_trade_to_matching_and_lifecycle(etrm_flags_on, monkeypatch):
    final, _reviews = _walk_etrm_pack(monkeypatch)
    by_id = {s["id"]: s for s in final["stages"]}

    capture_outputs = (by_id["capture"]["result"] or {}).get("outputs") or {}
    captured_trade = capture_outputs.get("trade") or {}
    assert captured_trade.get("id") == _SEEDED_TRADE_ID

    # The declared capture output is applied into the run context.
    assert (final["context"].get("trade") or {}).get("id") == _SEEDED_TRADE_ID

    # Matching received the captured trade via its payload: the node
    # compared real trade fields against the confirmation the pack does
    # not supply, so the honest outcome is a material mismatch naming
    # those fields (a vacuous payload would report "match" on {} vs {}).
    matching_outputs = (by_id["matching"]["result"] or {}).get("outputs") or {}
    assert matching_outputs, "matching stage recorded no outputs"
    assert matching_outputs.get("result") == "material_mismatch"
    mismatch_fields = {m.get("field") for m in matching_outputs.get("mismatches") or []}
    assert {"price", "quantity", "book"} <= mismatch_fields, matching_outputs

    lifecycle_outputs = (by_id["lifecycle"]["result"] or {}).get("outputs") or {}
    assert str(lifecycle_outputs.get("event_id") or "").startswith("evt_")
    assert lifecycle_outputs.get("object_id") == _SEEDED_TRADE_ID


# ── CHAT mode (deterministic, snapshot-injected; no DB, no LLM) ─────────────


@pytest.fixture(scope="module")
def snapshot_nodes():
    from common_lib.modules.nodes_registry import load_snapshot_nodes

    nodes = load_snapshot_nodes()
    if not nodes:
        pytest.skip("node snapshot unavailable — CHAT catalog prerequisite missing")
    return nodes


def test_chat_flow20_resolution_includes_etrm_entry_nodes(snapshot_nodes):
    from common_lib.modules.cli.orchestrator_yaml import (
        ResolutionContext,
        load_orchestrator,
        plan_orchestrator,
    )

    spec, _path = load_orchestrator("flow20")
    assert spec.tools is not None and spec.tools.allow is not None
    assert "etrm.*" in spec.tools.allow

    plan = plan_orchestrator(
        spec,
        ctx=ResolutionContext(catalog_nodes=snapshot_nodes, mirrored_counts={}),
    )
    assert plan["ok"] is True, plan.get("unresolved")

    resolved = plan["resolved"]
    tools = resolved["resolved_tools"]
    assert "etrm.trade.capture" in tools
    assert "etrm.contract.match_confirmation" in tools
    etrm_tools = [t for t in tools if t.startswith("etrm.")]
    assert len(etrm_tools) >= 100, f"expected the etrm surface promoted, got {len(etrm_tools)}"

    coverage = (resolved.get("module_coverage") or {}).get("etrm") or {}
    assert coverage.get("tier") == "external"
    assert coverage.get("resolved_tools") == len(etrm_tools)


def test_chat_universal_search_finds_power_swap_capture(snapshot_nodes):
    from common_lib.modules.orchestration.toolchain.universal_search import (
        UniversalSearchService,
    )

    snapshot_names = {getattr(n, "name", "") for n in snapshot_nodes}
    assert "etrm.trade.capture" in snapshot_names, (
        "snapshot catalog prerequisite: etrm.trade.capture missing — "
        "live DB (29,709 rows) had it at probe time; a rescan/re-snapshot "
        "is the prerequisite if this fails"
    )

    service = UniversalSearchService(
        node_provider=lambda: snapshot_nodes,
        workflow_provider=lambda: [],
        kb_provider=lambda query, top_k: [],
        kg_provider=lambda query, top_k: [],
        skill_provider=lambda: [],
        prompt_provider=lambda: [],
        pipeline_provider=lambda: [],
        pm_ticket_filer=lambda capability, description: None,
    )
    result = service.search(
        "capture and confirm a power swap trade", limit=10, file_gap_ticket=False
    )

    assert result["sources_status"]["nodes"] == "ok"
    assert result["total_scanned"]["nodes"] == len(snapshot_nodes)
    ids = [c.get("id") for c in result["candidates"]]
    assert "etrm.trade.capture" in ids[:3], ids
    capture = next(c for c in result["candidates"] if c.get("id") == "etrm.trade.capture")
    assert capture["source_kind"] == "tool"
    assert int(capture["score"]) >= 20
    # The result stays JSON-serialisable for chat consumers.
    json.dumps(result, default=str)
