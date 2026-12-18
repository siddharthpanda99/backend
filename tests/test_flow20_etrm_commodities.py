"""FLOWVERIF commodities — ETRM lng/refined/renewable/structured/reports unblock.

Mirrors the Wave-1 coal fix (commits eed8eb2dd / 7431ce604 in common_lib):
the five commodity service modules were unimportable (stale
``EtrmInvalidRequest``/``EtrmUnknownEntity`` from ``errors.py``,
``convert_quantity``/``Quantity`` from ``units.py``, ``GasDayCalendar``
renamed ``MarketCalendar`` in ``calendar.py``), and their ``@node`` wrappers
resolved ``_service_or_error(...)`` -> ``EtrmService`` (no commodity
methods), so every node returned ``etrm_internal_error``.

Findings encoded honestly (probed 2026-12-15, Backend venv, flags on):

1. **Reports had two further import blockers** beyond the stale names:
   three ``STANDARD_REPORTS`` entries omitted the required ``parameters``
   kwarg (class-body ``TypeError`` at import; their SQL has no bind params,
   so ``parameters={}``), and ``run_report`` did
   ``ReportFormat(format.upper())`` against lowercase enum values
   (``"xlsx"`` …) so *every* format — including the wrapper default
   ``"excel"`` — raised ``ValueError`` -> ``etrm_internal_error``. Fixed
   with a lowercase + ``excel``->``xlsx`` alias in the service.
2. **Refined ``create_cargo``** was scalar-only while the
   ``etrm_refined_cargo_lifecycle`` subflow passes a single ``payload``
   object (``TypeError: unexpected keyword 'payload'``) — fixed coal-style
   with a ``payload=`` unpack. LNG's entry is already payload-style.
3. **``context=`` engine injection is benign here** (probed): the workflow
   engine injects ``context`` only into ``**kwargs`` wrappers
   (``workflows/standard/execution/core.py`` signature filter); payload
   wrappers merge it into the payload dict, the services ignore unknown
   keys, and the create-echo therefore carries a ``context`` key. No strict
   unpack exists on these paths (unlike valuation), so no allowlist was
   added — scalar wrappers are left signature-exact like coal's.
4. **Resolved since (FLOWVERIF limitations pass):** LNG pricing/freight/
   boil-off and refined freight/demurrage/temp-correction are real
   field-derived formulas (``test_flow20_etrm_lngrefined.py``); reports
   execute real SQL (``test_flow20_etrm_reports.py`` — 16/20 execute,
   4 typed-unavailable on absent tables); renewable/structured are real
   arithmetic (``test_flow20_etrm_renewstruct.py``). The commodity
   services are pure in-memory: the tmp SQLite here proves schema
   isolation only, no node path touches the dev DB.

Tmp SQLite only; no live dev-DB writes, no LLM.
"""

from __future__ import annotations

from typing import Any

import pytest
from sqlmodel import create_engine

from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__LNG": "1",
    "ETRM__REFINED": "1",
    "ETRM__RENEWABLE": "1",
    "ETRM__STRUCTURED": "1",
    "ETRM__REPORTING": "1",
}

_LNG_CARGO_PAYLOAD: dict[str, Any] = {
    "spa_id": "spa_probe_001",
    "quantity_mmbtu": "1000000",
    "loading_port": "Ras Laffan",
    "discharge_port": "Rotterdam",
    "laycan_start": "2026-12-01",
    "laycan_end": "2026-12-10",
}

_REFINED_CONTRACT_PAYLOAD: dict[str, Any] = {
    "product_type": "gasoline",
    "grade": "Euro95",
    "quantity_barrels": "500000",
    "price_usd_per_barrel": "85.50",
    "origin": "Rotterdam",
    "destination": "New York",
    "basis": "FOB",
    "incoterms": "FOB Rotterdam",
    "pricing_formula": "dated_brent+diff",
}

_REFINED_CARGO_PAYLOAD: dict[str, Any] = {
    "contract_id": "ct_probe_001",
    "quantity_barrels": 500000,
    "load_port": "Rotterdam",
    "discharge_port": "New York",
    "laycan_start": "2026-12-05",
    "laycan_end": "2026-12-15",
}

_CERT_PAYLOAD: dict[str, Any] = {
    "certificate_type": "REC",
    "vintage": 2026,
    "quantity": "1000",
    "unit": "MWh",
    "registry": "NAR",
    "registry_account": "acc_probe_001",
    "technology": "wind",
    "geography": "ERCOT",
    "methodology": "probe",
    "eligibility": "eligible",
}

_PPA_PAYLOAD: dict[str, Any] = {
    "technology": "wind",
    "capacity_mw": "50",
    "tenor_years": 10,
    "price_usd_per_mwh": "40",
    "price_structure": "fixed",
    "location": "ERCOT",
    "registry": "NAR",
    "vintage": 2026,
}

_DEAL_PAYLOAD: dict[str, Any] = {
    "deal_type": "spark_spread",
    "leg_1": {"commodity": "power", "quantity": "100", "unit": "MWh"},
    "leg_2": {"commodity": "gas", "quantity": "700", "unit": "MMBtu"},
    "heat_rate": "7",
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def tmp_engine(tmp_path, etrm_flags_on):
    """Tmp SQLite only — never the live dev DB.

    The commodity services are pure in-memory (no repository), so this
    proves the schema builds in isolation; nothing here writes dev data.
    """
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_commodities.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    return engine


# ── Import smokes (the Wave-1 blocker class) ────────────────────────────────


def test_all_five_commodity_services_import_and_construct(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.lng import LNGService
    from common_lib.modules.app_builder.usecases.apps.etrm.core.refined import RefinedService
    from common_lib.modules.app_builder.usecases.apps.etrm.core.reports import ReportEngine
    from common_lib.modules.app_builder.usecases.apps.etrm.core.renewable import RenewableService
    from common_lib.modules.app_builder.usecases.apps.etrm.core.structured import StructuredService

    assert LNGService().health()["module"] == "lng"
    assert LNGService().health()["enabled"] is True
    assert RefinedService().health()["module"] == "refined"
    assert RenewableService().health()["module"] == "renewable"
    assert StructuredService().health()["module"] == "structured"
    reports = ReportEngine().health()
    assert reports["module"] == "reports" and reports["available_reports"] > 0


def test_all_five_commodity_node_modules_import(etrm_flags_on):
    # Importing the node modules must not raise (accessors import the
    # service lazily, but the module surface itself must load clean).
    import common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes  # noqa: F401
    import common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.refined_nodes  # noqa: F401
    import common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes  # noqa: F401
    import common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes  # noqa: F401
    import common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes  # noqa: F401


# ── LNG ──────────────────────────────────────────────────────────────────────


def test_lng_create_cargo_real_node_execution(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import etrm_lng_create_cargo

    created = etrm_lng_create_cargo(payload=dict(_LNG_CARGO_PAYLOAD))
    assert created["status"] == "planned", created
    assert created["cargo_id"]
    assert created["payload"]["spa_id"] == "spa_probe_001"


def test_lng_create_cargo_missing_field_refusal_and_context_probe(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import etrm_lng_create_cargo

    refused = etrm_lng_create_cargo(payload={"quantity_mmbtu": "1"})
    assert refused["error"] == "etrm_invalid_argument", refused
    assert refused["code"] == "etrm_invalid_argument"
    assert "spa_id" in refused["message"]
    assert refused["status_hint"] == 400

    # Engine-style context= probe (FINDING #3): payload wrappers merge
    # kwargs into the payload; the service ignores the extra key and the
    # echo carries it. No strict-kwargs crash on this path.
    with_context = etrm_lng_create_cargo(
        payload=dict(_LNG_CARGO_PAYLOAD), context={"trace_id": "t_probe"}
    )
    assert with_context["status"] == "planned", with_context
    assert with_context["cargo_id"]
    assert with_context["payload"]["context"] == {"trace_id": "t_probe"}


def test_lng_calculate_price_not_configured_without_terms(etrm_flags_on):
    """Flipped (LNG solids): hardcoded slope/constant + placeholder removed.
    Without slope/constant terms price is honest not_configured; with terms
    supplied it is real arithmetic (full values in test_flow20_etrm_lngrefined)."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import (
        etrm_lng_calculate_boil_off,
        etrm_lng_calculate_price,
    )

    price = etrm_lng_calculate_price(jcc_price="80", cargo_id="cg_any")
    assert price["status"] == "not_configured", price
    assert price["cargo_id"] == "cg_any", price

    priced = etrm_lng_calculate_price(
        jcc_price="80", cargo_id="cg_any", slope="0.13", constant="0.50"
    )
    assert priced["price_per_mmbtu"] == "10.90", priced  # 0.13*80 + 0.50
    assert priced["cargo_id"] == "cg_any", priced

    boil = etrm_lng_calculate_boil_off(
        initial_quantity_mmbtu="1000", days_in_transit=10
    )
    assert boil["status"] == "not_configured", boil


# ── Refined ──────────────────────────────────────────────────────────────────


def test_refined_create_contract_and_cargo_payload_and_scalars(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.refined_nodes import (
        etrm_refined_create_cargo,
        etrm_refined_create_contract,
    )

    contract = etrm_refined_create_contract(payload=dict(_REFINED_CONTRACT_PAYLOAD))
    assert contract["status"] == "draft", contract
    assert contract["contract_id"]

    # Subflow shape: single payload= object (was TypeError pre-fix).
    cargo = etrm_refined_create_cargo(payload=dict(_REFINED_CARGO_PAYLOAD))
    assert cargo["status"] == "planned", cargo
    assert cargo["cargo_id"]
    assert cargo["payload"]["contract_id"] == "ct_probe_001"

    # Scalar shape still works (named args, payload absent).
    scalar = etrm_refined_create_cargo(
        contract_id="ct_probe_001",
        quantity_barrels=500000,
        load_port="Rotterdam",
        discharge_port="New York",
        laycan_start="2026-12-05",
        laycan_end="2026-12-15",
    )
    assert scalar["status"] == "planned" and scalar["cargo_id"], scalar


def test_refined_create_contract_missing_field_refusal(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.refined_nodes import etrm_refined_create_contract

    refused = etrm_refined_create_contract(payload={"grade": "Euro95"})
    assert refused["error"] == "etrm_invalid_argument", refused
    assert "product_type" in refused["message"]


# ── Renewable ────────────────────────────────────────────────────────────────


def test_renewable_create_certificate_and_ppa_real_executions(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_create_certificate,
        etrm_renewable_create_ppa,
    )

    cert = etrm_renewable_create_certificate(payload=dict(_CERT_PAYLOAD))
    assert cert["status"] == "active", cert
    assert cert["cert_id"]

    ppa = etrm_renewable_create_ppa(payload=dict(_PPA_PAYLOAD))
    assert ppa["status"] == "draft", ppa
    assert ppa["ppa_id"]


def test_renewable_create_certificate_missing_field_refusal(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_create_certificate,
    )

    refused = etrm_renewable_create_certificate(payload={"vintage": 2026})
    assert refused["error"] == "etrm_invalid_argument", refused
    assert "certificate_type" in refused["message"]


# ── Structured ───────────────────────────────────────────────────────────────


def test_structured_create_deal_decompose_and_spark_spread(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_create_deal,
        etrm_structured_decompose_deal,
        etrm_structured_evaluate_spark_spread,
    )

    deal = etrm_structured_create_deal(payload=dict(_DEAL_PAYLOAD))
    assert deal["status"] == "draft", deal
    assert deal["deal_id"]

    # Decompose is stateless: no payload supplied (the created deal is
    # never persisted), so the result is a structured not_configured
    # finding naming the missing payload — not the old empty lists.
    # Real decomposition from a supplied payload is covered in
    # test_flow20_etrm_renewstruct.py.
    decomposed = etrm_structured_decompose_deal(deal_id=deal["deal_id"])
    assert decomposed["deal_id"] == deal["deal_id"], decomposed
    assert decomposed["status"] == "not_configured", decomposed
    assert decomposed["components"], decomposed
    assert decomposed["components"][0]["status"] == "not_configured"
    assert decomposed["components"][0]["missing"] == ["payload"]
    assert decomposed["cash_flows"] == [] and decomposed["risk_factors"] == []

    # Spark spread is real arithmetic: 60 - 3*7 - 2 = 37.
    spread = etrm_structured_evaluate_spark_spread(
        deal_id=deal["deal_id"], power_price="60", gas_price="3", heat_rate="7", vom="2"
    )
    assert spread["spark_spread"] == "37" and spread["currency"] == "USD/MWh", spread


def test_structured_create_deal_missing_leg_refusal(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_create_deal,
    )

    refused = etrm_structured_create_deal(payload={"deal_type": "spark_spread"})
    assert refused["error"] == "etrm_invalid_argument", refused
    assert "leg_1" in refused["message"]


# ── Reports ──────────────────────────────────────────────────────────────────


def test_report_list_get_and_run_real_executions(tmp_engine, monkeypatch):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import (
        etrm_report_get_definition,
        etrm_report_list_reports,
        etrm_report_run,
    )

    listed = etrm_report_list_reports()
    assert "trading_blotter" in listed, listed
    # Regression for the class-body TypeError: invoice_ageing now loads
    # with parameters={} (its SQL has no bind params).
    assert listed["invoice_ageing"]["parameters"] == {}

    definition = etrm_report_get_definition(report_id="trading_blotter")
    assert definition["report_id"] == "trading_blotter", definition
    assert definition["parameters"] == {
        "report_date": {"type": "date", "required": True}
    }

    # Default wrapper format "excel" must run (was ValueError -> 500).
    # Real SQL execution against the tmp engine (deterministic empty DB):
    # blotter executes for real and legitimately returns zero rows.
    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository

    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: tmp_engine)
    run = etrm_report_run(
        report_id="trading_blotter", parameters={"report_date": "2026-11-20"}
    )
    assert run["status"] == "completed", run
    assert run["report_id"] == "trading_blotter"
    assert run.get("execution_status") == "executed", run
    assert run["row_count"] == 0 and run["data"] == []

    csv_run = etrm_report_run(
        report_id="trading_blotter",
        parameters={"report_date": "2026-11-20"},
        format="csv",
    )
    assert csv_run["status"] == "completed", csv_run


def test_report_run_refusals_are_structured_not_crashes(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.reporting_nodes import etrm_report_run

    missing = etrm_report_run(report_id="trading_blotter", parameters={})
    assert missing["error"] == "etrm_missing_data", missing
    assert "report_date" in missing["message"], missing
    assert missing.get("details", {}).get("fields") == ["report_date"], missing

    unknown = etrm_report_run(report_id="no_such_report", parameters={})
    assert unknown["error"] == "etrm_not_found", unknown
    assert "Unknown report: no_such_report" in unknown["message"], unknown
