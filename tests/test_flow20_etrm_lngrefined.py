"""FLOWVERIF lng/refined — ETRM LNG + Refined pricing/freight are real.

Previously scaffold (pinned in test_flow20_etrm_commodities.py):
LNG ``calculate_price`` hardcoded slope 0.13 / constant 0.50 and returned
``cargo_id="placeholder"``; boil-off/freight/demurrage/despatch returned
literal ``"0"``. Refined freight/demurrage/despatch returned ``"0"``,
temperature correction returned ``vcf="1.0"``/``corrected_volume="0"``
and quality adjustment returned empty adjustments / ``adjusted_price="0"``.

Now (mirroring the coal pattern, commit eed8eb2dd):
- LNG price = reference/hub (JCC) price × slope + constant, all from the
  call payload; absent terms -> structured ``not_configured`` finding.
- Boil-off = qty − qty×(1−rate)^days (formula already documented on the
  node); absent qty/rate -> ``not_configured``.
- Freight = rate×qty + port costs + canal fees; demurrage =
  max(0, used−allowed)×rate; despatch = max(0, saved)×rate — from
  charter-party fields, missing -> ``not_configured``.
- Refined temperature correction: ``corrected = qty / vcf``,
  ``vcf = 1 + alpha×(observed − reference)``, ONLY when the caller
  supplies an explicit thermal-expansion coefficient + observed volume
  (no coefficient field exists in etrm/ on disk — grep-verified), else
  ``not_configured``.
- Refined quality adjustment: explicit $ adjustment amount in the cert
  + a base price -> ``base + adjustment``; assay-only certs (no spec
  limits/$ rates on disk) -> ``not_configured``.

Duplicate wrappers: ``refined.py`` defined calculate_freight/
demurrage/despatch/apply_temperature_correction/transfer_title twice and
``nodes/refined_nodes.py`` defined freight/demurrage/despatch 3× and
transfer_title 4×. AST dumps (name + body, attributes excluded) proved
every duplicate set byte-identical, so the shadowed copies were
unreachable dead code: the first definitions were kept (now real) and
the later duplicates deleted. Node names/schemas unchanged.

Tmp SQLite only; commodity services are pure in-memory (no dev-DB writes).
"""

from __future__ import annotations

import ast
from decimal import Decimal
from pathlib import Path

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
}


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def tmp_engine(tmp_path, etrm_flags_on):
    """Tmp SQLite only — never the live dev DB."""
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_lngrefined.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    return engine


# ── LNG price ────────────────────────────────────────────────────────────────


def test_lng_price_uses_supplied_slope_constant_and_real_cargo_id(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import etrm_lng_calculate_price

    result = etrm_lng_calculate_price(
        jcc_price="80", slope="0.13", constant="0.50", cargo_id="cg_lng_1"
    )
    expected = Decimal("0.13") * Decimal("80") + Decimal("0.50")
    assert result["status"] == "calculated", result
    assert Decimal(result["price_per_mmbtu"]) == expected
    assert result["price_per_mmbtu"] == "10.90"
    assert result["cargo_id"] == "cg_lng_1"  # was literal "placeholder"

    # Different terms -> different price (proves nothing is hardcoded).
    other = etrm_lng_calculate_price(
        jcc_price="70", slope="0.145", constant="0.25", cargo_id="cg_lng_1"
    )
    assert Decimal(other["price_per_mmbtu"]) == Decimal("0.145") * 70 + Decimal("0.25")


def test_lng_price_payload_hub_alias_and_not_configured(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.lng import LNGService
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import etrm_lng_calculate_price

    svc = LNGService()
    via_payload = svc.calculate_price(
        "cg_lng_2", payload={"hub_price": "80", "slope": "0.13", "constant": "0.50"}
    )
    assert via_payload["status"] == "calculated", via_payload
    assert Decimal(via_payload["price_per_mmbtu"]) == Decimal("0.13") * 80 + Decimal(
        "0.50"
    )

    # Slope/constant absent -> structured finding, never the old defaults.
    refused = etrm_lng_calculate_price(jcc_price="80", cargo_id="cg_lng_2")
    assert refused["status"] == "not_configured", refused
    assert refused["cargo_id"] == "cg_lng_2"
    assert "slope" in refused["missing"] and "constant" in refused["missing"]
    assert "price_per_mmbtu" not in refused


# ── LNG boil-off ─────────────────────────────────────────────────────────────


def test_lng_boil_off_compound_formula_and_not_configured(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import etrm_lng_calculate_boil_off

    qty, rate, days = Decimal("1000000"), Decimal("0.001"), 10
    result = etrm_lng_calculate_boil_off(
        initial_quantity_mmbtu=str(qty),
        days_in_transit=days,
        boil_off_rate=str(rate),
        cargo_id="cg_lng_1",
    )
    expected_remaining = qty * (Decimal("1") - rate) ** days
    expected_boil = qty - expected_remaining
    assert result["status"] == "calculated", result
    assert Decimal(result["remaining_mmbtu"]) == expected_remaining
    assert Decimal(result["boil_off_mmbtu"]) == expected_boil
    assert result["cargo_id"] == "cg_lng_1"

    # One day: boil-off is exactly qty × rate.
    one_day = etrm_lng_calculate_boil_off(
        initial_quantity_mmbtu="1000", days_in_transit=1, boil_off_rate="0.001"
    )
    assert Decimal(one_day["boil_off_mmbtu"]) == Decimal("1000") * Decimal("0.001")

    no_rate = etrm_lng_calculate_boil_off(
        initial_quantity_mmbtu="1000", days_in_transit=10, cargo_id="cg_lng_1"
    )
    assert no_rate["status"] == "not_configured", no_rate
    assert "boil_off_rate" in no_rate["missing"]
    assert "boil_off_mmbtu" not in no_rate and "remaining_mmbtu" not in no_rate


# ── LNG freight / demurrage / despatch (coal pattern) ───────────────────────


def test_lng_freight_demurrage_despatch_values_and_refusals(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.lng import LNGService
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import (
        etrm_lng_calculate_demurrage,
        etrm_lng_calculate_despatch,
        etrm_lng_calculate_freight,
    )

    # Freight = 2.5 × 1,000,000 + 1,000 port + 500 canal.
    freight = etrm_lng_calculate_freight(
        cargo_id="cg_lng_1",
        charter_party={
            "rate": "2.5",
            "quantity_mmbtu": "1000000",
            "port_costs": "1000",
            "canal_fees": "500",
        },
    )
    assert freight["status"] == "calculated", freight
    assert Decimal(freight["freight_usd"]) == Decimal("2.5") * 1000000 + 1000 + 500

    freight_nc = etrm_lng_calculate_freight(
        cargo_id="cg_lng_1", charter_party={"rate": "2.5"}
    )
    assert freight_nc["status"] == "not_configured", freight_nc
    assert "quantity_mmbtu" in freight_nc["missing"] and "freight_usd" not in freight_nc

    demurrage = etrm_lng_calculate_demurrage(
        cargo_id="cg_lng_1", laytime_allowed=48, laytime_used=60, demurrage_rate="10000"
    )
    assert demurrage["demurrage_usd"] == "120000.00", demurrage  # 12h × 10000
    assert demurrage["excess_laytime_hours"] == "12"

    no_excess = etrm_lng_calculate_demurrage(
        cargo_id="cg_lng_1", laytime_allowed=48, laytime_used=40, demurrage_rate="10000"
    )
    assert no_excess["demurrage_usd"] == "0.00" and no_excess["status"] == "calculated"

    dem_nc = LNGService().calculate_demurrage("cg_lng_1", 48, 60, "")
    assert dem_nc["status"] == "not_configured" and dem_nc["missing"] == [
        "demurrage_rate"
    ]

    despatch = etrm_lng_calculate_despatch(
        cargo_id="cg_lng_1", laytime_saved=10, despatch_rate="5000"
    )
    assert despatch["despatch_usd"] == "50000.00", despatch
    neg = etrm_lng_calculate_despatch(
        cargo_id="cg_lng_1", laytime_saved=-5, despatch_rate="5000"
    )
    assert neg["despatch_usd"] == "0.00" and neg["laytime_saved_hours"] == "0", neg


# ── Refined freight / demurrage / despatch ───────────────────────────────────


def test_refined_freight_demurrage_despatch_values_and_refusals(etrm_flags_on):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.refined_nodes import (
        etrm_refined_calculate_demurrage,
        etrm_refined_calculate_despatch,
        etrm_refined_calculate_freight,
    )

    # Freight = 12 × 50,000 + 2,000 port charges (canal absent -> 0).
    freight = etrm_refined_calculate_freight(
        cargo_id="cg_ref_1",
        charter_party={
            "freight_rate": "12",
            "quantity_barrels": "50000",
            "port_charges": "2000",
        },
    )
    assert freight["status"] == "calculated", freight
    assert Decimal(freight["freight_usd"]) == Decimal("12") * 50000 + 2000

    freight_nc = etrm_refined_calculate_freight(
        cargo_id="cg_ref_1", charter_party={"quantity_barrels": "50000"}
    )
    assert freight_nc["status"] == "not_configured", freight_nc
    assert "freight_rate" in freight_nc["missing"] and "freight_usd" not in freight_nc

    demurrage = etrm_refined_calculate_demurrage(
        cargo_id="cg_ref_1", laytime_allowed=48, laytime_used=72, demurrage_rate="8000"
    )
    assert demurrage["demurrage_usd"] == "192000.00", demurrage  # 24h × 8000

    despatch = etrm_refined_calculate_despatch(
        cargo_id="cg_ref_1", laytime_saved=6, despatch_rate="4000"
    )
    assert despatch["despatch_usd"] == "24000.00", despatch  # 6h × 4000


# ── Refined temperature correction ───────────────────────────────────────────


def test_refined_temperature_correction_not_configured_without_coefficient(
    etrm_flags_on,
):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.refined_nodes import (
        etrm_refined_apply_temperature_correction,
    )

    # The exact shape the cargo-lifecycle subflow sends: no coefficient
    # field exists in etrm/ on disk, so this must NOT claim vcf="1.0".
    result = etrm_refined_apply_temperature_correction(
        observed_temp="25", density_at_15c="850", cargo_id="cg_ref_1"
    )
    assert result["status"] == "not_configured", result
    assert result["cargo_id"] == "cg_ref_1"
    assert "thermal_expansion_coefficient" in result["missing"]
    assert "quantity_barrels" in result["missing"]
    assert "vcf" not in result and "corrected_volume" not in result


def test_refined_temperature_correction_computes_when_coefficient_supplied(
    etrm_flags_on,
):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.refined_nodes import (
        etrm_refined_apply_temperature_correction,
    )

    qty, alpha = Decimal("100000"), Decimal("0.001")
    result = etrm_refined_apply_temperature_correction(
        observed_temp="25",
        density_at_15c="850",
        cargo_id="cg_ref_1",
        quantity_barrels=str(qty),
        thermal_expansion_coefficient=str(alpha),
    )
    # Reference defaults to 15 (density_at_15c); vcf = 1 + alpha×(25−15).
    expected_vcf = Decimal("1") + alpha * (Decimal("25") - Decimal("15"))
    expected_corrected = (qty / expected_vcf).quantize(Decimal("0.0001"))
    assert result["status"] == "calculated", result
    assert Decimal(result["vcf"]) == expected_vcf.quantize(Decimal("0.00000001"))
    assert Decimal(result["corrected_volume"]) == expected_corrected
    assert result["corrected_volume"] == "99009.9010"  # 100000 / 1.01, 4dp


# ── Refined quality adjustment ───────────────────────────────────────────────


def test_refined_quality_adjustment_assay_only_not_configured_and_explicit_computes(
    etrm_flags_on,
):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.refined_nodes import (
        etrm_refined_apply_quality_adjustment,
    )

    # Assay values only: no spec limits / $ rates exist in etrm/, so the
    # honest answer is not_configured with the assays echoed for audit.
    assay_only = etrm_refined_apply_quality_adjustment(
        quality_cert={"api_gravity": "35", "sulphur_content": "0.5"},
        cargo_id="cg_ref_1",
    )
    assert assay_only["status"] == "not_configured", assay_only
    assert assay_only["missing"] == ["quality_adjustment"]
    assert assay_only["assays"] == {"api_gravity": "35", "sulphur_content": "0.5"}
    assert "adjusted_price" not in assay_only

    # Explicit $ adjustment + base price in the cert -> base + adjustment.
    computed = etrm_refined_apply_quality_adjustment(
        quality_cert={
            "api_gravity": "35",
            "quality_adjustment": "-1.25",
            "price_usd_per_barrel": "85.50",
        },
        cargo_id="cg_ref_1",
    )
    assert computed["status"] == "calculated", computed
    assert Decimal(computed["adjusted_price"]) == Decimal("85.50") + Decimal("-1.25")
    assert computed["adjustments"] == {"quality_adjustment": "-1.25"}

    # Adjustment without any base price -> not_configured for the price.
    no_base = etrm_refined_apply_quality_adjustment(
        quality_cert={"quality_adjustment": "-1.25"}, cargo_id="cg_ref_1"
    )
    assert no_base["status"] == "not_configured", no_base
    assert no_base["missing"] == ["base_price"]


# ── Typed refusals ───────────────────────────────────────────────────────────


def test_typed_refusals_invalid_numbers_and_disabled_flag(etrm_flags_on, monkeypatch):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.errors import EtrmInvalidArgument
    from common_lib.modules.app_builder.usecases.apps.etrm.core.lng import LNGService
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import etrm_lng_calculate_price

    # Node level: invalid numeric surfaces the typed envelope, no traceback.
    bad = etrm_lng_calculate_price(
        jcc_price="not-a-number", slope="0.13", constant="0.50", cargo_id="cg_lng_1"
    )
    assert bad["error"] == "etrm_invalid_argument", bad
    assert bad["status_hint"] == 400

    # Service level: out-of-range boil-off rate is a typed refusal.
    with pytest.raises(EtrmInvalidArgument):
        LNGService().calculate_boil_off(
            "cg_lng_1", 10, initial_quantity_mmbtu="1000", boil_off_rate="1.5"
        )

    # Flags fail closed: LNG sub-flag off -> disabled envelope, no pricing.
    monkeypatch.setenv("ETRM__LNG", "0")
    disabled = etrm_lng_calculate_price(
        jcc_price="80", slope="0.13", constant="0.50", cargo_id="cg_lng_1"
    )
    assert disabled["error"] == "etrm_feature_disabled", disabled


# ── Duplicate-wrapper administration ─────────────────────────────────────────


def test_no_duplicate_function_definitions_in_refined_modules(etrm_flags_on):
    """AST-proven: every former duplicate set was identical; one copy remains."""
    import common_lib.modules.app_builder.usecases.apps.etrm.core as etrm_pkg
    import common_lib.modules.app_builder.usecases.apps.etrm.core.nodes as nodes_pkg

    for path in (
        Path(etrm_pkg.__file__).parent / "refined.py",
        Path(nodes_pkg.__file__).parent / "refined_nodes.py",
    ):
        tree = ast.parse(path.read_text())
        names = [
            n.name
            for n in ast.walk(tree)
            if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        dupes = sorted({name for name in names if names.count(name) > 1})
        assert dupes == [], (path.name, dupes)


def test_lng_create_cargo_still_real(tmp_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.lng_nodes import etrm_lng_create_cargo

    created = etrm_lng_create_cargo(
        payload={
            "spa_id": "spa_lr_001",
            "quantity_mmbtu": "1000000",
            "loading_port": "Ras Laffan",
            "discharge_port": "Rotterdam",
            "laycan_start": "2026-12-01",
            "laycan_end": "2026-12-10",
            "slope": "0.14",
            "constant": "0.75",
            "boil_off_rate": "0.0012",
        }
    )
    assert created["status"] == "planned", created
    assert created["cargo_id"] and created["cargo_id"] != "placeholder"
