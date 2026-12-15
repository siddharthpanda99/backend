"""L2-ROUTES-05 route tests: thin HTTP transport (EXP-P2-18/19/25).

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — the test_l2_routes04 pattern). Flag-on comes from the
conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).

Row count, precisely (from the three ``service_api`` files as-read):
1 combat (``martial_economy_hud``, EXP-P2-18) + 4 character loadout
(``set_saved_outfit_favourite`` / ``assign_loadout_slot`` /
``clear_loadout_slot`` / ``loadout_view``, EXP-CHAR-07 / EXP-P2-19) +
2 llm-dialogue (``assemble_context`` / ``generate_template_line``,
EXP-P2-25) = 7 new rows; 226 -> 233 routes (pinned in
test_mechanics_routes).

Singleton decisions (evidence-based, L2-ROUTES-05): all three segments
stay per-request, none joins ``_STATEFUL_SEGMENTS``.
``CombatMechanicsService`` defines no ``__init__`` and no method assigns
instance state (only the static ``_run`` logging helper uses ``self``);
``martial_economy_hud`` parses the caller's ``state``/``defense`` dicts
fresh per call — the pre-existing 20 combat rows already established
this in L2-ROUTES-03. ``CharacterMechanicsService.__init__`` stores
only the optional delegate (itself holding only optional def config),
and the 4 loadout methods never touch the delegate: they run the pure
``expansions2`` functions over a copy of the caller's wardrobe dict and
return ``resulting_state`` for the caller to thread between POSTs —
exactly what the continuity test pins. ``LlmDialogueMechanicsService``
defines no ``__init__`` and no method assigns instance state (only the
static ``_run`` helper uses ``self``); the assembled packet dict is
threaded by the caller into ``generate_template_line``. The
``llm-dialogue`` segment is new and hyphenated (kebab, like the method
suffixes the existing loop builds); the legacy underscore segments
(``ai_agents`` / ``food_web``) keep their URLs untouched.
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"
# Segment naming as-read from the pre-existing rows: POST /<segment>/<kebab>.
COMBAT_URLS = ("martial-economy-hud",)
CHARACTER_URLS = (
    "set-saved-outfit-favourite",
    "assign-loadout-slot",
    "clear-loadout-slot",
    "loadout-view",
)
LLM_DIALOGUE_URLS = ("assemble-context", "generate-template-line")

# CombatantState-shaped dict (foundation defaults fill the rest) +
# DefenseDef dict — the EXP-P2-18 hand-anchor fixture.
_COMBATANT = {
    "id": "hero",
    "hp": 75.0,
    "hp_max": 100.0,
    "stamina": 40.0,
    "stamina_max": 100.0,
    "posture": 25.0,
    "posture_max": 100.0,
    "state": "idle",
    "armor_hp": 12.0,
    "guard_drain_fraction": 0.3,
}
_DEFENSE = {
    "id": "guard.x",
    "guard_break_threshold": 0.8,
    "stamina_regen_delay_ms": 800.0,
    "stamina_regen_rate": 20.0,
}
# WardrobeState dict with two saved outfits (EXP-CHAR-07 shape).
_WARDROBE = {
    "agent_id": "agent-1",
    "equipped": {},
    "hidden_slots": [],
    "dye_overrides": {},
    "transmog": {},
    "saved_outfits": [
        {
            "name": "knight",
            "category": "combat",
            "equipped": {"head": "i1"},
            "hidden_slots": [],
            "dye_overrides": {},
            "transmog": {},
        },
        {"name": "travel", "equipped": {}},
    ],
    "active_saved_outfit": None,
    "instances": {},
}
_TEMPLATES = [
    {
        "line_id": "greet_1",
        "intent_id": "greeting",
        "text_template": "Hail, {persona.name} of {location_id}. Standing {relations.standing}.",
        "slots": ["persona.name", "location_id", "relations.standing"],
        "is_fallback": False,
    },
    {
        "line_id": "greet_fallback",
        "intent_id": "greeting",
        "text_template": "Hail, traveler.",
        "slots": [],
        "is_fallback": True,
    },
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


def test_l2_routes05_registered_and_counted(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    for segment, suffixes in (
        ("combat", COMBAT_URLS),
        ("character", CHARACTER_URLS),
        ("llm-dialogue", LLM_DIALOGUE_URLS),
    ):
        for suffix in suffixes:
            assert f"/{segment}/{suffix}" in paths
    # Segment totals: combat 20 pre-existing + 1 L2-ROUTES-05;
    # character 4 + 4; llm-dialogue 0 + 2. Full-router count (233) is
    # pinned in test_mechanics_routes.
    assert len([p for p in paths if p.startswith("/combat/")]) == 21
    assert len([p for p in paths if p.startswith("/character/")]) == 8
    assert len([p for p in paths if p.startswith("/llm-dialogue/")]) == 2
    # Singleton decisions: all three segments are stateless /
    # dict-threaded, per-request (see module docstring).
    assert "combat" not in _STATEFUL_SEGMENTS
    assert "character" not in _STATEFUL_SEGMENTS
    assert "llm-dialogue" not in _STATEFUL_SEGMENTS
    assert "llm_dialogue" not in _STATEFUL_SEGMENTS


def test_combat_martial_economy_hud_anchor(client):
    # Hand anchors (EXP-MART-04): stamina 40/100 = 0.4, (100-40)/20 per s
    # = 3000 ms to full; cost == stamina is affordable, cost 50 is not
    # (shortfall 10). Guard fraction_to_break: (0.8-0.3)/1.0 = 0.5.
    resp = client.post(
        f"{BASE}/combat/martial-economy-hud",
        json={"state": _COMBATANT, "defense": _DEFENSE, "move_costs": [30.0, 50.0]},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["combatant_id"] == "hero"
    assert body["state"] == "idle"
    assert body["hp"] == {"value": 75.0, "max": 100.0, "fraction": 0.75}
    assert body["stamina"]["fraction"] == pytest.approx(0.4)
    assert body["stamina"]["ms_to_full"] == 3000.0
    assert body["stamina"]["s_to_full"] == 3.0
    assert body["stamina"]["depleted"] is False
    assert body["posture"] == {
        "value": 25.0,
        "max": 100.0,
        "fraction": 0.25,
        "broken": False,
    }
    assert body["guard"]["fraction_to_break"] == pytest.approx(0.5)
    assert body["guard"]["at_break_threshold"] is False
    assert body["blocking"] is False
    assert body["affordability"] == [
        {"move_id": None, "cost": 30.0, "affordable": True, "shortfall": 0.0},
        {"move_id": None, "cost": 50.0, "affordable": False, "shortfall": 10.0},
    ]


def test_character_loadout_favourite_assign_view_clear_continuity(client):
    # Favourite -> assign -> view -> clear, threading the returned
    # plain wardrobe dicts between POSTs (no server-side wardrobe state).
    fav = client.post(
        f"{BASE}/character/set-saved-outfit-favourite",
        json={"state": _WARDROBE, "name": "knight", "favourite": True},
    )
    assert fav.status_code == 200
    fav_body = fav.json()
    assert fav_body["status"] == "ok" and fav_body["ok"] is True
    assert fav_body["name"] == "knight" and fav_body["favourite"] is True
    assert fav_body["resulting_state"]["saved_outfits"][0]["favourite"] is True
    assert "favourite" not in fav_body["resulting_state"]["saved_outfits"][1]

    assigned = client.post(
        f"{BASE}/character/assign-loadout-slot",
        json={
            "state": fav_body["resulting_state"],
            "slot": "combat",
            "saved_outfit_name": "knight",
        },
    )
    assert assigned.status_code == 200
    assigned_body = assigned.json()
    assert assigned_body["slot"] == "combat"
    assert assigned_body["saved_outfit"] == "knight"
    assert assigned_body["resulting_state"]["loadout_slots"] == {"combat": "knight"}

    view = client.post(
        f"{BASE}/character/loadout-view",
        json={"state": assigned_body["resulting_state"]},
    )
    assert view.status_code == 200
    view_body = view.json()
    assert view_body["favourites"] == ["knight"]
    assert view_body["loadouts"] == {"combat": "knight"}
    assert view_body["missing"] == []
    assert view_body["saved_outfit_count"] == 2

    cleared = client.post(
        f"{BASE}/character/clear-loadout-slot",
        json={"state": assigned_body["resulting_state"], "slot": "combat"},
    )
    assert cleared.status_code == 200
    cleared_body = cleared.json()
    assert cleared_body["slot"] == "combat"
    assert cleared_body["resulting_state"]["loadout_slots"] == {}

    view_after = client.post(
        f"{BASE}/character/loadout-view",
        json={"state": cleared_body["resulting_state"]},
    )
    assert view_after.status_code == 200
    assert view_after.json()["loadouts"] == {}
    assert view_after.json()["favourites"] == ["knight"]


def test_llm_dialogue_assemble_then_generate_continuity(client):
    # Assemble -> thread the packet dict into generate (identical
    # context_hash); the authored slot-fill wins over the fallback.
    assembled = client.post(
        f"{BASE}/llm-dialogue/assemble-context",
        json={
            "npc_id": "guard_1",
            "player_id": "player_1",
            "persona": {"name": "Bram"},
            "relations": {"standing": 20},
            "recent_turns": [{"speaker": "player_1", "text": "Hail."}],
            "location_id": "gate",
            "tick": 42.0,
        },
    )
    assert assembled.status_code == 200
    assembled_body = assembled.json()
    assert assembled_body["status"] == "ok"
    assert assembled_body["packet"]["persona"] == {"name": "Bram"}
    assert assembled_body["packet"]["location_id"] == "gate"
    assert assembled_body["context_hash"]

    generated = client.post(
        f"{BASE}/llm-dialogue/generate-template-line",
        json={
            "intent_id": "greeting",
            "packet": assembled_body["packet"],
            "templates": _TEMPLATES,
        },
    )
    assert generated.status_code == 200
    gen_body = generated.json()
    assert gen_body["status"] == "ok"
    assert gen_body["line"]["text"] == "Hail, Bram of gate. Standing 20."
    assert gen_body["template_line_id"] == "greet_1"
    assert gen_body["used_fallback"] is False
    # Threaded packet => identical context (no server-side state).
    assert gen_body["context_hash"] == assembled_body["context_hash"]

    # Persona dropped => the authored fallback line renders instead.
    stripped = dict(assembled_body["packet"])
    stripped["persona"] = {}
    fallback = client.post(
        f"{BASE}/llm-dialogue/generate-template-line",
        json={"intent_id": "greeting", "packet": stripped, "templates": _TEMPLATES},
    )
    assert fallback.status_code == 200
    assert fallback.json()["used_fallback"] is True
    assert fallback.json()["line"]["text"] == "Hail, traveler."


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")

    hud = client.post(
        f"{BASE}/combat/martial-economy-hud",
        json={"state": _COMBATANT, "defense": _DEFENSE},
    )
    assert hud.status_code == 503
    assert "disabled" in hud.json()["detail"]["error"].lower()

    view = client.post(f"{BASE}/character/loadout-view", json={"state": _WARDROBE})
    assert view.status_code == 503
    assert "disabled" in view.json()["detail"]["error"].lower()

    assemble = client.post(
        f"{BASE}/llm-dialogue/assemble-context",
        json={"npc_id": "guard_1", "player_id": "player_1"},
    )
    assert assemble.status_code == 503
    assert "disabled" in assemble.json()["detail"]["error"].lower()


def test_bad_input_400_typed(client):
    # Combat: negative move cost -> typed 400, field-tagged move_costs.
    hud = client.post(
        f"{BASE}/combat/martial-economy-hud",
        json={"state": _COMBATANT, "move_costs": [-1.0]},
    )
    assert hud.status_code == 400
    hud_details = hud.json()["detail"]["details"]
    assert hud_details["field"] == "move_costs"
    assert hud_details["foundation_error"] == "ValueError"

    # Character: unknown saved outfit -> typed 400, conflicts preserved.
    ghost = client.post(
        f"{BASE}/character/assign-loadout-slot",
        json={"state": _WARDROBE, "slot": "combat", "saved_outfit_name": "ghost"},
    )
    assert ghost.status_code == 400
    ghost_details = ghost.json()["detail"]["details"]
    assert ghost_details["field"] == "state"
    assert ghost_details["foundation_error"] == "SavedOutfitConflictError"
    assert ghost_details["conflicts"] == ["unknown_saved_outfit:ghost"]

    # LLM-dialogue: unrenderable intent (persona.name missing, no
    # fallback template in the catalogue) -> typed 400 with missing_slots.
    packet = {
        "npc_id": "guard_1",
        "player_id": "player_1",
        "persona": {},
        "relations": {"standing": 20},
        "quest_state": {},
        "world_facts": {},
        "recent_turns": [],
        "location_id": "gate",
        "tick": 42.0,
    }
    gen = client.post(
        f"{BASE}/llm-dialogue/generate-template-line",
        json={"intent_id": "greeting", "packet": packet, "templates": _TEMPLATES[:1]},
    )
    assert gen.status_code == 400
    gen_details = gen.json()["detail"]["details"]
    assert gen_details["field"] == "intent_id"
    assert gen_details["missing_slots"] == ["persona.name"]
