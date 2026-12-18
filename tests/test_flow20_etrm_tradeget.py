"""FLOW20 relitmus — ETRM trade.get / valuation price resolution.

Regression for docs FLOW20_CHAT_RELITMUS_ETRM.md blockers 1-2 and the
RELITMUS-2 follow-up (T1 delivered the persisted contract price $50
instead of a market MTM):

1. ``etrm.trade.get`` returned the capability scaffold stub (configurable
   echo, no quantity) so the chat agent looped on it and MTM quantity was
   unreachable in-chat. It must now read the persisted ``EtrmTrade`` row.
2. ``etrm.valuation.run`` did not resolve ``trade_id`` — with only
   price/as_of supplied it failed on missing ``quantity``. It resolves
   quantity from the persisted trade (quantity_canonical), with explicit
   caller numerics winning. For PRICE, a caller who omits price now
   resolves the latest published curve price for the trade commodity
   appropriate to as_of (seeded ``crv_ercot_rt_v1``) BEFORE the persisted
   contract price; the persisted price is only a labelled fallback
   (``price_source="persisted_trade"``). Expected curve-based MTMs below
   are computed from the seeded curve row, not hardcoded.

Tmp SQLite only (``EtrmRepository._resolve_engine`` patched to the tmp
engine, the solids-test seam); never the live dev DB. Flags forced on
in-test per ``etrm/flags.py`` (env ``ETRM__<DOTTED_UPPER__>``).
"""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlmodel import Session, create_engine, select

from common_lib.modules.app_builder.usecases.apps.etrm.core.models import EtrmCurve, EtrmTrade
from common_lib.modules.app_builder.usecases.apps.etrm.core.repository import EtrmRepository
from common_lib.modules.app_builder.usecases.apps.etrm.core.schema import ensure_etrm_schema, ensure_etrm_seed_data

_ETRM_ENV = {
    "ETRM__ENABLED": "1",
    "ETRM__SCHEMA": "1",
    "ETRM__PERSISTENCE": "1",
    "ETRM__SEED": "1",
    "ETRM__REFERENCE_DATA": "1",
    "ETRM__TRADE_CAPTURE": "1",
    "ETRM__TRADE_LIFECYCLE": "1",
    "ETRM__VALUATION": "1",
}

_TRADE_ID = (
    "trd_power_swap_001"  # seeded: quantity_canonical 72000, price_original 50.00
)
_AS_OF = "2026-11-20"
_PRICE = "55.00"
_EXPECTED_MTM = "3960000.00"  # 72000 x 55.00


@pytest.fixture()
def etrm_flags_on(monkeypatch):
    for key, value in _ETRM_ENV.items():
        monkeypatch.setenv(key, value)


@pytest.fixture()
def seeded_engine(tmp_path, etrm_flags_on, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/etrm_tradeget.db")
    assert "etrm_trade" in ensure_etrm_schema(engine)
    created = ensure_etrm_seed_data(engine)
    assert "reference_data" in created and "synthetic_scenario" in created
    monkeypatch.setattr(EtrmRepository, "_resolve_engine", lambda self: engine)
    return engine


def _expected_curve_resolution(engine, *, commodity="power", as_of=_AS_OF):
    """Latest published curve price appropriate to as_of, from the DB rows.

    Mirrors the documented selection rule independently of the service:
    latest published snapshot with as_of <= requested as_of (else latest
    available); within it, latest point with period <= as_of (else the
    earliest forward point). Returns (price, curve_id, curve_as_of,
    point_period_raw).
    """
    with Session(engine) as session:
        rows = [
            r.model_dump(mode="json") for r in session.exec(select(EtrmCurve)).all()
        ]
    candidates = [
        r
        for r in rows
        if r.get("published")
        and str(r.get("commodity") or "").lower() == commodity.lower()
    ]
    assert candidates, f"no published {commodity} curve seeded"

    def snap_key(r):
        return (str(r.get("as_of") or "")[:10], int(r.get("curve_version") or 0))

    eligible = [
        r for r in candidates if r.get("as_of") and str(r["as_of"])[:10] <= as_of[:10]
    ]
    curve = max(eligible, key=snap_key) if eligible else max(candidates, key=snap_key)
    points = []
    for p in curve.get("points") or []:
        raw_period = p.get("period", p.get("tenor", p.get("date", "")))
        raw_price = p.get("price", p.get("value"))
        if raw_price in (None, ""):
            continue
        points.append((str(raw_period or "")[:10], str(raw_period or ""), raw_price))
    assert points, "seeded curve has no priced points"
    eligible_points = [p for p in points if p[0] <= as_of[:10]]
    chosen = (
        max(eligible_points, key=lambda p: p[0])
        if eligible_points
        else min(points, key=lambda p: p[0])
    )
    return chosen[2], curve.get("id"), curve.get("as_of"), chosen[1]


def _expected_mtm(quantity, price) -> str:
    return f"{Decimal(str(quantity)) * Decimal(str(price)):.2f}"


# ── etrm.trade.get ───────────────────────────────────────────────────


def test_trade_get_returns_persisted_trade_with_quantity(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.trade_nodes import etrm_trade_get

    got = etrm_trade_get(payload={"trade_id": _TRADE_ID})
    # No longer the capability scaffold stub.
    assert got.get("status") != "configurable", got
    assert got.get("not_invented") is not True, got
    assert got["id"] == _TRADE_ID and got["trade_id"] == _TRADE_ID
    assert str(got["quantity"]) == "72000"
    assert got["quantity_canonical"] == "72000"
    assert got["quantity_original"] == "72000"
    assert str(got["price"]) == "50.00"
    assert got["price_original"] == "50.00"
    assert got["commodity"] == "power"
    assert got["book"] == "bk_power" and got["book_id"] == "bk_power"
    assert got["counterparty"] == "ent_counterparty"
    assert got["counterparty_id"] == "ent_counterparty"
    assert got["currency"] == "USD"
    assert got["persisted"] is True
    assert str(got["trade"]["quantity"]) == "72000"


def test_trade_get_accepts_id_key(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.trade_nodes import etrm_trade_get

    got = etrm_trade_get(payload={"id": _TRADE_ID})
    assert str(got["quantity"]) == "72000", got


def test_trade_get_unknown_id_typed_not_found(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.trade_nodes import etrm_trade_get

    got = etrm_trade_get(payload={"trade_id": "trd_does_not_exist"})
    assert got["error"] == "etrm_not_found", got
    assert got["code"] == "etrm_not_found"
    assert got["status_hint"] == 404
    assert got["details"]["trade_id"] == "trd_does_not_exist"


# ── etrm.valuation.run ─────────────────────────────────────────────────


def test_valuation_run_resolves_quantity_from_persisted_trade(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    run = etrm_valuation_run(
        payload={"trade_id": _TRADE_ID, "price": _PRICE, "as_of": _AS_OF}
    )
    assert run["valuation_state"] == "calculated", run
    assert run["trade_id"] == _TRADE_ID
    assert str(run["result_pv"]) == _EXPECTED_MTM
    assert str(run["mtm"]) == _EXPECTED_MTM
    assert run["quantity"] == "72000"
    assert run["quantity_source"] == "persisted_trade"
    assert run["price_source"] == "payload"
    assert run["curve_id"] is None and run["curve_as_of"] is None
    assert run["price_fallback"] is False
    assert run["currency"] == "USD"


def test_valuation_run_explicit_quantity_overrides_persisted(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    run = etrm_valuation_run(
        payload={
            "trade_id": _TRADE_ID,
            "quantity": "1000",
            "price": _PRICE,
            "as_of": _AS_OF,
        }
    )
    assert str(run["result_pv"]) == "55000.00", run  # 1000 x 55, not persisted 72000
    assert run["quantity"] == "1000"
    assert run["quantity_source"] == "payload"


def test_valuation_run_resolves_price_from_published_curve_when_omitted(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    # No explicit price -> latest published curve price for power
    # appropriate to as_of (computed from the seeded curve row), NOT the
    # persisted contract price 50.00.
    curve_price, curve_id, curve_as_of, point_period = _expected_curve_resolution(
        seeded_engine
    )
    run = etrm_valuation_run(
        payload={"trade_id": _TRADE_ID, "quantity": "1000", "as_of": _AS_OF}
    )
    assert str(run["result_pv"]) == _expected_mtm("1000", curve_price), run
    assert Decimal(run["price"]) == Decimal(str(curve_price))
    assert run["price_source"] == "curve"
    assert run["price_fallback"] is False
    assert run["curve_id"] == curve_id
    assert run["curve_as_of"] == curve_as_of
    assert run["curve_point_period"] == point_period


def test_valuation_run_trade_id_and_as_of_only_uses_curve_mtm(seeded_engine):
    """Litmus shape: trade_id + as_of, no price/quantity -> curve MTM."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    curve_price, curve_id, curve_as_of, point_period = _expected_curve_resolution(
        seeded_engine
    )
    run = etrm_valuation_run(payload={"trade_id": _TRADE_ID, "as_of": _AS_OF})
    assert run["valuation_state"] == "calculated", run
    assert str(run["result_pv"]) == _expected_mtm("72000", curve_price), run
    assert str(run["mtm"]) == _expected_mtm("72000", curve_price), run
    assert run["quantity"] == "72000"
    assert run["quantity_source"] == "persisted_trade"
    assert run["price_source"] == "curve"
    assert run["curve_id"] == curve_id
    assert run["curve_as_of"] == curve_as_of
    assert run["curve_point_period"] == point_period


def test_valuation_run_persisted_price_is_labelled_fallback_without_curve(
    seeded_engine,
):
    """No published curve for the commodity -> persisted price, labelled."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    # Seeded crude trade: price_original 75.00, and no crude curve is seeded.
    run = etrm_valuation_run(
        payload={
            "trade_id": "trd_crude_cargo_001",
            "quantity": "1000",
            "as_of": _AS_OF,
        }
    )
    assert str(run["result_pv"]) == "75000.00", run  # 1000 x 75.00 persisted
    assert run["price"] == "75.00"
    assert run["price_source"] == "persisted_trade"
    assert run["price_fallback"] is True
    assert run["curve_id"] is None and run["curve_as_of"] is None


def test_valuation_run_no_curve_no_persisted_price_missing_data(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    with Session(seeded_engine) as session:
        session.add(
            EtrmTrade(
                id="trd_crude_no_price",
                commodity="crude",  # no published crude curve seeded
                currency="USD",
                book_id="bk_crude",
                counterparty_id="ent_counterparty",
                quantity_original="1000",
                quantity_canonical="1000",
                unit_original="bbl",
                unit_canonical="bbl",
                payload={},
            )
        )
        session.commit()

    run = etrm_valuation_run(
        payload={"trade_id": "trd_crude_no_price", "as_of": _AS_OF}
    )
    assert run["error"] == "etrm_missing_data", run
    assert run["code"] == "etrm_missing_data"
    assert run["status_hint"] == 424
    assert run["details"]["fields"] == ["price"]
    assert run["details"]["field"] == "price"
    assert run["details"]["trade_id"] == "trd_crude_no_price"
    assert run["details"]["commodity"] == "crude"
    assert run["details"]["as_of"] == _AS_OF
    assert set(run["details"]["sources_tried"]) == {
        "payload",
        "trade",
        "published_curve",
        "persisted_trade",
    }


def test_valuation_run_unknown_trade_typed_not_found(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    run = etrm_valuation_run(
        payload={"trade_id": "trd_does_not_exist", "price": _PRICE, "as_of": _AS_OF}
    )
    assert run["error"] == "etrm_not_found", run
    assert run["code"] == "etrm_not_found"
    assert run["status_hint"] == 404
    assert run["details"]["trade_id"] == "trd_does_not_exist"


def test_valuation_run_still_missing_numerics_names_fields(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    with Session(seeded_engine) as session:
        session.add(
            EtrmTrade(
                id="trd_no_numerics",
                commodity="power",
                currency="USD",
                book_id="bk_power",
                counterparty_id="ent_counterparty",
                payload={},
            )
        )
        session.commit()

    run = etrm_valuation_run(payload={"trade_id": "trd_no_numerics", "as_of": _AS_OF})
    assert run["error"] == "etrm_missing_data", run
    assert run["code"] == "etrm_missing_data"
    assert run["status_hint"] == 424
    # Price is no longer missing: the published power curve resolves it.
    # Quantity has no curve/persisted source, so it alone is named.
    assert set(run["details"]["fields"]) == {"quantity"}


def test_valuation_run_direct_trade_dict_preserved(seeded_engine):
    """Existing direct-call behaviour: full trade dict, no trade_id lookup."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    trade_dict = {"id": _TRADE_ID, "quantity": "72000", "currency": "USD"}
    run = etrm_valuation_run(
        payload={"trade": trade_dict, "price": _PRICE, "as_of": _AS_OF}
    )
    assert run["valuation_state"] == "calculated", run
    assert str(run["result_pv"]) == _EXPECTED_MTM
    assert run["quantity_source"] == "trade"


def test_valuation_run_direct_trade_dict_price_preserved(seeded_engine):
    """Direct trade dict carrying its own price: that price wins (\"trade\")."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import etrm_valuation_run

    trade_dict = {
        "id": _TRADE_ID,
        "quantity": "72000",
        "price": "44.00",
        "commodity": "power",
        "currency": "USD",
    }
    run = etrm_valuation_run(payload={"trade": trade_dict, "as_of": _AS_OF})
    assert run["valuation_state"] == "calculated", run
    assert str(run["result_pv"]) == _expected_mtm("72000", "44.00"), run
    assert run["price_source"] == "trade"
    assert run["curve_id"] is None


# ── etrm.valuation.calculate_mtm (mirrored resolution) ─────────────────


def test_calculate_mtm_resolves_trade_id(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
    )

    mtm = etrm_valuation_calculate_mtm(payload={"trade_id": _TRADE_ID, "price": _PRICE})
    assert str(mtm["mtm"]) == _EXPECTED_MTM, mtm
    assert mtm.get("quantity_source") == "persisted_trade"

    override = etrm_valuation_calculate_mtm(
        payload={"trade_id": _TRADE_ID, "quantity": "1000", "price": _PRICE}
    )
    assert str(override["mtm"]) == "55000.00", override


def test_calculate_mtm_no_price_resolves_published_curve(seeded_engine):
    """calculate_mtm mirrors valuation_run: trade_id only -> curve price."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
    )

    curve_price, curve_id, curve_as_of, point_period = _expected_curve_resolution(
        seeded_engine
    )
    mtm = etrm_valuation_calculate_mtm(payload={"trade_id": _TRADE_ID, "as_of": _AS_OF})
    assert str(mtm["mtm"]) == _expected_mtm("72000", curve_price), mtm
    assert mtm.get("quantity_source") == "persisted_trade"
    assert mtm.get("price_source") == "curve"
    assert mtm.get("price_fallback") is False
    assert mtm.get("curve_id") == curve_id
    assert mtm.get("curve_as_of") == curve_as_of
    assert mtm.get("curve_point_period") == point_period


def test_calculate_mtm_persisted_price_fallback_labelled_without_curve(seeded_engine):
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
    )

    mtm = etrm_valuation_calculate_mtm(
        payload={"trade_id": "trd_crude_cargo_001", "quantity": "1000"}
    )
    assert str(mtm["mtm"]) == "75000.00", mtm  # 1000 x 75.00 persisted
    assert mtm.get("price_source") == "persisted_trade"
    assert mtm.get("price_fallback") is True
    assert mtm.get("curve_id") is None


def test_calculate_mtm_direct_missing_price_preserved(seeded_engine):
    """No trade_id -> historical per-field missing-data envelope."""
    from common_lib.modules.app_builder.usecases.apps.etrm.core.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
    )

    refused = etrm_valuation_calculate_mtm(payload={"quantity": "72000"})
    assert refused["error"] == "etrm_missing_data", refused
    assert refused["details"] == {"field": "price"}
