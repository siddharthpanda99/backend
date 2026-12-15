"""L2-ROUTES-04 route tests: thin HTTP transport (EXP-P2-11/12/13/17).

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_fighting_routes pattern). Flag-on comes from the
conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Row count, precisely (from the four ``service_api`` files as-read):
1 economy (``vendor_price_breakdown``, EXP-P2-11 — no service_api
request model exists, so the router binds a route-local model
mirroring the method signature) + 1 cosmetics (``pack_versions``,
EXP-P2-13) + 4 quests lore (``seed_lore_codex`` /
``apply_lore_discovery`` / ``lore_codex_view`` / ``surface_rumour``,
EXP-P2-12) + 1 equipment (``scale_build``, EXP-P2-17) = 7 new rows;
219 -> 226 routes (pinned in test_mechanics_routes).

Singleton decisions (evidence-based, L2-ROUTES-04): ``economy`` is
already in ``_STATEFUL_SEGMENTS`` for the ledger rows (its
``__init__`` owns the LedgerStore-per-root cache + lock) and sharing
that singleton is harmless for ``vendor-price-breakdown`` — the
method is pure dict-in/dict-out and assigns no instance state.
``cosmetics`` / ``quests`` / ``equipment`` stay per-request:
``CosmeticsMechanicsService`` / ``QuestsMechanicsService`` define no
``__init__`` and no method assigns instance state (only the static
``_run`` logging helper uses ``self``), and
``WeaponCustomizationService`` likewise defines no ``__init__`` and
assigns no instance state — the lore codex ``entries`` / ``rumours``
lists are plain dicts threaded by the caller between POSTs, which is
exactly what the continuity tests pin.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
# Segment naming as-read from the pre-existing rows (vendor-quote /
# pack-price / rumour-tick / resolve-build etc.): POST /<segment>/<kebab>.
ECONOMY_URLS = ("vendor-price-breakdown",)
COSMETICS_URLS = ("pack-versions",)
QUESTS_URLS = (
    "seed-lore-codex",
    "apply-lore-discovery",
    "lore-codex-view",
    "surface-rumour",
)
EQUIPMENT_URLS = ("scale-build",)

_TABLE = {"base_prices": {"timber": 12.0, "wheat": 4.0}}
_PACKS = [
    {"id": "ember#pack_ember_knight", "version": "1.0", "item_ids": ["a#1", "a#2"]},
    {"id": "ember#pack_ember_knight", "version": "2.0", "item_ids": ["a#1", "a#3"]},
    {
        "id": "ember#pack_ember_knight",
        "version": "3.0",
        "status": "retired",
        "item_ids": ["a#1", "a#3", "a#4"],
        "superseded_by": "2.0",
    },
]
_MARKERS = [
    {
        "id": 3,
        "type": "lair",
        "name": "Ember Lair",
        "note": "Smoke rises here.",
        "burg_id": 9,
    },
    {"id": 4, "type": "fair", "name": "", "note": "Market day.", "burg_id": None},
    {"id": 5, "type": "ruin_monument", "note": "", "burg_id": 1},  # no body -> skipped
    {
        "id": 3,
        "type": "lair",
        "name": "Duplicate",
        "note": "dup",
        "burg_id": 9,
    },  # dedupe
]
_BURG_NOTES = [
    {"id": "n1", "burg_id": 9, "text": "A port of salt traders."},
    {"id": "n2", "burg_id": 12, "text": ""},  # skipped (no body)
]
_RUMOURS = [
    {"id": "r.b", "subject_ref": "marker:3", "held_at": ["b1"]},
    {"id": "r.a", "subject_ref": "burg:9", "held_at": ["b1", "b2"]},
    {"id": "r.c", "subject_ref": "marker:4", "held_at": ["b2"]},
]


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


def test_l2_routes04_registered_and_counted(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    for segment, suffixes in (
        ("economy", ECONOMY_URLS),
        ("cosmetics", COSMETICS_URLS),
        ("quests", QUESTS_URLS),
        ("equipment", EQUIPMENT_URLS),
    ):
        for suffix in suffixes:
            assert f"/{segment}/{suffix}" in paths
    # Segment totals: economy 11 pre-existing + 1 L2-ROUTES-04;
    # cosmetics 5 + 1; quests 4 + 4; equipment 3 + 1.
    # Full-router count (226) is pinned in test_mechanics_routes.
    assert len([p for p in paths if p.startswith("/economy/")]) == 12
    assert len([p for p in paths if p.startswith("/cosmetics/")]) == 6
    assert len([p for p in paths if p.startswith("/quests/")]) == 8
    assert len([p for p in paths if p.startswith("/equipment/")]) == 4
    # Singleton decisions: economy already stateful (ledger rows) and
    # harmlessly shared for the pure breakdown row; the other three
    # segments are stateless / dict-threaded, per-request.
    assert "economy" in _STATEFUL_SEGMENTS
    assert "cosmetics" not in _STATEFUL_SEGMENTS
    assert "quests" not in _STATEFUL_SEGMENTS
    assert "equipment" not in _STATEFUL_SEGMENTS


def test_economy_price_breakdown_steps_present(client):
    # Hand anchor (doc §2.2): timber base 12, glut scarcity 0.7
    # (stock/cover 2.0), allied 0.95 -> 12 x 0.7 x 0.95 = 7.98.
    resp = client.post(
        f"{BASE}/economy/vendor-price-breakdown",
        json={
            "side": "buy_from_vendor",
            "good": "timber",
            "qty": 1.0,
            "price_table": _TABLE,
            "stock": 20.0,
            "target_cover": 10.0,
            "relation_state": "allied",
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["unit_price"] == pytest.approx(7.98)
    assert body["reference_price"] == pytest.approx(8.4)
    assert body["base_price"] == 12.0
    assert body["scarcity_factor"] == pytest.approx(0.7)
    assert body["relation_mult"] == pytest.approx(0.95)
    steps = body["steps"]
    names = [s["name"] for s in steps]
    assert names[0] == "base_price"
    assert names[-1] == "final_clamp"
    assert "spread" not in names  # buy side has no buyback spread
    # Running values chain: each step == previous x multiplier, and the
    # final step lands exactly on the unit price.
    prev = steps[0]["value_after"]
    assert prev == body["base_price"]
    for step in steps[1:]:
        assert step["value_after"] == pytest.approx(prev * step["multiplier"])
        prev = step["value_after"]
    assert steps[-1]["value_after"] == pytest.approx(body["unit_price"])


def test_cosmetics_pack_versions_resolve(client):
    # Pack-version resolve semantics in the report: newest active
    # revision (2.0) is the only acquirable one; superseded + retired
    # revisions stay usable by existing owners (can_use) but close
    # new acquisition (can_acquire False).
    resp = client.post(
        f"{BASE}/cosmetics/pack-versions",
        json={"packs": _PACKS, "pack_id": "ember#pack_ember_knight"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["pack_id"] == "ember#pack_ember_knight"
    assert body["latest_version"] == "3.0"
    assert body["latest_active_version"] == "2.0"
    assert body["usable_versions"] == ["1.0", "2.0", "3.0"]
    assert body["acquirable_versions"] == ["2.0"]
    by_version = {row["version"]: row for row in body["versions"]}
    assert by_version["1.0"]["effective_status"] == "superseded"
    assert by_version["1.0"]["superseded_by"] == "2.0"
    assert by_version["2.0"]["effective_status"] == "active"
    assert by_version["2.0"]["can_acquire"] is True
    assert by_version["3.0"]["effective_status"] == "retired"
    for row in body["versions"]:
        assert row["can_use"] is True


def test_quests_codex_seed_discover_view_continuity(client):
    # Seed -> discover -> view, threading the returned plain entry
    # dicts between POSTs (no server-side codex state).
    seeded = client.post(
        f"{BASE}/quests/seed-lore-codex",
        json={"markers": _MARKERS, "burg_notes": _BURG_NOTES},
    )
    assert seeded.status_code == 200
    seeded_body = seeded.json()
    assert seeded_body["status"] == "ok"
    assert seeded_body["entry_count"] == 3
    assert [e["id"] for e in seeded_body["entries"]] == [
        "lore:marker:3",
        "lore:marker:4",
        "lore:note:n1",
    ]
    assert all(e["discovered"] is False for e in seeded_body["entries"])

    applied = client.post(
        f"{BASE}/quests/apply-lore-discovery",
        json={
            "entries": seeded_body["entries"],
            "subject_refs": ["marker:3"],
            "trigger": "arrival",
        },
    )
    assert applied.status_code == 200
    applied_body = applied.json()
    assert applied_body["newly_discovered_ids"] == ["lore:marker:3"]
    assert applied_body["matched_refs"] == ["marker:3"]

    # Replay is idempotent: nothing new discovered.
    replay = client.post(
        f"{BASE}/quests/apply-lore-discovery",
        json={
            "entries": applied_body["entries"],
            "subject_refs": ["marker:3"],
            "trigger": "arrival",
        },
    )
    assert replay.status_code == 200
    assert replay.json()["newly_discovered_ids"] == []

    view = client.post(
        f"{BASE}/quests/lore-codex-view",
        json={"entries": applied_body["entries"]},
    )
    assert view.status_code == 200
    view_body = view.json()
    assert [e["id"] for e in view_body["entries"]] == ["lore:marker:3"]
    assert view_body["report"]["discovered_count"] == 1
    assert view_body["report"]["hidden_ids"] == ["lore:marker:4", "lore:note:n1"]
    assert view_body["report"]["total"] == 3

    # Seeded rumour surface at a burg holding rumours (deterministic).
    surfaced = client.post(
        f"{BASE}/quests/surface-rumour",
        json={"rumours": _RUMOURS, "burg_id": "b2", "seed": 3},
    )
    assert surfaced.status_code == 200
    surfaced_body = surfaced.json()
    assert surfaced_body["surfaced"] is True
    assert surfaced_body["rumour"]["id"] in {"r.a", "r.c"}
    assert surfaced_body["burg_id"] == "b2"


def test_equipment_scale_build_anchor_and_raises(client):
    # Hand anchor: rifle base damage 33.0 + 2.4 scaling = 35.4.
    resp = client.post(
        f"{BASE}/equipment/scale-build",
        json={"item_id": "rifle", "attributes": {"STR": 30, "AGI": 20, "INT": 10}},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["stats"]["damage"] == pytest.approx(35.4)
    assert body["archetype"] == "rifle"
    assert body["scaling"]["mode"] == "hybrid"
    assert body["scaling"]["weapon_class"] == "rifle"
    assert body["scaling"]["bonus_damage"] == pytest.approx(2.4)

    # Scaling is raises-only on bad input: unknown attribute and
    # unknown item both surface as typed 400s (field-tagged).
    bad_attr = client.post(
        f"{BASE}/equipment/scale-build",
        json={"item_id": "rifle", "attributes": {"LUCK": 30}},
    )
    assert bad_attr.status_code == 400
    assert bad_attr.json()["detail"]["details"]["field"] == "attributes"

    bad_item = client.post(
        f"{BASE}/equipment/scale-build",
        json={"item_id": "no_such_item", "attributes": {"STR": 30}},
    )
    assert bad_item.status_code == 400
    assert (
        "unknown_item:no_such_item" in bad_item.json()["detail"]["details"]["reasons"]
    )


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    codex = client.post(
        f"{BASE}/quests/seed-lore-codex",
        json={"markers": _MARKERS, "burg_notes": _BURG_NOTES},
    )
    assert codex.status_code == 503
    assert "disabled" in codex.json()["detail"]["error"].lower()

    breakdown = client.post(
        f"{BASE}/economy/vendor-price-breakdown",
        json={
            "good": "timber",
            "price_table": _TABLE,
            "stock": 20.0,
            "target_cover": 10.0,
        },
    )
    assert breakdown.status_code == 503
    assert "disabled" in breakdown.json()["detail"]["error"].lower()


def test_bad_input_400_typed(client):
    # Economy: missing price_table/stock/target_cover -> field=price_table.
    breakdown = client.post(
        f"{BASE}/economy/vendor-price-breakdown",
        json={"good": "timber"},
    )
    assert breakdown.status_code == 400
    assert breakdown.json()["detail"]["details"]["field"] == "price_table"

    # Cosmetics: unknown pack id -> foundation error preserved in details.
    ghost = client.post(
        f"{BASE}/cosmetics/pack-versions",
        json={"packs": _PACKS, "pack_id": "ember#pack_ghost"},
    )
    assert ghost.status_code == 400
    ghost_details = ghost.json()["detail"]["details"]
    assert ghost_details["field"] == "packs"
    assert ghost_details["foundation_error"] == "UnknownCosmeticItemError"

    # Quests: bogus discovery trigger -> typed 400, foundation error kept.
    seeded = client.post(
        f"{BASE}/quests/seed-lore-codex",
        json={"markers": _MARKERS, "burg_notes": _BURG_NOTES},
    )
    assert seeded.status_code == 200
    bogus = client.post(
        f"{BASE}/quests/apply-lore-discovery",
        json={
            "entries": seeded.json()["entries"],
            "subject_refs": ["marker:3"],
            "trigger": "bogus",
        },
    )
    assert bogus.status_code == 400
    bogus_details = bogus.json()["detail"]["details"]
    assert bogus_details["field"] == "entries"
    assert bogus_details["foundation_error"] == "QuestValidationError"
