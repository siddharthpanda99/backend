"""FLOWVERIF peripherals — remaining ETRM scaffold wiring is real.

Covers the peripheral @node scaffolds replaced by real service logic over
the pure engines / persisted rows:

1. LIMIT — ``assign_owner`` / ``monitor_breach`` / ``escalate`` /
   ``record_remediation`` over persisted ``etrm_limit`` rows (existing
   owner/payload columns; no schema change).
2. CREDIT — ``calculate_pfe`` / ``apply_collateral`` / ``apply_haircut`` /
   ``apply_netting`` wired to the pure ``credit`` functions;
   ``monitor`` / ``escalate`` over persisted credit limits;
   ``record_event`` persisted to ``etrm_event``.
3. RECON — all ten remaining ``level_*`` nodes run the pure
   reconciliation engine at their level (mismatch -> persisted break);
   ``resolve`` / ``set_tolerance`` / ``assign_owner`` mutate the persisted
   ``etrm_reconciliation_break`` row.
4. DISPUTE — ``etrm_dispute`` SQLModel table (22nd ETRM table, rule 02):
   ``open`` persists, ``resolve`` flips status with evidence,
   ``link_adjustment`` records the linked adjustment without mutating
   invoice/settlement.

Tmp SQLite only; persistence pointed at the tmp engine by patching
``EtrmRepository._resolve_engine`` (the data_storage port seam), mirroring
``test_flow20_etrm_solids.py``.
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlmodel import Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.etrm.core.models import (
    ETRM_TABLE_NAMES,
    EtrmDispute,
    EtrmEvent,
    EtrmLimit,
    EtrmReconciliationBreak,
)
from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository
from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__LIMITS": "1",
    "ETRM__CREDIT": "1",
    "ETRM__RECONCILIATION": "1",
    "ETRM__COMPLIANCE": "1",
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def tmp_engine(tmp_path, etrm_flags_on, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_peripherals.db")
    created = ensure_etrm_schema(engine)
    assert "etrm_dispute" in created and len(created) == 22, created
    assert len(ETRM_TABLE_NAMES) == 22 and "etrm_dispute" in ETRM_TABLE_NAMES
    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: engine)
    return engine


# ── 1. Limit peripherals ─────────────────────────────────────────────────────


def test_limit_assign_monitor_escalate_remediate(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.limit_nodes import (
        etrm_limit_assign_owner,
        etrm_limit_define,
        etrm_limit_escalate,
        etrm_limit_list,
        etrm_limit_monitor_breach,
        etrm_limit_record_remediation,
    )

    defined = etrm_limit_define(
        payload={
            "counterparty": "cp_periph",
            "book": "bk_periph",
            "limit": "1000000",
            "warn_threshold": "0.8",
            "owner": "alice",
        }
    )
    assert defined["persisted"] is True and defined["owner"] == "alice", defined
    defined2 = etrm_limit_define(
        payload={
            "counterparty": "cp_calm",
            "book": "bk_periph",
            "limit": "2000000",
            "warn_threshold": "0.8",
        }
    )
    assert defined2["persisted"] is True, defined2

    # assign_owner: real column update + history, previous owner surfaced.
    assigned = etrm_limit_assign_owner(
        payload={"limit_id": defined["id"], "owner": "bob", "by": "risk_mgr"}
    )
    assert assigned["owner"] == "bob" and assigned["previous_owner"] == "alice", (
        assigned
    )
    assert assigned["persisted"] is True
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimit, defined["id"])
        assert row.owner == "bob"
        assert row.payload["owner_history"][-1]["owner"] == "bob"
        assert row.payload["owner_history"][-1]["previous_owner"] == "alice"

    refused = etrm_limit_assign_owner(payload={"limit_id": defined["id"]})
    assert refused["error"] == "etrm_invalid_argument", refused

    # monitor_breach: real utilisation per persisted limit from supplied exposures.
    monitored = etrm_limit_monitor_breach(
        payload={"exposures": {"cp_periph": "900000", "cp_calm": "1000000"}}
    )
    assert monitored["count"] == 2 and monitored["breached_count"] == 1, monitored
    by_cp = {e["counterparty_id"]: e for e in monitored["limits"]}
    assert by_cp["cp_periph"]["utilisation"] == "0.9", by_cp
    assert by_cp["cp_periph"]["breached"] is True
    assert by_cp["cp_periph"]["exceeded"] is False  # 0.9 < 1 but >= warn 0.8
    assert by_cp["cp_calm"]["utilisation"] == "0.5"
    assert by_cp["cp_calm"]["breached"] is False
    assert [b["counterparty_id"] for b in monitored["breaches"]] == ["cp_periph"]

    # escalate: requires reason; reassigns owner + records escalation with utilisation.
    no_reason = etrm_limit_escalate(
        payload={
            "counterparty": "cp_periph",
            "book": "bk_periph",
            "escalated_to": "carol",
        }
    )
    assert no_reason["error"] == "etrm_invalid_argument", no_reason

    escalated = etrm_limit_escalate(
        payload={
            "counterparty": "cp_periph",
            "book": "bk_periph",
            "escalated_to": "carol",
            "reason": "utilisation above warn threshold",
            "exposure": "900000",
        }
    )
    assert escalated["owner"] == "carol" and escalated["previous_owner"] == "bob", (
        escalated
    )
    assert escalated["escalation"]["utilisation"] == "0.9"
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimit, defined["id"])
        assert row.owner == "carol"
        assert row.payload["escalations"][-1]["to"] == "carol"

    # record_remediation: appends to payload history on the same row.
    remediated = etrm_limit_record_remediation(
        payload={
            "limit_id": defined["id"],
            "remediation": "collateral called and received",
            "amount": "250000",
            "actor": "carol",
        }
    )
    assert remediated["remediation"]["amount"] == "250000", remediated
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimit, defined["id"])
        assert (
            row.payload["remediations"][-1]["action"]
            == "collateral called and received"
        )

    missing = etrm_limit_escalate(
        payload={
            "counterparty": "cp_nonexistent",
            "escalated_to": "dave",
            "reason": "x",
        }
    )
    assert missing["error"] == "etrm_not_found", missing

    listed = etrm_limit_list(payload={"counterparty": "cp_periph"})
    assert listed["count"] == 1 and listed["limits"][0]["owner"] == "carol", listed


# ── 2. Credit peripherals ────────────────────────────────────────────────────


def test_credit_pure_fns_real_values(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.credit_nodes import (
        etrm_credit_apply_collateral,
        etrm_credit_apply_haircut,
        etrm_credit_apply_netting,
        etrm_credit_calculate_pfe,
    )

    pfe = etrm_credit_calculate_pfe(payload={"pfe": "250000", "confidence": "0.99"})
    assert (
        Decimal(pfe["pfe"]) == Decimal("250000.00") and pfe["confidence"] == "0.99"
    ), pfe
    assert pfe["holding_period"] == "1y" and pfe["configurable"] is True

    no_pfe = etrm_credit_calculate_pfe(payload={"confidence": "0.99"})
    assert no_pfe["error"] == "etrm_missing_data", no_pfe

    haircut = etrm_credit_apply_haircut(
        payload={"collateral": "1000000", "haircut": "0.1"}
    )
    assert Decimal(haircut["adjusted_collateral"]) == Decimal("900000"), haircut
    assert Decimal(haircut["collateral_before"]) == Decimal("1000000")

    applied = etrm_credit_apply_collateral(
        payload={"exposure": "2000000", "collateral": "1000000", "haircut": "0.1"}
    )
    assert Decimal(applied["exposure_after"]) == Decimal("1100000"), applied
    assert Decimal(applied["haircut_adjusted_collateral"]) == Decimal("900000")
    assert applied["applied"] is True

    floored = etrm_credit_apply_collateral(
        payload={"exposure": "500000", "collateral": "1000000", "haircut": "0.1"}
    )
    assert Decimal(floored["exposure_after"]) == Decimal("0"), floored

    ineligible = etrm_credit_apply_collateral(
        payload={"exposure": "2000000", "collateral": "1000000", "eligible": False}
    )
    assert Decimal(ineligible["exposure_after"]) == Decimal("2000000"), ineligible
    assert ineligible["applied"] is False

    positions = [{"amount": "100"}, {"amount": "250"}]
    netted = etrm_credit_apply_netting(
        payload={
            "positions": positions,
            "netting_applicable": True,
            "netting_agreement_id": "msa_001",
        }
    )
    assert netted["netted"] is True and netted["position_count"] == 2, netted
    assert Decimal(netting_total := netted["total_amount"]) == Decimal("350")

    refused = etrm_credit_apply_netting(payload={"positions": positions})
    assert refused["netted"] is False and refused["position_count"] == 2, refused
    assert "enforceable" in refused["legal_caveat"] or "agreement" in refused["reason"]


def test_credit_monitor_escalate_record_event(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.credit_nodes import (
        etrm_credit_define_limit,
        etrm_credit_escalate,
        etrm_credit_monitor,
        etrm_credit_record_event,
    )

    defined = etrm_credit_define_limit(
        payload={
            "counterparty": "cp_credit",
            "book": "bk_credit",
            "limit": "1000000",
            "warn_threshold": "0.8",
        }
    )
    assert defined["persisted"] is True and defined["limit_type"] == "credit", defined

    monitored = etrm_credit_monitor(payload={"exposures": {"cp_credit": "950000"}})
    assert monitored["count"] == 1 and monitored["breached_count"] == 1, monitored
    entry = monitored["limits"][0]
    assert entry["utilisation"] == "0.95" and entry["breached"] is True, entry

    escalated = etrm_credit_escalate(
        payload={
            "counterparty": "cp_credit",
            "book": "bk_credit",
            "escalated_to": "dave",
            "reason": "credit utilisation 0.95",
            "exposure": "950000",
        }
    )
    assert (
        escalated["owner"] == "dave"
        and escalated["escalation"]["utilisation"] == "0.95"
    ), escalated
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimit, defined["id"])
        assert row.owner == "dave" and row.limit_type == "credit"

    recorded = etrm_credit_record_event(
        payload={
            "event_type": "credit_limit_breach",
            "counterparty": "cp_credit",
            "reason": "utilisation above warn threshold",
            "utilisation": "0.95",
            "actor": "risk_engine",
        }
    )
    assert recorded["persisted"] is True and str(recorded["event_id"]).startswith(
        "evt_"
    ), recorded
    with Session(tmp_engine) as session:
        row = session.get(EtrmEvent, recorded["event_id"])
        assert row is not None and row.event_type == "credit_limit_breach"
        assert row.object_id == "cp_credit" and row.actor == "risk_engine"
        assert row.payload["utilisation"] == "0.95"

    no_type = etrm_credit_record_event(payload={"counterparty": "cp_credit"})
    assert no_type["error"] == "etrm_invalid_argument", no_type


# ── 3. Reconciliation levels + break peripherals ─────────────────────────────

_LEVEL_NODES = {
    "trade_vs_confirmation": "etrm_reconciliation_level_trade_vs_confirmation",
    "trade_vs_broker_exchange": "etrm_reconciliation_level_trade_vs_broker_exchange",
    "trade_vs_market_operator_award": "etrm_reconciliation_level_trade_vs_market_operator_award",
    "nomination_vs_confirmation": "etrm_reconciliation_level_nomination_vs_confirmation",
    "schedule_vs_actual": "etrm_reconciliation_level_schedule_vs_actual",
    "meter_measurement_vs_allocation": "etrm_reconciliation_level_meter_measurement_vs_allocation",
    "etrm_invoice_vs_counterparty_invoice": "etrm_reconciliation_level_etrm_invoice_vs_counterparty_invoice",
    "invoice_vs_payment": "etrm_reconciliation_level_invoice_vs_payment",
    "etrm_settlement_vs_market_operator_statement": "etrm_reconciliation_level_etrm_settlement_vs_market_operator_statement",
    "etrm_subledger_vs_erp_gl": "etrm_reconciliation_level_etrm_subledger_vs_erp_gl",
}


def test_recon_all_level_nodes_real_match_and_break(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core import nodes as _nodes_pkg  # noqa: F401  (package import sanity)
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes import reconciliation_nodes as rn
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reconciliation import RECONCILIATION_LEVEL_KEYS

    assert set(_LEVEL_NODES) == (
        set(RECONCILIATION_LEVEL_KEYS) - {"contract_settlement_vs_invoice"}
    ), _LEVEL_NODES.keys()

    for level, fn_name in _LEVEL_NODES.items():
        fn = getattr(rn, fn_name)
        keys = RECONCILIATION_LEVEL_KEYS[level]
        left = [{k: f"{level}-{k}" for k in keys} | {"amount": "1000"}]
        right_ok = [{k: f"{level}-{k}" for k in keys} | {"amount": "1000"}]
        matched = fn(payload={"left": left, "right": right_ok})
        assert matched["matched"] == 1 and matched["breaks"] == [], (level, matched)
        assert matched["level"] == level, (level, matched)

        right_bad = [{k: f"{level}-{k}" for k in keys} | {"amount": "900"}]
        refused = fn(payload={"left": left, "right": right_bad})
        assert refused["matched"] == 0 and len(refused["breaks"]) == 1, (level, refused)
        brk = refused["breaks"][0]
        assert brk["level"] == level and brk["amount_difference"] == "100", (level, brk)
        assert refused["persisted_break_ids"] == [brk["id"]], (level, refused)

    with Session(tmp_engine) as session:
        rows = list(session.exec(select(EtrmReconciliationBreak)).all())
        assert len(rows) == len(_LEVEL_NODES)  # one persisted break per level


def test_recon_resolve_set_tolerance_assign_owner(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reconciliation_nodes import (
        etrm_reconciliation_assign_owner,
        etrm_reconciliation_level_invoice_vs_payment,
        etrm_reconciliation_list_breaks,
        etrm_reconciliation_resolve,
        etrm_reconciliation_set_tolerance,
    )

    left = [{"invoice_id": "inv_p", "payment_id": "pay_p", "amount": "1000"}]
    right = [{"invoice_id": "inv_p", "payment_id": "pay_p", "amount": "900"}]
    refused = etrm_reconciliation_level_invoice_vs_payment(
        payload={"left": left, "right": right}
    )
    break_id = refused["persisted_break_ids"][0]
    assert refused["breaks"][0]["amount_difference"] == "100", refused

    # set_tolerance: persisted + re-evaluates within_tolerance (diff 100 <= 100).
    tol = etrm_reconciliation_set_tolerance(
        payload={"break_id": break_id, "tolerance": "100"}
    )
    assert tol["tolerance"] == "100" and tol["within_tolerance"] is True, tol
    assert tol["previous_tolerance"] == "0"
    with Session(tmp_engine) as session:
        row = session.get(EtrmReconciliationBreak, break_id)
        assert row.tolerance == "100"
        assert row.payload["tolerance_history"][-1]["tolerance"] == "100"

    no_owner = etrm_reconciliation_assign_owner(payload={"break_id": break_id})
    assert no_owner["error"] == "etrm_invalid_argument", no_owner

    assigned = etrm_reconciliation_assign_owner(
        payload={"break_id": break_id, "owner": "settlements_team"}
    )
    assert (
        assigned["owner"] == "settlements_team" and assigned["previous_owner"] is None
    ), assigned

    resolved = etrm_reconciliation_resolve(
        payload={
            "break_id": break_id,
            "resolution": "payment corrected to invoice amount",
            "resolved_by": "ops_001",
        }
    )
    assert resolved["resolution_state"] == "resolved", resolved
    assert resolved["previous_resolution_state"] == "open"
    assert resolved["resolution"]["resolved_by"] == "ops_001"
    with Session(tmp_engine) as session:
        row = session.get(EtrmReconciliationBreak, break_id)
        assert row.resolution_state == "resolved" and row.owner == "settlements_team"

    again = etrm_reconciliation_resolve(
        payload={"break_id": break_id, "resolution": "again"}
    )
    assert again["error"] == "etrm_conflict", again

    missing = etrm_reconciliation_resolve(
        payload={"break_id": "recbrk_missing", "resolution": "x"}
    )
    assert missing["error"] == "etrm_not_found", missing

    listed = etrm_reconciliation_list_breaks(
        payload={"level": "invoice_vs_payment", "resolution_state": "resolved"}
    )
    assert listed["count"] == 1 and listed["breaks"][0]["id"] == break_id, listed


# ── 4. Dispute lifecycle on etrm_dispute ─────────────────────────────────────


def test_dispute_open_resolve_link_adjustment(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reconciliation_nodes import (
        etrm_dispute_link_adjustment,
        etrm_dispute_open,
        etrm_dispute_resolve,
    )

    opened = etrm_dispute_open(
        payload={
            "invoice_id": "inv_d",
            "kind": "invoice",
            "reason": "amount mismatch vs settlement",
            "break": {
                "id": "recbrk_dsp",
                "amount_difference": "100",
                "level": "invoice_vs_payment",
            },
        }
    )
    assert opened["persisted"] is True and opened["status"] == "open", opened
    assert opened["linked_break_id"] == "recbrk_dsp"
    assert opened["amount_difference"] == "100"
    dispute_id = opened["dispute_id"]
    assert str(dispute_id).startswith("dsp_")
    with Session(tmp_engine) as session:
        row = session.get(EtrmDispute, dispute_id)
        assert row is not None and row.status == "open" and row.break_id == "recbrk_dsp"
        assert row.kind == "invoice" and row.invoice_id == "inv_d"

    linked = etrm_dispute_link_adjustment(
        payload={
            "dispute_id": dispute_id,
            "adjustment": {"id": "adj_dsp_001", "amount": "100"},
            "by": "ops_001",
        }
    )
    assert linked["linked_adjustment_id"] == "adj_dsp_001", linked
    with Session(tmp_engine) as session:
        row = session.get(EtrmDispute, dispute_id)
        assert row.linked_adjustment_id == "adj_dsp_001"
        assert row.payload["adjustments"][-1]["adjustment_id"] == "adj_dsp_001"
        assert row.status == "open"  # linking does not resolve

    resolved = etrm_dispute_resolve(
        payload={
            "dispute_id": dispute_id,
            "resolution": "counterparty issued corrected invoice",
            "resolved_by": "ops_001",
        }
    )
    assert resolved["status"] == "resolved" and resolved["resolution"] == (
        "counterparty issued corrected invoice"
    ), resolved
    with Session(tmp_engine) as session:
        row = session.get(EtrmDispute, dispute_id)
        assert row.status == "resolved" and row.resolved_by == "ops_001"
        assert row.resolved_at

    again = etrm_dispute_resolve(
        payload={"dispute_id": dispute_id, "resolution": "again"}
    )
    assert again["error"] == "etrm_conflict", again

    # link with no supplied id generates one; works on the resolved dispute too.
    generated = etrm_dispute_link_adjustment(payload={"dispute_id": dispute_id})
    assert str(generated["linked_adjustment_id"]).startswith("adj_"), generated

    missing = etrm_dispute_resolve(
        payload={"dispute_id": "dsp_missing", "resolution": "x"}
    )
    assert missing["error"] == "etrm_not_found", missing
