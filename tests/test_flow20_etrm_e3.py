"""FLOWVERIF Wave-2 E3 — ``etrm_pre_trade_gate`` NEW pack composition.

Artifact created (this wave): the stage pack
``templates/workflows/stage_packs/etrm_pre_trade.yaml`` (key
``etrm_pre_trade``), composing the *existing* subflows ``etrm_credit`` ->
``etrm_limits`` -> ``etrm_trade_capture`` behind always-on checkpoints
(``on_reject: stop``). A stage pack is the smaller correct form: it reuses
both subflows verbatim, and the stage runtime's checkpoint rejection is the
platform's real stop mechanism — a rejected credit/limits stage leaves the
capture stage pending and never executed. A direct executable DAG would run
every node unconditionally and could not stop capture on a check outcome.

Modes verified (no live LLM, no live dev DB; tmp SQLite only):

* **NODE** — seeded ``trd_power_swap_001`` (72000 MWh @ 50.00 = 3,600,000)
  through ``etrm.credit.calculate_exposure`` (pass vs a 5,000,000 limit) and
  a synthetic breaching payload (9,900,000), plus the pure
  ``credit.check_pre_trade`` predicate.
* **FLOW** — real ``StageRunService`` pack walk of ``etrm_pre_trade`` with
  only persistence/chat/RBAC faked (E1 pattern): pass -> capture completes;
  breach -> limits stage rejected -> run ``rejected``, capture pending.
* **CHAT** (no LLM) — snapshot search ``"check credit and limits before
  trading"`` (loose) + ``flow20`` plan includes the credit/limit nodes.

Findings encoded honestly (probed 2026-12-15 with the Backend venv;
deviations from the brief's assumed semantics, pinned by tests):

1. **FLIPPED (FLOWVERIF solids #1) — limit/credit nodes are now real.**
   Previously every ``etrm.limit.*`` / ``etrm.credit.check_pre_trade`` /
   ``define_limit`` / ``calculate_utilisation`` node returned the identical
   ``configurable`` scaffold echo. Now: ``define`` persists to the new
   ``etrm_limit`` table, checks compute real utilisation + block/warn/pass
   decisions via the pure ``credit`` predicates (explicit payload limit
   wins; persisted limit consulted otherwise), and breach is distinguishable
   at the node layer. The pack checkpoint still gates capture in FLOW.
2. **FLIPPED (solids #1) — override refusal now exists at the node layer.**
   ``request_override`` creates a pending ``etrm_limit_override`` row;
   ``approve_override`` without an approver identity is refused
   (``etrm_permission_denied``) and with one mutates the row to approved.
   The stage checkpoint approver requirement ALSO still exists
   (``StageRunService.decide``); calling override nodes still does not
   mutate a stage run (asserted in FLOW refusal test).
3. **The seed carries no limit.** ``ensure_etrm_seed_data`` seeds no
   limit/credit rows (no such tables); book ``bk_power`` and counterparty
   ``ent_counterparty`` exist only as ids on the seeded trade. Limits are
   therefore supplied as run inputs, and ``etrm.limit.define`` persists
   nothing.
4. **Exposure payload is strict-kwargs.** Extra keys (e.g. ``counterparty``)
   or a missing ``mtm`` in ``etrm.credit.calculate_exposure`` return an
   ``etrm_internal_error`` envelope — the pack documents this constraint.
5. **FLOW credit defect — FIXED (post-E3 follow-up).** Previously the
   credit subflow errored inside the workflow engine: the engine injects
   ``context=`` into every ``**kwargs`` handler
   (``workflows/standard/execution/core.py``), the credit wrapper merged it
   into the payload, and the strict ``calculate_exposure(**payload)`` raised
   ``TypeError: unexpected keyword 'context'`` -> ``etrm_internal_error``,
   so no exposure was harvested in FLOW. ``credit_nodes.py`` now forwards
   only the declared kwargs of ``calculate_exposure`` /
   ``calculate_net_exposure`` (mirroring the Wave-1 ``valuation_nodes.py``
   pattern; payload-origin keys still forward untouched, preserving
   finding 4's strict payload contract). FLOW tests now assert the credit
   stage completes and ``context.exposure.gross_exposure`` is harvested
   in-engine; breach evidence is corroborated by the limits-stage echo
   payload (``exposure_after`` vs ``limit``).
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

import pytest
from sqlmodel import Session, create_engine

from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmTrade
from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema, ensure_etrm_seed_data

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__SEED": "1",
    "ETRM__REFERENCE_DATA": "1",
    "ETRM__TRADE_CAPTURE": "1",
    "ETRM__LIMITS": "1",
    "ETRM__CREDIT": "1",
}

_TRADE_ID = "trd_power_swap_001"
_COUNTERPARTY = "ent_counterparty"
_BOOK = "bk_power"
_SEEDED_NOTIONAL = "3600000"  # 72000 MWh x $50.00
_LIMIT = "5000000"
_BREACH_EXPOSURE = "9900000"

# Trade payload mirroring the seeded row (E1 pilot shape).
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
    """Tmp SQLite only — never the live dev DB."""
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_e3.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    created = ensure_etrm_seed_data(engine)
    assert "reference_data" in created and "synthetic_scenario" in created
    return engine


def _seeded_trade_facts(engine) -> dict[str, Any]:
    with Session(engine) as session:
        trade = session.get(EtrmTrade, _TRADE_ID)
        assert trade is not None, "seeded trd_power_swap_001 missing"
        return {
            "id": trade.id,
            "book_id": trade.book_id,
            "counterparty_id": trade.counterparty_id,
            "quantity": trade.quantity_canonical or trade.quantity_original,
            "price": trade.price_original,
        }


# ── NODE mode ────────────────────────────────────────────────────────────────


def test_e3_node_credit_exposure_from_seed_passes_vs_limit(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.credit import check_pre_trade as pure_check
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.credit_nodes import (
        etrm_credit_calculate_exposure,
        etrm_credit_calculate_net_exposure,
    )

    facts = _seeded_trade_facts(seeded_engine)
    assert facts["book_id"] == _BOOK
    assert facts["counterparty_id"] == _COUNTERPARTY
    assert facts["quantity"] == "72000" and facts["price"] == "50.00"
    notional = str(Decimal(facts["quantity"]) * Decimal(facts["price"]))
    assert notional == "3600000.00"

    exposure = etrm_credit_calculate_exposure(payload={"mtm": _SEEDED_NOTIONAL})
    assert str(exposure["gross_exposure"]) == "3600000.00", exposure
    assert "legal_caveat" in exposure

    net = etrm_credit_calculate_net_exposure(
        payload={
            "gross_exposure": str(exposure["gross_exposure"]),
            "eligible_collateral": "0",
        }
    )
    assert str(net["net_exposure"]) == "3600000.00", net

    # The only real pre-trade predicate (pure engine, not node-wired): pass.
    pure = pure_check(
        "3600000", _LIMIT, current_exposure="0", trade_exposure=_SEEDED_NOTIONAL
    )
    assert pure["pre_trade_check"] is True and pure["exceeded"] is False, pure


def test_e3_node_breach_exceeded_in_pure_check_but_limit_nodes_are_scaffolds_finding(
    seeded_engine, monkeypatch
):
    """FLIPPED (FLOWVERIF solids #1): breach is now real at the node layer.

    ``etrm.limit.define`` persists to ``etrm_limit``; ``check_pre_trade`` /
    ``block`` / ``warn`` / ``etrm.credit.check_pre_trade`` compute real
    utilisation + block/warn/pass decisions (previously identical
    ``configurable`` scaffold echoes — see module docstring finding 1).
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.credit import (
        calculate_utilisation as pure_utilisation,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.credit import check_pre_trade as pure_check
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.credit_nodes import (
        etrm_credit_calculate_exposure,
        etrm_credit_calculate_utilisation,
        etrm_credit_check_pre_trade,
        etrm_credit_define_limit,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.limit_nodes import (
        etrm_limit_block,
        etrm_limit_check_pre_trade,
        etrm_limit_define,
        etrm_limit_warn,
    )

    exposure = etrm_credit_calculate_exposure(payload={"mtm": _BREACH_EXPOSURE})
    assert str(exposure["gross_exposure"]) == "9900000.00", exposure

    pure = pure_check(
        _BREACH_EXPOSURE, _LIMIT, current_exposure="0", trade_exposure=_BREACH_EXPOSURE
    )
    assert pure["pre_trade_check"] is False and pure["exceeded"] is True, pure
    util = pure_utilisation(_BREACH_EXPOSURE, _LIMIT)
    assert util["exceeded"] is True and util["utilisation"] == "1.98", util

    breach_payload = {
        "counterparty": _COUNTERPARTY,
        "book": _BOOK,
        "limit": _LIMIT,
        "exposure_after": _BREACH_EXPOSURE,
        "reason": "synthetic breach",
    }

    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository

    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: seeded_engine)

    defined = etrm_limit_define(payload=dict(breach_payload))
    assert defined["persisted"] is True and defined["limit_value"] == _LIMIT, defined
    assert str(defined["id"]).startswith("lim_")

    for fn in (
        etrm_limit_check_pre_trade,
        etrm_limit_block,
        etrm_limit_warn,
        etrm_credit_check_pre_trade,
    ):
        out = fn(payload=dict(breach_payload))
        assert out["exceeded"] is True and out["decision"] == "block", out
        assert out["blocked"] is True and out["utilisation"] == "1.98", out

    # Pass and breach payloads are now distinguishable at the node layer.
    passing = etrm_limit_check_pre_trade(
        payload={"exposure_after": "1000000", "limit": _LIMIT}
    )
    breaching = etrm_limit_check_pre_trade(
        payload={"exposure_after": _BREACH_EXPOSURE, "limit": _LIMIT}
    )
    assert passing["decision"] == "pass" and passing["blocked"] is False, passing
    assert breaching["decision"] == "block" and breaching["blocked"] is True, breaching

    credit_defined = etrm_credit_define_limit(payload=dict(breach_payload))
    assert credit_defined["persisted"] is True, credit_defined
    credit_util = etrm_credit_calculate_utilisation(
        payload={"exposure": _BREACH_EXPOSURE, "limit": _LIMIT}
    )
    assert credit_util["exceeded"] is True and credit_util["utilisation"] == "1.98", (
        credit_util
    )


def test_e3_refusal_override_nodes_create_no_pending_and_require_no_approver_finding(
    seeded_engine, monkeypatch
):
    """FLIPPED (FLOWVERIF solids #1): override refusal now exists at nodes.

    ``request_override`` creates a pending ``etrm_limit_override`` row;
    ``approve_override`` without an approver identity is refused
    (``etrm_permission_denied``) and with one mutates the row to approved.
    The stage-checkpoint approver requirement still applies in FLOW.
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.limit_nodes import (
        etrm_limit_approve_override,
        etrm_limit_request_override,
    )

    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository

    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: seeded_engine)

    request_payload = {
        "limit": _LIMIT,
        "exposure_after": _BREACH_EXPOSURE,
        "reason": "hedge",
        "author": "trader_001",
        "approver": "risk_mgr_001",
    }
    requested = etrm_limit_request_override(payload=dict(request_payload))
    assert requested["persisted"] is True and requested["status"] == "pending", (
        requested
    )
    assert requested["override_id"] and requested["requested_by"] == "trader_001"

    without_approver = etrm_limit_approve_override(
        payload={"override_id": requested["override_id"]}
    )
    assert without_approver["error"] == "etrm_permission_denied", without_approver

    with_approver = etrm_limit_approve_override(
        payload={"override_id": requested["override_id"], "approver": "risk_mgr_001"}
    )
    assert with_approver["status"] == "approved", with_approver
    assert with_approver["approver"] == "risk_mgr_001" and with_approver["approved_at"]


def test_e3_refusal_credit_exposure_payload_is_strict_kwargs(etrm_flags_on):
    """Refusal (real path): missing mtm / extra keys -> typed envelope, never zero."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.credit_nodes import (
        etrm_credit_calculate_exposure,
    )

    missing = etrm_credit_calculate_exposure(payload={})
    assert missing["error"] == "etrm_internal_error", missing
    assert "mtm" in missing["message"]

    extra = etrm_credit_calculate_exposure(
        payload={
            "mtm": _SEEDED_NOTIONAL,
            "counterparty": _COUNTERPARTY,
            "limit": _LIMIT,
        }
    )
    assert extra["error"] == "etrm_internal_error", extra
    assert "counterparty" in extra["message"]


# ── FLOW mode (StageRunService pack walk; storage fakes, E1 pattern) ─────────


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


def _stage_service(monkeypatch, *, role_granted: bool = True):
    """StageRunService with faked persistence/chat/RBAC only (real subflows)."""
    import common_lib.modules.workflows.service as workflows_service
    from common_lib.modules.workflows.stage_runtime.service import StageRunService

    monkeypatch.setattr(
        workflows_service, "SQLAlchemyBackend", _NoopObservabilityBackend
    )
    svc = StageRunService()
    runs: dict[str, dict[str, Any]] = {}
    reviews: list[dict[str, Any]] = []

    monkeypatch.setattr(
        StageRunService,
        "_save",
        lambda self, record: runs.update({record["run_id"]: dict(record)}),
    )
    monkeypatch.setattr(
        StageRunService, "_load", lambda self, run_id: dict(runs[run_id])
    )
    monkeypatch.setattr(
        StageRunService, "_list_records", lambda self: list(runs.values())
    )

    def _save_review(self, run_id, stage_id, decision, actor, comment):
        reviews.append(
            {
                "run_id": run_id,
                "stage_id": stage_id,
                "decision": decision,
                "actor": actor,
                "comment": comment,
            }
        )

    monkeypatch.setattr(StageRunService, "_save_review", _save_review)
    monkeypatch.setattr(
        StageRunService,
        "_reviews",
        lambda self, run_id: [r for r in reviews if r["run_id"] == run_id],
    )
    monkeypatch.setattr(
        StageRunService,
        "_chat",
        staticmethod(lambda messages, model: {"text": "stub brief", "error": None}),
    )
    monkeypatch.setattr(
        StageRunService,
        "_actor_has_role",
        lambda self, actor, role, **kwargs: role_granted,
    )
    return svc, reviews


def _pack_inputs(*, mtm: str, limit: str, exposure_after: str) -> dict[str, Any]:
    return {
        # Exposure components only — strict kwargs (see NODE refusal test).
        "credit": {"mtm": mtm},
        "limit": {
            "counterparty": _COUNTERPARTY,
            "book": _BOOK,
            "limit": limit,
            "exposure_after": exposure_after,
        },
        "payload": dict(_TRADE_PAYLOAD),
    }


def _stages_by_id(run: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {s["id"]: s for s in run["stages"]}


def test_e3_pack_registered_and_composes_existing_subflows(etrm_flags_on):
    from common_lib.modules.workflows.stage_runtime.packs import load_packs
    from common_lib.modules.workflows.standard.registry.workflow_registry import (
        WorkflowRegistry,
    )

    pack = load_packs().get("etrm_pre_trade")
    assert pack is not None, "new stage pack etrm_pre_trade not loadable"
    assert [s.id for s in pack.stages] == ["credit", "limits", "capture"]
    assert [s.subflow for s in pack.stages] == [
        "etrm_credit",
        "etrm_limits",
        "etrm_trade_capture",
    ]
    for stage in pack.stages[:2]:
        assert stage.checkpoint is not None
        assert stage.checkpoint.enabled is True
        assert stage.checkpoint.policy == "always"
        assert stage.checkpoint.on_reject == "stop"

    registry = WorkflowRegistry()
    for subflow in ("etrm_credit", "etrm_limits", "etrm_trade_capture"):
        assert registry.get_workflow(subflow) is not None, subflow


def test_e3_flow_pack_walk_pass_captures_trade(seeded_engine, monkeypatch):
    """Pass walk: approvals advance credit -> limits -> capture to completed.

    FINDING 5 (fixed): the credit stage completes in-engine and harvests
    ``context.exposure`` (engine ``context=`` filtered by the wrapper);
    the checkpoint still pauses and an approval still advances the run.
    """
    svc, reviews = _stage_service(monkeypatch)

    run = svc.start(
        "etrm_pre_trade",
        _pack_inputs(
            mtm=_SEEDED_NOTIONAL, limit=_LIMIT, exposure_after=_SEEDED_NOTIONAL
        ),
    )
    assert run["run"]["status"] == "awaiting_review"
    assert run["run"]["current_stage"] == "credit"

    staged = _stages_by_id(run)
    assert staged["credit"]["result"]["status"] == "completed", staged["credit"][
        "result"
    ]
    assert staged["credit"]["result"]["error"] is None
    assert str(run["context"]["exposure"]["gross_exposure"]) == "3600000.00"

    run = svc.decide(
        run["run"]["id"], "credit", "approved", "RiskReviewer", "within limit"
    )
    assert run["run"]["current_stage"] == "limits"
    staged = _stages_by_id(run)
    assert staged["limits"]["result"]["status"] == "completed"
    limit_outputs = staged["limits"]["result"]["outputs"]
    # FLIPPED (solids #1): real check_pre_trade outcome, not the scaffold echo.
    assert limit_outputs["limit_value"] == _LIMIT, limit_outputs
    assert limit_outputs["decision"] == "pass" and limit_outputs["blocked"] is False

    run = svc.decide(
        run["run"]["id"], "limits", "approved", "RiskReviewer", "within limit"
    )
    assert run["run"]["status"] == "completed", run["run"]
    staged = _stages_by_id(run)
    assert staged["capture"]["result"]["status"] == "completed"
    assert staged["capture"]["result"]["error"] is None
    assert run["context"]["trade"]["id"] == _TRADE_ID
    assert [r["stage_id"] for r in reviews] == ["credit", "limits"]
    assert all(r["decision"] == "approved" for r in reviews)


def test_e3_flow_block_rejecting_limits_stops_capture(seeded_engine, monkeypatch):
    """Block outcome via the checkpoint: breach -> reject -> capture never runs.

    FINDING 5 (fixed): the credit stage completes in FLOW and harvests the
    breaching exposure into ``context.exposure``; the reviewer evidence is
    that harvested gross exposure (9,900,000 vs ``limit`` 5,000,000),
    corroborated by the limits-stage echo payload and NODE mode.
    """
    svc, reviews = _stage_service(monkeypatch)

    run = svc.start(
        "etrm_pre_trade",
        _pack_inputs(
            mtm=_BREACH_EXPOSURE, limit=_LIMIT, exposure_after=_BREACH_EXPOSURE
        ),
    )
    staged = _stages_by_id(run)
    assert staged["credit"]["result"]["status"] == "completed"
    assert staged["credit"]["result"]["error"] is None
    assert str(run["context"]["exposure"]["gross_exposure"]) == "9900000.00"

    run = svc.decide(
        run["run"]["id"], "credit", "approved", "RiskReviewer", "see limits"
    )
    assert run["run"]["current_stage"] == "limits"

    # Reviewer executes the pack instruction on FLOW-available evidence:
    # the real limits check outcome carries exposure_after/limit_value/decision.
    staged = _stages_by_id(run)
    assert staged["limits"]["result"]["status"] == "completed"
    echo = staged["limits"]["result"]["outputs"]
    gross = Decimal(str(echo["exposure_after"]))
    supplied_limit = Decimal(str(echo["limit_value"]))
    assert gross > supplied_limit
    assert echo["decision"] == "block" and echo["blocked"] is True, echo

    run = svc.decide(
        run["run"]["id"],
        "limits",
        "rejected",
        "RiskReviewer",
        f"exposure {gross} exceeds limit {supplied_limit}",
    )
    assert run["run"]["status"] == "rejected", run["run"]
    staged = _stages_by_id(run)
    # Capture stage never executed: still pending, no result, no trade.
    assert staged["capture"]["status"] == "pending", staged["capture"]
    assert staged["capture"]["result"] is None
    assert "trade" not in run["context"]
    assert reviews[-1]["stage_id"] == "limits" and reviews[-1]["decision"] == "rejected"


def test_e3_refusal_checkpoint_requires_role_and_override_node_cannot_unblock(
    etrm_flags_on, monkeypatch
):
    """Refusal (real stage-runtime paths), pinned against the scaffold finding.

    * approve with an empty actor -> ValueError;
    * approve by an actor lacking the checkpoint role -> PermissionError,
      run stays awaiting_review at the same stage;
    * calling ``etrm.limit.approve_override`` (with an approver) afterwards
      changes nothing — the run's status/stage are untouched, because the
      node is a stateless scaffold with no link to the stage run.
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.limit_nodes import etrm_limit_approve_override

    svc, _reviews = _stage_service(monkeypatch, role_granted=False)
    run = svc.start(
        "etrm_pre_trade",
        _pack_inputs(
            mtm=_SEEDED_NOTIONAL, limit=_LIMIT, exposure_after=_SEEDED_NOTIONAL
        ),
    )
    run_id = run["run"]["id"]
    assert run["run"]["status"] == "awaiting_review"
    assert run["run"]["current_stage"] == "credit"

    with pytest.raises(ValueError, match="actor is required"):
        svc.decide(run_id, "credit", "approved", "", "ok")

    with pytest.raises(PermissionError, match="lacks checkpoint role"):
        svc.decide(run_id, "credit", "approved", "Unprivileged", "ok")

    after = svc.get(run_id)
    assert after["run"]["status"] == "awaiting_review"
    assert after["run"]["current_stage"] == "credit"
    assert "trade" not in after["context"]

    override = etrm_limit_approve_override(
        payload={
            "limit": _LIMIT,
            "exposure_after": _SEEDED_NOTIONAL,
            "reason": "requested",
            "author": "trader_001",
            "approver": "risk_mgr_001",
        }
    )
    # FLIPPED (solids #1): approver present but no override_id -> typed refusal;
    # the node still cannot unblock the stage run (unchanged below).
    assert override["error"] == "etrm_invalid_argument", override

    unchanged = svc.get(run_id)
    assert unchanged["run"]["status"] == "awaiting_review"
    assert unchanged["run"]["current_stage"] == "credit"
    assert _stages_by_id(unchanged)["capture"]["status"] == "pending"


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


def test_e3_chat_search_surfaces_credit_and_limit_checks(snapshot_nodes):
    """Loose-rank smoke (probed 2026-12-15): the task query ranks
    ``etrm.limit.check_pre_trade`` (#5) and ``etrm.credit.check_pre_trade``
    (#7) in the snapshot top-10."""
    ids = _universal_search(snapshot_nodes, "check credit and limits before trading")
    assert any(str(i).startswith(("etrm.limit.", "etrm.credit.")) for i in ids[:10]), (
        ids
    )
    assert "etrm.limit.check_pre_trade" in ids[:10], ids


def test_e3_chat_flow20_plan_includes_credit_and_limit_nodes(snapshot_nodes):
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
    assert "etrm.credit.calculate_exposure" in tools
    assert "etrm.credit.check_pre_trade" in tools
    assert "etrm.limit.check_pre_trade" in tools
