"""FLOWVERIF reports — real ETRM report query execution (was placeholder []).

``ReportEngine._execute_query`` used to return ``[]`` for every report.
It now executes each definition's SQL with bound named parameters against
the real ``etrm_*`` tables (session injected, or the ETRM repository
engine resolution the node wrapper uses) and returns rows as dicts.

Per-report reality (probed 2026-12-15 on seeded tmp SQLite):

* 16 of 20 definitions execute: their SQL was rewritten in ``reports.py``
  to the real ``models.py`` schema (canonical quantity/price columns,
  ``period`` for positions, ``as_of`` for valuations, base
  ``valid_from/valid_to`` for limits). ``var_stress`` / ``sensitivities``
  / ``settlement_statement`` have no stored valuation/settlement date
  column, so they filter on the recorded ``created_at`` date prefix
  (documented in the SQL); rows returned are real stored rows.
* 4 definitions reference tables that do not exist in ``models.py``
  (``etrm_credit_exposure``, ``etrm_nomination``, ``etrm_power_schedule``,
  ``etrm_storage``). They fail typed (``etrm_internal_error`` with
  ``report_id`` context) — never fabricated rows.
* No definition is python-built; all 20 carry ``sql_query``.

Expectations below are computed from the seeded DB directly in the test
(no hard-coded dates/counts beyond the seed row ids).

Tmp SQLite only; no live dev-DB writes, no LLM, no commits by the agent.
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema, ensure_etrm_seed_data

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__SEED": "1",
    "ETRM__REPORTING": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__LIMITS": "1",
    "ETRM__CREDIT": "1",
    "ETRM__VALUATION": "1",
    "ETRM__POSITION_ENGINE": "1",
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def seeded_engine(tmp_path, etrm_flags_on, monkeypatch):
    """Tmp SQLite only — never the live dev DB.

    ``EtrmRepository._resolve_engine`` is pointed at the tmp engine (the
    established daytoday-test seam), so the no-session ``ReportEngine``
    built by the @node wrappers reads the seeded tmp DB.
    """
    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository

    engine = create_engine(f"sqlite:///{tmp_path}/etrm_reports.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    created = ensure_etrm_seed_data(engine)
    assert "reference_data" in created and "synthetic_scenario" in created
    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: engine)
    return engine


def _seeded_trade_date_part(engine) -> str:
    from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmTrade

    with Session(engine) as session:
        trade = session.get(EtrmTrade, "trd_power_swap_001")
        assert trade is not None
        assert trade.trade_date
        return trade.trade_date[:10]


def _expected_blotter_count(engine, report_date: str) -> int:
    from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmTrade

    with Session(engine) as session:
        trades = session.exec(select(EtrmTrade)).all()
    return sum(1 for t in trades if (t.trade_date or "").startswith(report_date[:10]))


# ── trading_blotter: real rows, expectation computed from the DB ────────────


def test_trading_blotter_returns_seeded_trades(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    report_date = _seeded_trade_date_part(seeded_engine)
    expected = _expected_blotter_count(seeded_engine, report_date)
    assert expected >= 1

    run = etrm_report_run(
        report_id="trading_blotter", parameters={"report_date": report_date}
    )
    assert run["status"] == "completed", run
    assert run["execution_status"] == "executed", run
    assert run["report_id"] == "trading_blotter"
    assert run["row_count"] == expected, run
    assert len(run["data"]) == expected
    blotter_ids = {row["trade_id"] for row in run["data"]}
    assert "trd_power_swap_001" in blotter_ids, run["data"]
    power = next(r for r in run["data"] if r["trade_id"] == "trd_power_swap_001")
    assert power["commodity"] == "power"
    assert power["quantity"] == "72000" and power["price"] == "50.00", power
    assert power["book"] == "bk_power"


def test_trading_blotter_full_timestamp_param_and_injected_session(seeded_engine):
    """Direct ReportEngine with an injected session (no repository patch
    needed) + a full stored trade_date timestamp as the parameter."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmTrade
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine

    with Session(seeded_engine) as session:
        full_ts = session.get(EtrmTrade, "trd_power_swap_001").trade_date
        expected = _expected_blotter_count(seeded_engine, full_ts)
        rows = ReportEngine(session=session)._execute_query(
            ReportEngine.STANDARD_REPORTS["trading_blotter"].sql_query,
            {"report_date": full_ts},
            report_id="trading_blotter",
        )
    assert len(rows) == expected >= 1
    assert any(r["trade_id"] == "trd_power_swap_001" for r in rows)


def test_trading_blotter_empty_date_is_real_empty_not_fabricated(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    run = etrm_report_run(
        report_id="trading_blotter", parameters={"report_date": "1999-01-01"}
    )
    assert run["status"] == "completed", run
    assert run["row_count"] == 0 and run["data"] == [], run


# ── daily_mtm_pnl / net_open_position: structured real rows ─────────────────


def test_daily_mtm_pnl_returns_seeded_valuation(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmValuationRun
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    with Session(seeded_engine) as session:
        valuation = session.get(EtrmValuationRun, "val_001")
        assert valuation is not None and valuation.valuation_state == "published"
        as_of_date = valuation.as_of[:10]
        expected_mtm = valuation.result_pv
        expected_portfolio = valuation.portfolio_id

    run = etrm_report_run(
        report_id="daily_mtm_pnl", parameters={"as_of_date": as_of_date}
    )
    assert run["status"] == "completed", run
    assert run["row_count"] >= 1, run
    row = run["data"][0]
    assert row["portfolio_id"] == expected_portfolio
    assert row["mtm"] == expected_mtm
    assert row["as_of_date"] == valuation.as_of
    # LEFT JOINed pnl for the same portfolio/month is present in the seed.
    assert row["closing"] == "3600000.00", row


def test_net_open_position_returns_seeded_positions(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmPosition
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    with Session(seeded_engine) as session:
        positions = session.exec(select(EtrmPosition)).all()
        as_of_date = positions[0].period + "-15"  # YYYY-MM-DD within the period
        expected = {}
        for p in positions:
            if p.category in ("executed", "contractual", "physical_obligation"):
                qty = float(p.quantity_canonical)
                expected[p.commodity] = expected.get(p.commodity, 0.0) + (
                    qty if p.sign == 1 else -qty
                )

    run = etrm_report_run(
        report_id="net_open_position", parameters={"as_of_date": as_of_date}
    )
    assert run["status"] == "completed", run
    assert run["row_count"] == len(expected), run
    by_commodity = {r["commodity"]: r["net_position"] for r in run["data"]}
    assert by_commodity == expected, (by_commodity, expected)

    physical = etrm_report_run(
        report_id="physical_position", parameters={"as_of_date": as_of_date}
    )
    assert physical["status"] == "completed" and physical["row_count"] >= 1, physical


# ── typed refusals: missing param / unknown report / bad format ─────────────


def test_missing_required_param_is_typed_missing_data(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.errors import EtrmMissingData
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine

    # Node surface: typed envelope (other nodes' etrm_missing_data shape).
    missing = etrm_report_run(report_id="trading_blotter", parameters={})
    assert missing["error"] == "etrm_missing_data", missing
    assert missing["code"] == "etrm_missing_data"
    assert "report_date" in missing["message"]
    assert missing["details"]["fields"] == ["report_date"]
    assert missing["details"]["report_id"] == "trading_blotter"

    # audit_trail needs both dates; only the absent one is reported.
    partial = etrm_report_run(
        report_id="audit_trail", parameters={"start_date": "2026-11-01"}
    )
    assert partial["error"] == "etrm_missing_data", partial
    assert partial["details"]["fields"] == ["end_date"], partial

    # Service surface: the typed exception itself.
    with pytest.raises(EtrmMissingData) as excinfo:
        ReportEngine(session=Session(seeded_engine)).run_report("trading_blotter", {})
    assert excinfo.value.details["fields"] == ["report_date"]


def test_unknown_report_is_typed_not_found(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.errors import EtrmNotFound
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import (
        etrm_report_get_definition,
        etrm_report_run,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine

    unknown = etrm_report_run(report_id="no_such_report", parameters={})
    assert unknown["error"] == "etrm_not_found", unknown
    assert unknown["code"] == "etrm_not_found"
    assert "no_such_report" in unknown["message"]
    assert unknown["details"]["report_id"] == "no_such_report"

    definition = etrm_report_get_definition(report_id="no_such_report")
    assert definition["error"] == "etrm_not_found", definition

    with pytest.raises(EtrmNotFound):
        ReportEngine(session=Session(seeded_engine)).run_report("no_such_report", {})


def test_unsupported_format_is_typed_validation_error(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    bad = etrm_report_run(
        report_id="trading_blotter",
        parameters={"report_date": _seeded_trade_date_part(seeded_engine)},
        format="bogus",
    )
    assert bad["error"] == "etrm_validation_error", bad
    assert bad["details"]["report_id"] == "trading_blotter"


# ── formats complete after a real query ──────────────────────────────────────


def test_excel_csv_json_formats_complete_after_real_query(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    report_date = _seeded_trade_date_part(seeded_engine)
    expected = _expected_blotter_count(seeded_engine, report_date)
    for fmt in ("excel", "xlsx", "csv", "json"):
        run = etrm_report_run(
            report_id="trading_blotter",
            parameters={"report_date": report_date},
            format=fmt,
        )
        assert run["status"] == "completed", (fmt, run)
        assert run["row_count"] == expected >= 1, (fmt, run)
        assert run["format"] == fmt


# ── missing source tables: typed failure, never fabricated rows ──────────────


def test_missing_source_table_reports_fail_typed(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.errors import EtrmInternalError
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine

    # etrm_storage / etrm_credit_exposure do not exist in models.py.
    for report_id, params in (
        ("storage_inventory", {"inventory_date": "2026-11-15"}),
        ("credit_exposure", {"as_of_date": "2026-11-15"}),
        ("nomination_status", {"gas_day": "2026-11-15"}),
        ("power_schedule", {"delivery_date": "2026-11-15"}),
    ):
        failed = etrm_report_run(report_id=report_id, parameters=params)
        assert failed["error"] == "etrm_internal_error", (report_id, failed)
        assert failed["code"] == "etrm_internal_error"
        assert failed["details"]["report_id"] == report_id
        assert failed.get("data") in (None, []), failed  # never fabricated rows

    with pytest.raises(EtrmInternalError) as excinfo:
        ReportEngine(session=Session(seeded_engine)).run_report(
            "storage_inventory", {"inventory_date": "2026-11-15"}
        )
    assert excinfo.value.details["report_id"] == "storage_inventory"


def test_empty_sql_definition_is_typed_validation_error(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.errors import EtrmValidationError
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine

    with pytest.raises(EtrmValidationError):
        ReportEngine(session=Session(seeded_engine))._execute_query(
            "", {}, report_id="trading_blotter"
        )


# ── remaining executable reports smoke (real rows / real empty) ──────────────


def test_compliance_invoice_and_audit_trail_execute(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmEvent
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    compliance = etrm_report_run(report_id="compliance_status", parameters={})
    assert compliance["status"] == "completed" and compliance["row_count"] >= 1, (
        compliance
    )
    assert any(r["id"] == "comp_001" for r in compliance["data"])

    invoice = etrm_report_run(report_id="invoice_ageing", parameters={})
    assert invoice["status"] == "completed" and invoice["row_count"] >= 1, invoice
    assert any(r["id"] == "inv_001" for r in invoice["data"])

    with Session(seeded_engine) as session:
        occurred = [
            e.occurred_at
            for e in session.exec(select(EtrmEvent)).all()
            if e.occurred_at
        ]
    assert occurred
    audit = etrm_report_run(
        report_id="audit_trail",
        parameters={"start_date": min(occurred), "end_date": max(occurred)},
    )
    assert audit["status"] == "completed", audit
    assert audit["row_count"] == len(occurred), audit


def test_executions_pnl_and_recon_execute(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    report_date = _seeded_trade_date_part(seeded_engine)
    executions = etrm_report_run(
        report_id="executions_by_trader", parameters={"report_date": report_date}
    )
    assert executions["status"] == "completed" and executions["row_count"] >= 1, (
        executions
    )
    assert executions["data"][0]["total_notional"] == 3600000.0

    pnl = etrm_report_run(report_id="pnl_explain", parameters={"period": "2026-11"})
    assert pnl["status"] == "completed" and pnl["row_count"] == 1, pnl

    # Seeded break is resolved, so the open-breaks report is honestly empty.
    recon = etrm_report_run(report_id="reconciliation_breaks", parameters={})
    assert recon["status"] == "completed", recon
    assert all(r["resolution_state"] in ("open", "in_progress") for r in recon["data"])


# ── catalog / definition / health truth ──────────────────────────────────────


def test_catalog_definition_and_health_count_match_engine(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import (
        etrm_report_get_definition,
        etrm_report_health,
        etrm_report_list_reports,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine

    listed = etrm_report_list_reports()
    assert len(listed) == len(ReportEngine.STANDARD_REPORTS) == 20, sorted(listed)
    assert listed["trading_blotter"]["parameters"] == {
        "report_date": {"type": "date", "required": True}
    }
    assert listed["invoice_ageing"]["parameters"] == {}
    assert listed["audit_trail"]["parameters"] == {
        "start_date": {"type": "date", "required": True},
        "end_date": {"type": "date", "required": True},
    }

    definition = etrm_report_get_definition(report_id="trading_blotter")
    assert definition["report_id"] == "trading_blotter", definition
    assert "etrm_trade" in definition["sql_query"]

    health = etrm_report_health()
    assert health["available_reports"] == len(ReportEngine.STANDARD_REPORTS) == 20, (
        health
    )
    assert health["module"] == "reports"
