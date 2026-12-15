"""Social-expansion route tests (L2-ROUTES-02): thin HTTP transport.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_mechanics_routes / test_stealth_nemesis_routes
pattern). Flag-on comes from the conftest autouse fixture
(``GAME_ENGINE_ENABLED=1``).

Singleton decision (evidence-based, L2-ROUTES-02): ``social`` is
stateless and deliberately NOT in ``_STATEFUL_SEGMENTS``. Verified
as-read in ``social/service_api.py``: ``SocialMechanicsService``
defines no ``__init__`` and no method assigns instance state (the
only ``self`` use is the static ``_run`` logging helper). The store
state plus the ``loans`` / ``bonds`` / ``gossip`` / ``lifecycle``
ledgers are plain dicts/lists threaded by the caller between POSTs —
rebuilt fresh per call (L2-EXPOSE-03) — which is exactly what the
continuity tests pin.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
SOCIAL_EXPANSION_URLS = (
    "make-memory-event",
    "record-memory",
    "sync-faction-to-edge",
    "sync-diplomacy-pair",
    "pair-effective-dims",
    "evaluate-diplomacy-state",
    "apply-diplomacy-transition",
    "evaluate-bond",
    "register-bond",
    "dissolve-bond",
    "jealousy-flags",
    "breakup-report",
    "record-breakup",
    "bond-is-grieving",
    "issue-loan",
    "accrue-interest",
    "repay-loan",
    "forgive-loan",
    "debt-forgiveness-event",
    "apply-debt-forgiveness",
    "gossip-tick",
    "eligible-greetings",
    "pick-greeting",
    "pick-greeting-for-edge",
)

ADJACENCY = {
    "mira": ["guard"],
    "guard": ["mira", "elder"],
    "elder": ["guard", "innkeep"],
    "innkeep": ["elder", "thief"],
    "thief": ["innkeep"],
}
RUMOUR = {
    "rumour_id": "rumour-1",
    "origin": "mira",
    "subject": "thief",
    "deltas": {"trust": -20.0, "affinity": -10.0},
    "attenuation": 0.5,
}
ALLIED_DIMS = {
    "affinity": 40.0,
    "trust": 20.0,
    "fear": 0.0,
    "respect": 0.0,
    "obligation": 0.0,
}


@pytest.fixture()
def app() -> FastAPI:
    from app.modules.game_engine.routes.mechanics_router import router

    application = FastAPI()
    application.include_router(router, prefix=BASE)
    return application


@pytest.fixture()
def client(app: FastAPI) -> Generator[TestClient, None, None]:
    with TestClient(app) as c:
        yield c


def test_social_expansion_routes_registered_and_counted(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import router

    paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    for suffix in SOCIAL_EXPANSION_URLS:
        assert f"/social/{suffix}" in paths
    # Segment total: 4 pre-existing + 24 L2-ROUTES-02. Full-router
    # count (204) is pinned in test_mechanics_routes.
    assert len([p for p in paths if p.startswith("/social/")]) == 28
    assert len(SOCIAL_EXPANSION_URLS) == 24


def test_debt_issue_accrue_repay_http_continuity(client):
    # Issue 40 coins at 10%/day against an empty store/loans list.
    issued = client.post(
        f"{BASE}/social/issue-loan",
        json={
            "state": None,
            "loans": [],
            "lender": "bank",
            "borrower": "borrower",
            "amount": 40.0,
            "loan_id": "L1",
            "rate_per_day": 0.1,
        },
    )
    assert issued.status_code == 200
    issued_body = issued.json()
    assert issued_body["status"] == "ok"
    assert issued_body["loan"]["loan_id"] == "L1"
    assert issued_body["loan"]["outstanding"] == pytest.approx(40.0)
    assert issued_body["loan"]["balance_cap"] == pytest.approx(120.0)
    assert issued_body["loan"]["is_active"] is True

    # Accrue one day, threading state+loans from the issue response
    # (no server-side ledger state): 40 * 1.1 = 44.
    accrued = client.post(
        f"{BASE}/social/accrue-interest",
        json={
            "state": issued_body["state"],
            "loans": issued_body["loans"],
            "days": 1.0,
        },
    )
    assert accrued.status_code == 200
    accrued_body = accrued.json()
    assert accrued_body["loans"][0]["outstanding"] == pytest.approx(44.0)
    assert accrued_body["changed_loans"][0]["loan_id"] == "L1"

    # Over-repay the threaded balance: excess is returned, never credit.
    repaid = client.post(
        f"{BASE}/social/repay-loan",
        json={
            "state": accrued_body["state"],
            "loans": accrued_body["loans"],
            "loan_id": "L1",
            "amount": 100.0,
        },
    )
    assert repaid.status_code == 200
    repaid_body = repaid.json()
    assert repaid_body["result"]["amount_applied"] == pytest.approx(44.0)
    assert repaid_body["result"]["excess_returned"] == pytest.approx(56.0)
    assert repaid_body["result"]["outstanding_after"] == pytest.approx(0.0)
    assert repaid_body["result"]["closed"] is True
    assert repaid_body["loans"][0]["status"] == "repaid"
    assert repaid_body["loans"][0]["is_active"] is False


def test_gossip_tick_chain_http_continuity(client):
    # Thread state+gossip between POSTs: hop 1 guard, hop 2 elder,
    # hop 3 innkeep; the subject (thief) never hears their own rumour.
    state = None
    gossip = None
    expected = [(1, "guard"), (2, "elder"), (3, "innkeep")]
    for hop, hearer in expected:
        ticked = client.post(
            f"{BASE}/social/gossip-tick",
            json={
                "state": state,
                "gossip": gossip,
                "rumour": RUMOUR,
                "adjacency": ADJACENCY,
            },
        )
        assert ticked.status_code == 200
        body = ticked.json()
        assert body["status"] == "ok"
        assert body["rumour_id"] == "rumour-1"
        assert body["hop"] == hop
        assert body["newly_heard"] == [hearer]
        assert body["updated_edges"] == [{"holder": hearer, "subject": "thief"}]
        state, gossip = body["state"], body["gossip"]

    holders = {entry["holder"] for entry in gossip["entries"]}
    assert holders == {"mira", "guard", "elder", "innkeep"}
    assert "thief" not in holders


def test_social_expansion_smoke_memory_bond_greeting(client):
    made = client.post(
        f"{BASE}/social/make-memory-event",
        json={"kind": "betrayal", "dim": "trust", "magnitude": -20.0},
    )
    assert made.status_code == 200
    assert made.json()["event"]["action_tag"] == "betrayal"
    assert made.json()["event"]["half_life_days"] == pytest.approx(180.0)

    recorded = client.post(
        f"{BASE}/social/record-memory",
        json={
            "state": None,
            "holder": "npc",
            "subject": "player",
            "kind": "theft",
            "dim": "trust",
            "magnitude": -15.0,
            "created_tick": 0.0,
        },
    )
    assert recorded.status_code == 200
    assert recorded.json()["event"]["action_tag"] == "theft"
    assert recorded.json()["state"]["edges"]

    evaluated = client.post(
        f"{BASE}/social/evaluate-bond",
        json={
            "member_a": "a",
            "member_b": "b",
            "kind": "marriage",
            "consent_a": True,
            "consent_b": True,
            "dims_ab": ALLIED_DIMS,
            "dims_ba": ALLIED_DIMS,
        },
    )
    assert evaluated.status_code == 200
    assert evaluated.json()["allowed"] is True
    assert evaluated.json()["kind"] == "marriage"
    assert evaluated.json()["members"] == ["a", "b"]

    # Register then dissolve, threading the bonds list by the caller.
    registered = client.post(
        f"{BASE}/social/register-bond",
        json={
            "bonds": [],
            "member_a": "b",
            "member_b": "a",
            "kind": "marriage",
            "consent_a": True,
            "consent_b": True,
            "dims_ab": ALLIED_DIMS,
            "dims_ba": ALLIED_DIMS,
        },
    )
    assert registered.status_code == 200
    assert registered.json()["created"] is True
    assert registered.json()["bond"]["members"] == ["a", "b"]

    dissolved = client.post(
        f"{BASE}/social/dissolve-bond",
        json={
            "bonds": registered.json()["bonds"],
            "member_a": "b",
            "member_b": "a",
            "kind": "marriage",
        },
    )
    assert dissolved.status_code == 200
    assert dissolved.json()["dissolved"] is True
    assert dissolved.json()["bonds"] == []

    picked = client.post(
        f"{BASE}/social/pick-greeting",
        json={
            "state": "allied",
            "dims": {"affinity": 50.0, "trust": 30.0},
            "seed": 7,
            "speaker": "mira",
            "listener": "player",
        },
    )
    assert picked.status_code == 200
    pick = picked.json()["pick"]
    assert pick["greeting_id"] == "greeting_allied_offer"
    assert pick["greeting_id"] in pick["candidates"]


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    issued = client.post(
        f"{BASE}/social/issue-loan",
        json={
            "state": None,
            "loans": [],
            "lender": "bank",
            "borrower": "borrower",
            "amount": 40.0,
            "loan_id": "L1",
        },
    )
    assert issued.status_code == 503
    assert "disabled" in issued.json()["detail"]["error"].lower()

    gossip = client.post(
        f"{BASE}/social/gossip-tick",
        json={"state": None, "gossip": None, "rumour": RUMOUR, "adjacency": ADJACENCY},
    )
    assert gossip.status_code == 503
    assert "disabled" in gossip.json()["detail"]["error"].lower()


def test_bad_input_400_typed_field(client):
    # Duplicate loan_id entries in the threaded loans list ->
    # typed InvalidArgumentError(field=loans) -> HTTP 400.
    dup_loans = [
        {
            "loan_id": "L1",
            "lender": "bank",
            "borrower": "borrower",
            "principal": 10.0,
            "outstanding": 10.0,
        },
        {
            "loan_id": "L1",
            "lender": "bank",
            "borrower": "borrower",
            "principal": 5.0,
            "outstanding": 5.0,
        },
    ]
    repaid = client.post(
        f"{BASE}/social/repay-loan",
        json={"state": None, "loans": dup_loans, "loan_id": "L1", "amount": 1.0},
    )
    assert repaid.status_code == 400
    detail = repaid.json()["detail"]
    assert detail["details"]["field"] == "loans"
    assert detail["details"]["loan_id"] == "L1"

    # Duplicate bond entries in the threaded bonds list ->
    # typed InvalidArgumentError(field=bonds) -> HTTP 400.
    dup_bonds = [
        {"kind": "marriage", "members": ["a", "b"], "created_tick": 0.0},
        {"kind": "marriage", "members": ["a", "b"], "created_tick": 0.0},
    ]
    registered = client.post(
        f"{BASE}/social/register-bond",
        json={
            "bonds": dup_bonds,
            "member_a": "a",
            "member_b": "c",
            "kind": "marriage",
            "consent_a": True,
            "consent_b": True,
            "dims_ab": ALLIED_DIMS,
            "dims_ba": ALLIED_DIMS,
        },
    )
    assert registered.status_code == 400
    detail = registered.json()["detail"]
    assert detail["details"]["field"] == "bonds"
    assert detail["details"]["kind"] == "marriage"
