"""FLOW20 relitmus — ETRM trade.get / valuation.run trade_id resolution.

Regression for docs FLOW20_CHAT_RELITMUS_ETRM.md blockers 1-2:

1. ``etrm.trade.get`` returned the capability scaffold stub (configurable
   echo, no quantity) so the chat agent looped on it and MTM quantity was
   unreachable in-chat. It must now read the persisted ``EtrmTrade`` row.
2. ``etrm.valuation.run`` did not resolve ``trade_id`` — with only
   price/as_of supplied it failed on missing ``quantity``. It must now
   resolve quantity/price from the persisted trade (quantity_canonical /
   price_original), with explicit caller numerics winning.

Tmp SQLite only (``EtrmRepository._resolve_engine`` patched to the tmp
engine, the solids-test seam); never the live dev DB. Flags forced on
in-test per ``etrm/flags.py`` (env ``ETRM__<DOTTED_UPPER__>``).
"""

from __future__ import annotations

import pytest
from sqlmodel import Session, create_engine

from common_lib.modules.etrm.models import EtrmTrade
from common_lib.modules.etrm.repository import EtrmRepository
from common_lib.modules.etrm.schema import ensure_etrm_schema, ensure_etrm_seed_data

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


# ── etrm.trade.get ───────────────────────────────────────────────────


def test_trade_get_returns_persisted_trade_with_quantity(seeded_engine):
    from common_lib.modules.etrm.nodes.trade_nodes import etrm_trade_get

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
    from common_lib.modules.etrm.nodes.trade_nodes import etrm_trade_get

    got = etrm_trade_get(payload={"id": _TRADE_ID})
    assert str(got["quantity"]) == "72000", got


def test_trade_get_unknown_id_typed_not_found(seeded_engine):
    from common_lib.modules.etrm.nodes.trade_nodes import etrm_trade_get

    got = etrm_trade_get(payload={"trade_id": "trd_does_not_exist"})
    assert got["error"] == "etrm_not_found", got
    assert got["code"] == "etrm_not_found"
    assert got["status_hint"] == 404
    assert got["details"]["trade_id"] == "trd_does_not_exist"


# ── etrm.valuation.run ─────────────────────────────────────────────────


def test_valuation_run_resolves_quantity_from_persisted_trade(seeded_engine):
    from common_lib.modules.etrm.nodes.valuation_nodes import etrm_valuation_run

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
    assert run["currency"] == "USD"


def test_valuation_run_explicit_quantity_overrides_persisted(seeded_engine):
    from common_lib.modules.etrm.nodes.valuation_nodes import etrm_valuation_run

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


def test_valuation_run_resolves_price_from_persisted_when_omitted(seeded_engine):
    from common_lib.modules.etrm.nodes.valuation_nodes import etrm_valuation_run

    run = etrm_valuation_run(
        payload={"trade_id": _TRADE_ID, "quantity": "1000", "as_of": _AS_OF}
    )
    # No explicit price -> persisted price_original 50.00: 1000 x 50.
    assert str(run["result_pv"]) == "50000.00", run
    assert run["price"] == "50.00"
    assert run["price_source"] == "persisted_trade"


def test_valuation_run_unknown_trade_typed_not_found(seeded_engine):
    from common_lib.modules.etrm.nodes.valuation_nodes import etrm_valuation_run

    run = etrm_valuation_run(
        payload={"trade_id": "trd_does_not_exist", "price": _PRICE, "as_of": _AS_OF}
    )
    assert run["error"] == "etrm_not_found", run
    assert run["code"] == "etrm_not_found"
    assert run["status_hint"] == 404
    assert run["details"]["trade_id"] == "trd_does_not_exist"


def test_valuation_run_still_missing_numerics_names_fields(seeded_engine):
    from common_lib.modules.etrm.nodes.valuation_nodes import etrm_valuation_run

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
    assert set(run["details"]["fields"]) == {"quantity", "price"}


def test_valuation_run_direct_trade_dict_preserved(seeded_engine):
    """Existing direct-call behaviour: full trade dict, no trade_id lookup."""
    from common_lib.modules.etrm.nodes.valuation_nodes import etrm_valuation_run

    trade_dict = {"id": _TRADE_ID, "quantity": "72000", "currency": "USD"}
    run = etrm_valuation_run(
        payload={"trade": trade_dict, "price": _PRICE, "as_of": _AS_OF}
    )
    assert run["valuation_state"] == "calculated", run
    assert str(run["result_pv"]) == _EXPECTED_MTM
    assert run["quantity_source"] == "trade"


# ── etrm.valuation.calculate_mtm (mirrored resolution) ─────────────────


def test_calculate_mtm_resolves_trade_id(seeded_engine):
    from common_lib.modules.etrm.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
    )

    mtm = etrm_valuation_calculate_mtm(payload={"trade_id": _TRADE_ID, "price": _PRICE})
    assert str(mtm["mtm"]) == _EXPECTED_MTM, mtm
    assert mtm.get("quantity_source") == "persisted_trade"

    override = etrm_valuation_calculate_mtm(
        payload={"trade_id": _TRADE_ID, "quantity": "1000", "price": _PRICE}
    )
    assert str(override["mtm"]) == "55000.00", override


def test_calculate_mtm_direct_missing_price_preserved(seeded_engine):
    """No trade_id -> historical per-field missing-data envelope."""
    from common_lib.modules.etrm.nodes.valuation_nodes import (
        etrm_valuation_calculate_mtm,
    )

    refused = etrm_valuation_calculate_mtm(payload={"quantity": "72000"})
    assert refused["error"] == "etrm_missing_data", refused
    assert refused["details"] == {"field": "price"}
