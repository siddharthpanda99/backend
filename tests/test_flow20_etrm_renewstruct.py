"""FLOWVERIF renewstruct — ETRM renewable + structured REAL valuation logic.

Renewable forecast/PPA/carbon and structured decompose/swing/weather used
to return literal ``"0"`` method-strings, empty component lists, and
``deal_id="placeholder"``. They now compute from the fields actually
present in the node payloads (PPA: capacity_mw/capacity_factor/
price_usd_per_mwh; certificate: quantity/unit; structured legs:
commodity/quantity/price + heat_rate/efficiency; scalar evaluator
fields per the node schemas). Missing inputs return the coal-pattern
structured ``not_configured`` finding — never a literal ``"0"``.

Numeric expectations below are computed independently in the test
(plain Decimal arithmetic on the same inputs), not copied from output.

Extrinsic swing time-value and a put-style (HDD) weather direction
remain not_configured by design: the schemas carry no tenor/rate/model
or direction fields to price them honestly (asserted, not dressed up).

Tmp SQLite only; flags on; no live dev-DB writes, no LLM.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

import pytest
from sqlmodel import create_engine

from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__PHYSICAL": "1",
    "ETRM__RENEWABLE": "1",
    "ETRM__STRUCTURED": "1",
}

_PPA_PAYLOAD: dict[str, Any] = {
    "technology": "wind",
    "capacity_mw": "50",
    "capacity_factor": "0.4",
    "tenor_years": 10,
    "price_usd_per_mwh": "40",
    "price_structure": "fixed",
    "location": "ERCOT",
    "registry": "NAR",
    "vintage": 2026,
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def tmp_engine(tmp_path, etrm_flags_on):
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_renewstruct.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    return engine


def _leg(result: dict, leg: str) -> dict:
    for component in result["components"]:
        if component.get("leg") == leg:
            return component
    raise AssertionError(f"leg {leg!r} not in components: {result['components']!r}")


# ── Renewable: generation forecast ───────────────────────────────────────────


def test_forecast_capacity_factor_arithmetic(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_generation_forecast,
    )

    result = etrm_renewable_calculate_generation_forecast(
        ppa_id="ppa_1",
        weather_forecast={"hours": "24"},
        payload=dict(_PPA_PAYLOAD),
    )
    assert result["status"] == "calculated", result
    expected = Decimal("50") * Decimal("0.4") * Decimal("24")  # 480
    assert Decimal(result["forecast_mwh"]) == expected


def test_forecast_period_profile_and_capture_value(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_generation_forecast,
    )

    result = etrm_renewable_calculate_generation_forecast(
        ppa_id="ppa_1",
        weather_forecast={
            "periods": [
                {"period": "h1", "profile_mwh": "100", "capture_price": "50"},
                {"period": "h2", "profile_mwh": "200", "capture_price": "60"},
            ]
        },
    )
    assert result["status"] == "calculated", result
    assert Decimal(result["forecast_mwh"]) == Decimal("100") + Decimal("200")
    expected_value = Decimal("100") * Decimal("50") + Decimal("200") * Decimal("60")
    assert Decimal(result["forecast_value_usd"]) == expected_value  # 17000


def test_forecast_missing_inputs_not_configured(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_generation_forecast,
    )

    result = etrm_renewable_calculate_generation_forecast(
        ppa_id="ppa_1", weather_forecast={}
    )
    assert result["status"] == "not_configured", result
    assert result["ppa_id"] == "ppa_1"
    assert "forecast_mwh" not in result  # never literal "0"
    assert any("generation_mwh" in name for name in result["missing"])


# ── Renewable: PPA valuation ─────────────────────────────────────────────────


def test_ppa_valuation_scalar_generation_and_price(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_ppa_valuation,
    )

    result = etrm_renewable_calculate_ppa_valuation(
        ppa_id="ppa_1",
        power_curve={"generation_mwh": "1000"},
        payload=dict(_PPA_PAYLOAD),  # price_usd_per_mwh=40
    )
    assert result["status"] == "calculated", result
    assert Decimal(result["valuation_usd"]) == Decimal("1000") * Decimal("40")
    assert Decimal(result["revenue_usd"]) == Decimal("40000")
    assert Decimal(result["costs_usd"]) == Decimal("0")  # no cost fields: revenue-only


def test_ppa_valuation_periods_minus_cost_fields(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_ppa_valuation,
    )

    result = etrm_renewable_calculate_ppa_valuation(
        ppa_id="ppa_1",
        power_curve={
            "periods": [
                {"generation_mwh": "100", "capture_price_usd_per_mwh": "50"},
                {"generation_mwh": "300", "capture_price_usd_per_mwh": "70"},
            ],
            "costs_usd": "1000",
        },
    )
    revenue = Decimal("100") * Decimal("50") + Decimal("300") * Decimal("70")  # 26000
    assert result["status"] == "calculated", result
    assert Decimal(result["revenue_usd"]) == revenue
    assert Decimal(result["valuation_usd"]) == revenue - Decimal("1000")


def test_ppa_valuation_per_mwh_cost_subtracted(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_ppa_valuation,
    )

    result = etrm_renewable_calculate_ppa_valuation(
        ppa_id="ppa_1",
        power_curve={"generation_mwh": "1000", "vom_usd_per_mwh": "2"},
        payload=dict(_PPA_PAYLOAD),
    )
    assert Decimal(result["costs_usd"]) == Decimal("2") * Decimal("1000")
    assert Decimal(result["valuation_usd"]) == Decimal("40000") - Decimal("2000")


def test_ppa_valuation_missing_price_and_generation_not_configured(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_ppa_valuation,
    )

    no_price = etrm_renewable_calculate_ppa_valuation(
        ppa_id="ppa_1", power_curve={"generation_mwh": "1000"}
    )
    assert no_price["status"] == "not_configured", no_price
    assert "price_usd_per_mwh" in no_price["missing"]
    assert "valuation_usd" not in no_price

    nothing = etrm_renewable_calculate_ppa_valuation(ppa_id="ppa_1", power_curve={})
    assert nothing["status"] == "not_configured", nothing
    assert "valuation_usd" not in nothing


# ── Renewable: carbon / certificate valuation ────────────────────────────────


def test_carbon_certificate_quantity_value(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_carbon_valuation,
    )

    result = etrm_renewable_calculate_carbon_valuation(
        cert_id="cert_1",
        carbon_price="25",
        payload={"quantity": "800", "unit": "tonne_CO2"},
    )
    assert result["status"] == "calculated", result
    assert result["mode"] == "certificate_quantity"
    assert Decimal(result["value_usd"]) == Decimal("800") * Decimal("25")  # 20000


def test_carbon_avoided_emissions_value(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_carbon_valuation,
    )

    result = etrm_renewable_calculate_carbon_valuation(
        cert_id="cert_1",
        carbon_price="25",
        payload={
            "generation_mwh": "2000",
            "emission_factor_t_co2_per_mwh": "0.5",
        },
    )
    avoided = Decimal("2000") * Decimal("0.5")  # 1000 tCO2
    assert result["status"] == "calculated", result
    assert result["mode"] == "avoided_emissions"
    assert Decimal(result["avoided_emissions_tco2"]) == avoided
    assert Decimal(result["value_usd"]) == avoided * Decimal("25")  # 25000


def test_carbon_missing_quantity_not_configured(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.renewable_nodes import (
        etrm_renewable_calculate_carbon_valuation,
    )

    result = etrm_renewable_calculate_carbon_valuation(
        cert_id="cert_1", carbon_price="25"
    )
    assert result["status"] == "not_configured", result
    assert result["cert_id"] == "cert_1"
    assert "value_usd" not in result  # was literal "0" before
    assert "quantity" in result["missing"]


# ── Structured: standalone evaluators (deal_id echoed, never placeholder) ────


def test_spark_spread_with_and_without_carbon(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_evaluate_spark_spread,
    )

    gross = etrm_structured_evaluate_spark_spread(
        deal_id="deal_1", power_price="60", gas_price="3", heat_rate="7", vom="2"
    )
    assert gross["deal_id"] == "deal_1" and gross["status"] == "calculated", gross
    assert Decimal(gross["spark_spread"]) == Decimal("60") - Decimal("3") * Decimal(
        "7"
    ) - Decimal("2")

    with_carbon = etrm_structured_evaluate_spark_spread(
        deal_id="deal_1",
        power_price="60",
        gas_price="3",
        heat_rate="7",
        vom="2",
        carbon_price="20",
        emission_factor="0.5",
    )
    expected = (
        Decimal("60") - Decimal("21") - Decimal("2") - Decimal("20") * Decimal("0.5")
    )
    assert Decimal(with_carbon["spark_spread"]) == expected  # 27
    assert with_carbon["carbon_included"] is True


def test_dark_spread_echoes_deal_id_and_zero_efficiency_refused(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_evaluate_dark_spread,
    )

    result = etrm_structured_evaluate_dark_spread(
        deal_id="deal_42",
        power_price="100",
        coal_price="70",
        efficiency="0.5",
        carbon_price="10",
    )
    assert result["deal_id"] == "deal_42"  # was "placeholder"
    expected = Decimal("100") - Decimal("70") / Decimal("0.5") - Decimal("10")  # -50
    assert Decimal(result["dark_spread"]) == expected

    refused = etrm_structured_evaluate_dark_spread(
        deal_id="deal_42",
        power_price="100",
        coal_price="70",
        efficiency="0",
        carbon_price="10",
    )
    assert refused["status"] == "not_configured", refused
    assert refused["deal_id"] == "deal_42"


def test_crack_spread_arithmetic_and_missing_basket(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_evaluate_crack_spread,
    )

    result = etrm_structured_evaluate_crack_spread(
        deal_id="deal_7",
        crude_price="80",
        product_prices={"gasoline": "95", "diesel": "105"},
        yields={"gasoline": "0.5", "diesel": "0.4"},
    )
    assert result["deal_id"] == "deal_7"  # was "placeholder"
    expected = (
        Decimal("95") * Decimal("0.5") + Decimal("105") * Decimal("0.4") - Decimal("80")
    )
    assert Decimal(result["crack_spread"]) == expected  # 9.5

    refused = etrm_structured_evaluate_crack_spread(
        deal_id="deal_7", crude_price="80", product_prices={"gasoline": "95"}, yields={}
    )
    assert refused["status"] == "not_configured", refused
    assert refused["deal_id"] == "deal_7"


def test_storage_option_capacity_total_and_proxy_label(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_evaluate_storage_option,
    )

    result = etrm_structured_evaluate_storage_option(
        deal_id="deal_9",
        spot_price="40",
        future_price="55",
        storage_cost="5",
        wacc="0.1",
        capacity_quantity="1000",
    )
    assert result["deal_id"] == "deal_9"  # was "placeholder"
    intrinsic = Decimal("55") - Decimal("40") - Decimal("5")  # 10/unit
    assert Decimal(result["intrinsic_value"]) == intrinsic
    assert Decimal(result["total_value_usd"]) == intrinsic * Decimal("1000")
    # Extrinsic remains the pre-existing simplified proxy, labelled as such.
    assert "proxy" in result["extrinsic_basis"]


def test_swing_intrinsic_value_and_extrinsic_not_configured(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_evaluate_swing_option,
    )

    result = etrm_structured_evaluate_swing_option(
        deal_id="deal_5",
        spot_price="10",
        strike_price="8",
        min_qty="100",
        max_qty="200",
        volatility="0.3",
    )
    assert result["deal_id"] == "deal_5"  # was "placeholder" + "0"
    expected = (Decimal("10") - Decimal("8")) * (Decimal("200") - Decimal("100"))  # 200
    assert Decimal(result["option_value"]) == expected
    assert result["extrinsic_status"] == "not_configured"

    out_of_money = etrm_structured_evaluate_swing_option(
        deal_id="deal_5",
        spot_price="7",
        strike_price="8",
        min_qty="100",
        max_qty="200",
        volatility="0.3",
    )
    assert out_of_money["status"] == "calculated", out_of_money
    assert Decimal(out_of_money["option_value"]) == Decimal("0")  # real intrinsic zero

    refused = etrm_structured_evaluate_swing_option(
        deal_id="deal_5",
        spot_price="10",
        strike_price="8",
        min_qty="",
        max_qty="200",
        volatility="0.3",
    )
    assert refused["status"] == "not_configured", refused
    assert "min_qty" in refused["missing"]


def test_weather_payout_call_style_and_missing_tick(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_evaluate_weather_derivative,
    )

    result = etrm_structured_evaluate_weather_derivative(
        deal_id="deal_3", index_value="1200", strike="1000", tick_size="100"
    )
    assert result["deal_id"] == "deal_3"  # was "placeholder" + "0"
    assert Decimal(result["payout"]) == (Decimal("1200") - Decimal("1000")) * Decimal(
        "100"
    )

    below = etrm_structured_evaluate_weather_derivative(
        deal_id="deal_3", index_value="900", strike="1000", tick_size="100"
    )
    assert below["status"] == "calculated" and Decimal(below["payout"]) == Decimal("0")

    refused = etrm_structured_evaluate_weather_derivative(
        deal_id="deal_3", index_value="1200", strike="1000", tick_size=""
    )
    assert refused["status"] == "not_configured", refused
    assert "tick_size" in refused["missing"]


# ── Structured: decompose_deal from deal payload ─────────────────────────────


def test_decompose_spark_from_leg_prices(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_decompose_deal,
    )

    result = etrm_structured_decompose_deal(
        deal_id="deal_spark",
        payload={
            "deal_type": "spark_spread",
            "leg_1": {
                "commodity": "power",
                "quantity": "100",
                "price": "60",
                "unit": "MWh",
            },
            "leg_2": {
                "commodity": "gas",
                "quantity": "700",
                "price": "3",
                "unit": "MMBtu",
            },
            "heat_rate": "7",
        },
    )
    assert result["status"] == "calculated", result
    spark = _leg(result, "spark_spread")
    assert spark["status"] == "calculated"
    # Gross of VOM/carbon (neither field present): 60 - 7*3 = 39.
    assert Decimal(spark["value"]) == Decimal("60") - Decimal("7") * Decimal("3")
    assert result["cash_flows"], result
    assert result["risk_factors"], result


def test_decompose_spark_flat_fields_with_vom_and_carbon(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_decompose_deal,
    )

    result = etrm_structured_decompose_deal(
        deal_id="deal_spark2",
        payload={
            "deal_type": "spark_spread",
            "power_price": "60",
            "gas_price": "3",
            "heat_rate": "7",
            "vom": "2",
            "carbon_price": "20",
            "emission_factor": "0.5",
        },
    )
    spark = _leg(result, "spark_spread")
    expected = (
        Decimal("60") - Decimal("21") - Decimal("2") - Decimal("20") * Decimal("0.5")
    )
    assert Decimal(spark["value"]) == expected  # 27


def test_decompose_dark_crack_and_storage_legs(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_decompose_deal,
    )

    dark = etrm_structured_decompose_deal(
        deal_id="deal_dark",
        payload={
            "deal_type": "dark_spread",
            "power_price": "60",
            "coal_price": "70",
            "efficiency": "0.35",
            "carbon_price": "10",
        },
    )
    expected_dark = Decimal("60") - Decimal("70") / Decimal("0.35") - Decimal("10")
    assert Decimal(_leg(dark, "dark_spread")["value"]) == expected_dark  # -150

    crack = etrm_structured_decompose_deal(
        deal_id="deal_crack",
        payload={
            "deal_type": "crack_spread",
            "crude_price": "80",
            "product_prices": {"gasoline": "95", "diesel": "105"},
            "yields": {"gasoline": "0.5", "diesel": "0.4"},
        },
    )
    expected_crack = (
        Decimal("95") * Decimal("0.5") + Decimal("105") * Decimal("0.4") - Decimal("80")
    )
    assert Decimal(_leg(crack, "crack_spread")["value"]) == expected_crack

    storage = etrm_structured_decompose_deal(
        deal_id="deal_store",
        payload={
            "deal_type": "storage_option",
            "spot_price": "40",
            "future_price": "55",
            "storage_cost": "5",
            "storage_capacity": "1000",
        },
    )
    expected_storage = (Decimal("55") - Decimal("40") - Decimal("5")) * Decimal("1000")
    assert Decimal(_leg(storage, "storage_option")["value"]) == expected_storage


def test_decompose_swing_and_weather_legs(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_decompose_deal,
    )

    swing = etrm_structured_decompose_deal(
        deal_id="deal_swing",
        payload={
            "deal_type": "swing",
            "spot_price": "10",
            "strike_price": "8",
            "min_qty": "100",
            "max_qty": "200",
        },
    )
    assert Decimal(_leg(swing, "swing_option")["value"]) == Decimal("2") * Decimal(
        "100"
    )

    weather = etrm_structured_decompose_deal(
        deal_id="deal_wx",
        payload={
            "deal_type": "weather_derivative",
            "index_value": "1200",
            "strike": "1000",
            "tick_size": "100",
        },
    )
    assert Decimal(_leg(weather, "weather_derivative")["value"]) == Decimal(
        "200"
    ) * Decimal("100")


def test_decompose_no_payload_and_partial_spark_not_configured(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.structured_nodes import (
        etrm_structured_decompose_deal,
    )

    no_payload = etrm_structured_decompose_deal(deal_id="deal_none")
    assert no_payload["status"] == "not_configured", no_payload
    assert no_payload["deal_id"] == "deal_none"
    assert no_payload["components"], "components must not be the old empty list"
    assert _leg(no_payload, "decomposition")["status"] == "not_configured"

    partial = etrm_structured_decompose_deal(
        deal_id="deal_partial",
        payload={"deal_type": "spark_spread", "power_price": "60"},
    )
    assert partial["status"] == "not_configured", partial
    spark = _leg(partial, "spark_spread")
    assert spark["status"] == "not_configured"
    assert "gas_price" in spark["missing"] and "heat_rate" in spark["missing"]
