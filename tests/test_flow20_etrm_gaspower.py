"""FLOWVERIF gas/power — ETRM gas + power steps are REAL (pure formulas).

Covers the previously capability()-scaffolded nodes now wired to the pure
engines in ``common_lib/modules/app_builder/usecases/apps/etrm/core/gas.py`` / ``power.py``:

GAS (flow fields from ``etrm_daytoday_gas_nomination``):
  build_nomination -> validate_nomination -> submit_nomination ->
  record_ack (drafted -> submitted -> acknowledged) -> calculate_imbalance
  (``measured - nominated``) -> calculate_cash_out (``imbalance x
  cash_out_price``; missing price -> structured ``not_configured``).

POWER (flow fields from ``etrm_daytoday_power_bidding``):
  load_forecasts (points [{period, mw}]) -> prepare_bids (forecast MW x
  price/price_curve -> bid stack) -> submit_bids -> ingest_awards ->
  reconcile_awards (``awarded_mw - bid_mw``) -> calculate_deviation
  (``actual_mw - scheduled_mw``) -> apply_imbalance_pricing
  (``deviation_mwh x imbalance_price``; missing price -> ``not_configured``).

Tmp SQLite only (schema ensured on a tmp engine; the pure engines need no
DB). Flags on via env; node calls are direct (solids-test pattern).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlmodel import create_engine

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__GAS": "1",
    "ETRM__POWER": "1",
}

_NOMINATION = {
    "nomination_id": "nom_gp_1",
    "gas_day": "2026-12-16",
    "pipeline": "pipe_x",
    "shipper": "shipper1",
    "receipt_point": "rp1",
    "delivery_point": "dp1",
    "quantity": "1000",
    "unit": "MMBtu",
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def tmp_engine(tmp_path, etrm_flags_on, monkeypatch):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import (
        EtrmRepository,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import (
        ensure_etrm_schema,
    )

    engine = create_engine(f"sqlite:///{tmp_path}/etrm_gaspower.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: engine)
    return engine


# ── GAS: nomination lifecycle with numeric assertions ────────────────────────


def test_gas_nomination_lifecycle_real_arithmetic(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.gas_nodes import (
        etrm_gas_build_nomination,
        etrm_gas_calculate_cash_out,
        etrm_gas_calculate_imbalance,
        etrm_gas_record_ack,
        etrm_gas_submit_nomination,
        etrm_gas_validate_nomination,
    )

    built = etrm_gas_build_nomination(payload=dict(_NOMINATION))
    assert "error" not in built, built
    assert built["nomination_id"] == "nom_gp_1"
    assert built["quantity"] == "1000" and built["unit"] == "MMBtu"
    assert built["nomination_state"] == "drafted" and built["state"] == "drafted"

    verdict = etrm_gas_validate_nomination(payload={"nomination": dict(built)})
    assert verdict["valid"] is True and verdict["findings"] == [], verdict
    # No capacity field on the nomination: checked honestly, not invented.
    assert verdict["checks"]["capacity"]["status"] == "not_configured", verdict

    submitted = etrm_gas_submit_nomination(payload={"nomination": dict(built)})
    assert submitted["nomination_state"] == "submitted", submitted

    acked = etrm_gas_record_ack(
        payload={"nomination": dict(submitted), "ack_id": "ack1", "status": "confirmed"}
    )
    assert acked["nomination_state"] == "acknowledged", acked
    assert acked["ack_id"] == "ack1" and acked["ack_status"] == "confirmed", acked

    # imbalance = measured - nominated = 975 - 1000 = -25 (allocated distinct).
    imbalance = etrm_gas_calculate_imbalance(
        payload={
            "nomination_id": "nom_gp_1",
            "nominated": "1000",
            "allocated": "980",
            "measured": "975",
        }
    )
    assert (
        imbalance["imbalance_quantity"]
        == str(Decimal("975") - Decimal("1000"))
        == "-25"
    )
    assert imbalance["allocated_delta"] == "-20"  # 980 - 1000, reported distinctly
    assert imbalance["imbalance_value"] is None
    assert imbalance["value_status"] == "not_configured", imbalance

    # cash_out = imbalance x cash_out_price = -25 x 3.50 = -87.50
    cash_out = etrm_gas_calculate_cash_out(
        payload={
            "nomination_id": "nom_gp_1",
            "imbalance": imbalance["imbalance_quantity"],
            "cash_out_price": "3.50",
            "currency": "USD",
        }
    )
    assert cash_out["status"] == "calculated", cash_out
    assert cash_out["cash_out_value"] == "-87.50", cash_out


def test_gas_pure_imbalance_value_with_price_and_validation(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core import gas as gas_pure
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.gas_nodes import (
        etrm_gas_validate_nomination,
    )

    valued = gas_pure.calculate_imbalance(
        {"nominated": "1000", "measured": "975", "cash_out_price": "3.50"}
    )
    assert valued["imbalance"] == "-25" and valued["imbalance_value"] == "-87.50", (
        valued
    )
    assert valued["value_status"] == "calculated"

    # Capacity check fires only when a capacity field is supplied.
    over = etrm_gas_validate_nomination(
        payload={"nomination": {**_NOMINATION, "capacity": "900"}}
    )
    assert over["valid"] is False, over
    assert over["checks"]["capacity"]["within_capacity"] is False, over
    assert any(f["field"] == "quantity" for f in over["findings"]), over


def test_gas_not_configured_and_typed_refusals(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.gas_nodes import (
        etrm_gas_build_nomination,
        etrm_gas_calculate_cash_out,
        etrm_gas_record_ack,
        etrm_gas_submit_nomination,
    )

    # Missing commercial price -> structured not_configured, never invented.
    nc = etrm_gas_calculate_cash_out(
        payload={"nomination_id": "nom_gp_1", "imbalance": "-25"}
    )
    assert nc["status"] == "not_configured" and nc["cash_out_value"] is None, nc
    assert nc["missing"] == ["cash_out_price"], nc

    # Missing imbalance -> typed missing-data envelope.
    missing = etrm_gas_calculate_cash_out(payload={"nomination_id": "nom_gp_1"})
    assert missing["code"] == "etrm_missing_data", missing

    # Build without quantity/point/day fields -> typed missing-data envelope.
    bad_build = etrm_gas_build_nomination(payload={"nomination_id": "nom_bad"})
    assert bad_build["code"] == "etrm_missing_data", bad_build
    assert set(bad_build["details"]["fields"]) == {
        "gas_day",
        "receipt_point",
        "delivery_point",
        "quantity",
    }

    built = etrm_gas_build_nomination(payload=dict(_NOMINATION))

    # record_ack on a drafted (never submitted) nomination -> conflict.
    early_ack = etrm_gas_record_ack(payload={"nomination": dict(built), "ack_id": "a1"})
    assert early_ack["code"] == "etrm_conflict", early_ack
    assert early_ack["details"]["current_state"] == "drafted", early_ack

    submitted = etrm_gas_submit_nomination(payload={"nomination": dict(built)})
    # Double submit -> conflict (invalid transition).
    again = etrm_gas_submit_nomination(payload={"nomination": dict(submitted)})
    assert again["code"] == "etrm_conflict", again
    assert again["details"]["current_state"] == "submitted", again

    # Submit a dict with no state at all -> typed missing-data refusal.
    stateless = etrm_gas_submit_nomination(payload={"nomination_id": "nom_gp_1"})
    assert stateless["code"] == "etrm_missing_data", stateless


# ── POWER: bid stack + deviation charge arithmetic ───────────────────────────


def test_power_bidding_lifecycle_real_arithmetic(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.power_nodes import (
        etrm_power_apply_imbalance_pricing,
        etrm_power_calculate_deviation,
        etrm_power_ingest_awards,
        etrm_power_load_forecasts,
        etrm_power_prepare_bids,
        etrm_power_reconcile_awards,
        etrm_power_submit_bids,
    )

    forecasts = etrm_power_load_forecasts(
        payload={
            "series_id": "pow_gp",
            "delivery_date": "2026-12-16",
            "points": [{"period": "2026-12-16T00:00", "mw": "50"}],
        }
    )
    assert forecasts["status"] == "loaded" and forecasts["total_mw"] == "50", forecasts
    assert forecasts["points"] == [{"period": "2026-12-16T00:00", "mw": "50"}], (
        forecasts
    )

    # Bid stack from forecast MW x price_curve: 50 MW x 52.50 $/MWh = 2625.00 $/h.
    prepared = etrm_power_prepare_bids(
        payload={
            "bid_batch_id": "bid_gp_1",
            "delivery_date": "2026-12-16",
            "points": [{"period": "2026-12-16T00:00", "mw": "50"}],
            "price_curve": [{"period": "2026-12-16T00:00", "price": "52.50"}],
        }
    )
    assert prepared["bid_state"] == "prepared" and prepared["total_mw"] == "50", (
        prepared
    )
    assert prepared["bids"][0]["value_per_hour"] == "2625.00", prepared
    assert prepared["price_status"] == "calculated", prepared

    submitted = etrm_power_submit_bids(payload={"bid_batch": dict(prepared)})
    assert submitted["bid_state"] == "submitted", submitted

    awarded = etrm_power_ingest_awards(
        payload={
            "bid_batch": dict(submitted),
            "awards": [
                {
                    "bid_id": "b1",
                    "period": "2026-12-16T00:00",
                    "awarded_mw": "50",
                    "clearing_price": "52.50",
                }
            ],
        }
    )
    assert awarded["bid_state"] == "awarded", awarded
    assert awarded["total_awarded_mw"] == "50", awarded
    assert awarded["awards"][0]["value_per_hour"] == "2625.00", awarded

    reconciled = etrm_power_reconcile_awards(
        payload={
            "bid_batch_id": "bid_gp_1",
            "bids": [{"bid_id": "b1", "period": "2026-12-16T00:00", "mw": "50"}],
            "awards": [{"bid_id": "b1", "awarded_mw": "50"}],
        }
    )
    assert reconciled["reconciled"] is True and reconciled["status"] == "reconciled", (
        reconciled
    )
    assert reconciled["items"][0]["delta_mw"] == "0", reconciled

    # deviation = actual - scheduled = 48 - 50 = -2 MW; x1h = -2 MWh.
    deviation = etrm_power_calculate_deviation(
        payload={
            "period": "2026-12-16T00:00",
            "scheduled_mw": "50",
            "actual_mw": "48",
            "hours": "1",
        }
    )
    assert deviation["deviation_mw"] == "-2", deviation
    assert (
        deviation["deviation_mwh"] == "-2" and deviation["mwh_status"] == "calculated"
    ), deviation

    # charge = deviation_mwh x imbalance_price = -2 x 60.00 = -120.00
    pricing = etrm_power_apply_imbalance_pricing(
        payload={"deviation_mwh": "-2", "imbalance_price": "60.00", "currency": "USD"}
    )
    assert pricing["status"] == "calculated", pricing
    assert pricing["deviation_charge"] == "-120.00", pricing


def test_power_variance_and_not_configured_paths(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.power_nodes import (
        etrm_power_apply_imbalance_pricing,
        etrm_power_calculate_deviation,
        etrm_power_prepare_bids,
        etrm_power_reconcile_awards,
    )

    # Awarded (48) vs bid (50): delta = -2, variances found.
    variance = etrm_power_reconcile_awards(
        payload={
            "bid_batch_id": "bid_gp_2",
            "bids": [{"bid_id": "b1", "mw": "50"}],
            "awards": [{"bid_id": "b1", "awarded_mw": "48"}],
        }
    )
    assert (
        variance["reconciled"] is False and variance["status"] == "variances_found"
    ), variance
    assert variance["items"][0]["delta_mw"] == "-2", variance
    assert variance["total_delta_mw"] == "-2", variance

    # No bid quantities supplied -> delta cannot be computed (not invented).
    nc_recon = etrm_power_reconcile_awards(
        payload={
            "bid_batch_id": "bid_gp_2",
            "awards": [{"bid_id": "b1", "awarded_mw": "50"}],
        }
    )
    assert nc_recon["status"] == "not_configured" and nc_recon["missing"] == ["bids"], (
        nc_recon
    )

    # Bids without any price field/curve -> entries prepared, values not computed.
    nc_bids = etrm_power_prepare_bids(
        payload={"bids": [{"period": "2026-12-16T00:00", "mw": "50"}]}
    )
    assert nc_bids["price_status"] == "not_configured", nc_bids
    assert nc_bids["missing_prices"] == ["2026-12-16T00:00"], nc_bids
    assert (
        nc_bids["bids"][0]["price"] is None
        and nc_bids["bids"][0]["value_per_hour"] is None
    )

    # Deviation MW without hours/MWh fields -> MWh not_configured (no invented duration).
    dev = etrm_power_calculate_deviation(
        payload={"period": "2026-12-16T00:00", "scheduled_mw": "50", "actual_mw": "48"}
    )
    assert dev["deviation_mw"] == "-2" and dev["deviation_mwh"] is None, dev
    assert dev["mwh_status"] == "not_configured", dev

    # Pricing without a price field -> structured not_configured finding.
    nc_pricing = etrm_power_apply_imbalance_pricing(payload={"deviation_mwh": "-2"})
    assert (
        nc_pricing["status"] == "not_configured"
        and nc_pricing["deviation_charge"] is None
    )
    assert nc_pricing["missing"] == ["imbalance_price"], nc_pricing


def test_power_typed_refusals(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.power_nodes import (
        etrm_power_calculate_deviation,
        etrm_power_ingest_awards,
        etrm_power_prepare_bids,
        etrm_power_submit_bids,
    )

    prepared = etrm_power_prepare_bids(
        payload={
            "bid_batch_id": "bid_gp_3",
            "bids": [{"period": "p1", "mw": "10", "price": "40"}],
        }
    )
    assert prepared["bid_state"] == "prepared", prepared

    # Awards into a merely-prepared batch -> conflict (must submit first).
    early = etrm_power_ingest_awards(
        payload={
            "bid_batch": dict(prepared),
            "awards": [{"bid_id": "b1", "awarded_mw": "10"}],
        }
    )
    assert early["code"] == "etrm_conflict", early

    submitted = etrm_power_submit_bids(payload={"bid_batch": dict(prepared)})
    assert submitted["bid_state"] == "submitted", submitted

    # Double submit -> conflict (invalid transition).
    again = etrm_power_submit_bids(payload={"bid_batch": dict(submitted)})
    assert again["code"] == "etrm_conflict", again
    assert again["details"]["current_state"] == "submitted", again

    # Deviation without scheduled/actual fields -> typed missing data.
    missing = etrm_power_calculate_deviation(payload={"period": "p1"})
    assert missing["code"] == "etrm_missing_data", missing


def test_gas_power_flags_off_fail_closed(tmp_engine, monkeypatch):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.gas_nodes import (
        etrm_gas_build_nomination,
    )
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.power_nodes import (
        etrm_power_load_forecasts,
    )

    monkeypatch.setenv("ETRM__ENABLED", "0")
    gas_off = etrm_gas_build_nomination(payload=dict(_NOMINATION))
    assert gas_off["error"] == "etrm_feature_disabled", gas_off
    power_off = etrm_power_load_forecasts(
        payload={"points": [{"period": "p1", "mw": "1"}]}
    )
    assert power_off["error"] == "etrm_feature_disabled", power_off
