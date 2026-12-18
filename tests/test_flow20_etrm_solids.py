"""FLOWVERIF solids — ETRM scaffold replacements are real (limitations fix #1).

Covers the previously-scaffolded nodes now wired to real code:

1. LIMITS — ``etrm.limit.define`` persists to the new ``etrm_limit`` SQLModel
   table; ``check_pre_trade`` computes real utilisation/decision (block /
   warn / pass) from a persisted or payload limit; override request creates
   a pending ``etrm_limit_override`` row and approval requires an approver
   identity and mutates the row.
2. CREDIT — ``etrm.credit.check_pre_trade`` / ``calculate_utilisation`` /
   ``define_limit`` wired to the pure ``credit`` predicates.
3. RECON — ``etrm.reconciliation.run`` / ``detect_break`` wired to the pure
   ``etrm.reconciliation`` engine; mismatches persist append-only rows to
   the existing ``etrm_reconciliation_break`` table; ``etrm.dispute.open``
   persists a dispute row to ``etrm_dispute`` linked to the break
   (FLOWVERIF peripherals added that table).
4. COAL — freight/demurrage/despatch/CV real arithmetic from supplied
   fields; missing rate/quantity -> structured ``not_configured`` finding
   (never literal "0"); tolerance finalisation blocks outside tolerance.
5. INVOICE — validate/issue amount gate vs settlement amount when present.

Tmp SQLite only; node-level persistence is pointed at the tmp engine by
patching ``EtrmRepository._resolve_engine`` (the data_storage port seam).
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import Session, create_engine

from common_lib.modules.app_builder.usecases.apps.etrm.core.models import (
    EtrmLimit,
    EtrmLimitOverride,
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
    "ETRM__INVOICE": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__COAL": "1",
    "ETRM__SETTLEMENT": "1",
}

_LIMIT = "5000000"
_BREACH = "9900000"


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def tmp_engine(tmp_path, etrm_flags_on, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_solids.db")
    created = ensure_etrm_schema(engine)
    assert "etrm_limit" in created and "etrm_limit_override" in created
    assert "etrm_reconciliation_break" in created
    assert "etrm_dispute" in created and len(created) == 22  # FLOWVERIF peripherals
    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: engine)
    return engine


# ── 1+2. Limits & credit ─────────────────────────────────────────────────────


def test_limit_define_persists_and_persisted_check_blocks(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.limit_nodes import (
        etrm_limit_check_pre_trade,
        etrm_limit_define,
    )

    defined = etrm_limit_define(
        payload={
            "counterparty": "cp_solids",
            "book": "bk_solids",
            "limit": _LIMIT,
            "warn_threshold": "0.8",
        }
    )
    assert defined["persisted"] is True, defined
    assert defined["limit_value"] == _LIMIT
    assert str(defined["id"]).startswith("lim_")
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimit, defined["id"])
        assert row is not None and row.limit_value == _LIMIT
        assert row.counterparty_id == "cp_solids" and row.book_id == "bk_solids"

    # No explicit limit in payload -> persisted limit resolved.
    breaching = etrm_limit_check_pre_trade(
        payload={
            "counterparty": "cp_solids",
            "book": "bk_solids",
            "exposure_after": _BREACH,
        }
    )
    assert breaching["decision"] == "block" and breaching["blocked"] is True, breaching
    assert breaching["exceeded"] is True and breaching["utilisation"] == "1.98"
    assert breaching["limit_source"] == "persisted"
    assert breaching["limit_id"] == defined["id"]

    warn = etrm_limit_check_pre_trade(
        payload={
            "counterparty": "cp_solids",
            "book": "bk_solids",
            "exposure_after": "4500000",
        }
    )
    assert warn["decision"] == "warn" and warn["warned"] is True, warn

    passing = etrm_limit_check_pre_trade(
        payload={
            "counterparty": "cp_solids",
            "book": "bk_solids",
            "exposure_after": "1000000",
        }
    )
    assert passing["decision"] == "pass" and passing["blocked"] is False, passing


def test_limit_override_flow_requires_approver_and_mutates(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.limit_nodes import (
        etrm_limit_approve_override,
        etrm_limit_request_override,
    )

    requested = etrm_limit_request_override(
        payload={
            "counterparty": "cp_solids",
            "book": "bk_solids",
            "limit": _LIMIT,
            "exposure_after": _BREACH,
            "reason": "hedge",
            "author": "trader_001",
        }
    )
    assert requested["persisted"] is True and requested["status"] == "pending", (
        requested
    )
    override_id = requested["override_id"]
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimitOverride, override_id)
        assert row is not None and row.status == "pending"
        assert row.requested_by == "trader_001" and row.reason == "hedge"

    refused = etrm_limit_approve_override(payload={"override_id": override_id})
    assert refused["error"] == "etrm_permission_denied", refused

    approved = etrm_limit_approve_override(
        payload={"override_id": override_id, "approver": "risk_mgr_001"}
    )
    assert (
        approved["status"] == "approved" and approved["approver"] == "risk_mgr_001"
    ), approved
    assert approved["approved_at"]
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimitOverride, override_id)
        assert row.status == "approved" and row.approver == "risk_mgr_001"

    again = etrm_limit_approve_override(
        payload={"override_id": override_id, "approver": "risk_mgr_001"}
    )
    assert again["error"] == "etrm_conflict", again


def test_credit_nodes_real_exceeded_and_define(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.credit_nodes import (
        etrm_credit_calculate_utilisation,
        etrm_credit_check_pre_trade,
        etrm_credit_define_limit,
    )

    util = etrm_credit_calculate_utilisation(
        payload={"exposure": _BREACH, "limit": _LIMIT}
    )
    assert util["exceeded"] is True and util["utilisation"] == "1.98", util

    check = etrm_credit_check_pre_trade(
        payload={"exposure_after": _BREACH, "limit": _LIMIT}
    )
    assert check["exceeded"] is True and check["decision"] == "block", check
    assert check["utilisation"] == "1.98"

    passing = etrm_credit_check_pre_trade(
        payload={"exposure_after": "1000000", "limit": _LIMIT}
    )
    assert passing["exceeded"] is False and passing["decision"] == "pass", passing

    defined = etrm_credit_define_limit(
        payload={"counterparty": "cp_credit", "book": "bk_credit", "limit": _LIMIT}
    )
    assert defined["persisted"] is True and defined["limit_type"] == "credit", defined
    with Session(tmp_engine) as session:
        row = session.get(EtrmLimit, defined["id"])
        assert row is not None and row.limit_type == "credit"


# ── 3. Reconciliation & dispute ──────────────────────────────────────────────

_LEVEL = "contract_settlement_vs_invoice"


def _records(amount_right: str, *, right_key: str = "amount"):
    left = [
        {"settlement_id": "stl_001", "invoice_id": "inv_001", "amount": "3600000.00"}
    ]
    right = [
        {"settlement_id": "stl_001", "invoice_id": "inv_001", right_key: amount_right}
    ]
    return left, right


def test_recon_nodes_matched_mismatch_and_persisted_breaks(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reconciliation_nodes import (
        etrm_dispute_open,
        etrm_reconciliation_detect_break,
        etrm_reconciliation_list_breaks,
        etrm_reconciliation_run,
    )

    left, right = _records("3600000.00", right_key="net_amount")
    matched = etrm_reconciliation_run(
        payload={"level": _LEVEL, "left": left, "right": right}
    )
    assert matched["matched"] == 1 and matched["breaks"] == [], matched
    assert matched["persisted_break_ids"] == []

    left, right = _records("3500000.00")
    refused = etrm_reconciliation_run(
        payload={"level": _LEVEL, "left": left, "right": right}
    )
    assert refused["matched"] == 0 and len(refused["breaks"]) == 1, refused
    brk = refused["breaks"][0]
    assert brk["amount_difference"] == "100000.00" and brk["resolution_state"] == "open"
    assert refused["persisted_break_ids"] == [brk["id"]]

    with Session(tmp_engine) as session:
        rows = list(
            session.exec(__import__("sqlmodel").select(EtrmReconciliationBreak)).all()
        )
        assert len(rows) == 1 and rows[0].id == brk["id"]

    listed = etrm_reconciliation_list_breaks(payload={"level": _LEVEL})
    assert listed["count"] == 1 and listed["breaks"][0]["id"] == brk["id"]

    detect = etrm_reconciliation_detect_break(
        payload={"level": _LEVEL, "left": left[0], "right": right[0]}
    )
    assert detect["matched"] is False and detect["break"] is not None, detect
    assert detect["break"]["amount_difference"] == "100000.00"

    dispute = etrm_dispute_open(
        payload={
            "invoice_id": "inv_001",
            "kind": "invoice",
            "reason": "mismatch",
            "break": brk,
        }
    )
    assert dispute["status"] == "open" and dispute["linked_break_id"] == brk["id"], (
        dispute
    )
    assert dispute["amount_difference"] == "100000.00"
    assert dispute["persisted"] is True  # etrm_dispute table (FLOWVERIF peripherals)
    assert str(dispute["dispute_id"]).startswith("dsp_")


# ── 4. Coal ──────────────────────────────────────────────────────────────────


def test_coal_freight_demurrage_despatch_cv_values(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.coal_nodes import (
        etrm_coal_calculate_cv_conversion,
        etrm_coal_calculate_demurrage,
        etrm_coal_calculate_despatch,
        etrm_coal_calculate_freight,
    )

    freight = etrm_coal_calculate_freight(
        cargo_id="cg_solids",
        charter_party={
            "rate": "10",
            "quantity_tonnes": "50000",
            "port_costs": "1000",
            "canal_fees": "500",
        },
    )
    assert freight["freight_usd"] == "501500.00", freight  # 10*50000+1000+500

    freight_nc = etrm_coal_calculate_freight(
        cargo_id="cg_solids", charter_party={"rate": "10"}
    )
    assert freight_nc["status"] == "not_configured", freight_nc
    assert (
        "freight_usd" not in freight_nc and "quantity_tonnes" in freight_nc["missing"]
    )

    demurrage = etrm_coal_calculate_demurrage(
        cargo_id="cg_solids",
        laytime_allowed=48,
        laytime_used=60,
        demurrage_rate="10000",
    )
    assert demurrage["demurrage_usd"] == "120000.00", demurrage  # 12h * 10000
    assert demurrage["excess_laytime_hours"] == "12"

    no_excess = etrm_coal_calculate_demurrage(
        cargo_id="cg_solids",
        laytime_allowed=48,
        laytime_used=48,
        demurrage_rate="10000",
    )
    assert no_excess["demurrage_usd"] == "0.00" and no_excess["status"] == "calculated"

    despatch = etrm_coal_calculate_despatch(
        cargo_id="cg_solids", laytime_saved=10, despatch_rate="5000"
    )
    assert despatch["despatch_usd"] == "50000.00", despatch

    cv_nc = etrm_coal_calculate_cv_conversion(cv_kcal_kg="6000", cargo_id="cg_solids")
    assert cv_nc["status"] == "not_configured" and "energy_mmbtu" not in cv_nc, cv_nc

    cv = etrm_coal_calculate_cv_conversion(
        cv_kcal_kg="6000", cargo_id="cg_solids", quantity_tonnes="50000"
    )
    assert cv["energy_mmbtu"] == "1190495.0872", cv  # 50000*1000*6000/251996, 4dp


def test_coal_tolerance_blocks_outside_and_passes_inside(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.coal_nodes import (
        etrm_coal_finalise_quantity_quality,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.physical_nodes import etrm_cargo_apply_tolerance

    blocked = etrm_coal_finalise_quantity_quality(
        cargo_id="cg_solids",
        final_quantity="30000",
        quality_cert={"loaded_quantity": "50000", "tolerance": "0.005"},
    )
    assert blocked["status"] == "blocked_tolerance", blocked
    assert blocked["tolerance_check"]["blocked"] is True
    assert blocked["tolerance_check"]["allowed_difference"] == "250.000"

    inside = etrm_coal_finalise_quantity_quality(
        cargo_id="cg_solids",
        final_quantity="49800",
        quality_cert={"loaded_quantity": "50000", "tolerance": "0.005"},
    )
    assert inside["status"] == "quantity_final", inside
    assert inside["tolerance_check"]["within_tolerance"] is True

    unchecked = etrm_coal_finalise_quantity_quality(
        cargo_id="cg_solids", final_quantity="49800", quality_cert={"cv": 5950}
    )
    assert unchecked["status"] == "quantity_final", unchecked

    tol = etrm_cargo_apply_tolerance(
        payload={"loaded": "50000", "discharged": "30000", "tolerance": "0.005"}
    )
    assert tol["blocked"] is True and tol["status"] == "outside_tolerance", tol
    tol_nc = etrm_cargo_apply_tolerance(
        payload={"loaded": "50000", "discharged": "49800"}
    )
    assert (
        tol_nc["status"] == "not_configured" and tol_nc["within_tolerance"] is None
    ), tol_nc


# ── 5. Invoice amount gate ───────────────────────────────────────────────────


def _invoice(total: str, settlement_amount: str | None = None) -> dict[str, Any]:
    inv: dict[str, Any] = {
        "id": "inv_solids",
        "invoice_state": "draft",
        "total": total,
        "currency": "USD",
        "paid": False,
    }
    if settlement_amount is not None:
        inv["settlement_amount"] = settlement_amount
    return inv


def test_invoice_amount_gate_blocks_mismatch_passes_match(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.invoice_nodes import (
        etrm_invoice_issue,
        etrm_invoice_validate,
    )

    blocked = etrm_invoice_validate(
        payload={"invoice": _invoice("3500000.00", "3600000.00")}
    )
    assert blocked["error"] == "etrm_validation_error", blocked
    assert blocked["details"]["invoice_total"] == "3500000.00"
    assert blocked["details"]["settlement_amount"] == "3600000.00"
    assert blocked["details"]["difference"] == "-100000.00"

    blocked_issue = etrm_invoice_issue(
        payload={"invoice": _invoice("3500000.00", "3600000.00")}
    )
    assert blocked_issue["error"] == "etrm_validation_error", blocked_issue

    passed = etrm_invoice_validate(
        payload={"invoice": _invoice("3600000.00", "3600000.00")}
    )
    assert passed["invoice"]["invoice_state"] == "validated", passed

    # Gate inactive when no settlement amount is carried (pass-case unchanged).
    ungated = etrm_invoice_validate(payload={"invoice": _invoice("3500000.00")})
    assert ungated["invoice"]["invoice_state"] == "validated", ungated
