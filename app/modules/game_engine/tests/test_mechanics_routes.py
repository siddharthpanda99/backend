"""Mechanics thin-route tests (INT-3c): minimal app, real service paths.

Builds a local app mounting ONLY the mechanics router at
``/api/v1/game-engine/mechanics`` (the shared conftest mounts the
terraforge router; this module shadows the ``app``/``client`` fixtures
locally — no conftest edit, the customization-test pattern). Flag-on
comes from the conftest autouse fixture (``GAME_ENGINE_ENABLED=1``).
"""

from __future__ import annotations

from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BASE = "/api/v1/game-engine/mechanics"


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


def test_all_mechanics_routes_registered_post(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import router

    post_routes = [r for r in router.routes if "POST" in (r.methods or set())]
    # 163 = 156 (INT-3c 109 + INT-3d 21 + INT-3e 3 + INT-3g 16 + INT-3h 3
    # + 4 TF-ECON-03b economy ledger rows: ledger-append / ledger-replay /
    # ledger-snapshot / ledger-verify over expansions2.LedgerStore; vehicle
    # *customization* still stays on customization_router, not duplicated
    # here; time ephemeris alias still omitted)
    # + 7 TF-CRAFT-01c crafting queue rows (queue-enqueue / queue-tick /
    # queue-cancel / queue-rush / consume-production / staffing-demand /
    # input-starvation over the TF-CRAFT-01b stateless facade; crafting is
    # NOT stateful — queue dicts are threaded by the caller per request).
    # + 17 L2-ROUTES-01 rows (9 stealth-3 over L2-EXPOSE-01: disguise-check /
    # disguised-stimuli / interrogate / notoriety-report-witness /
    # notoriety-tick / notoriety-tier / knock-out / drag-body / hide-body;
    # 8 nemesis over L2-EXPOSE-02: resolve-interrogation / order-outcome /
    # vendetta-ambush-schedule / record-tactic-interaction /
    # suggest-trait-mutations / adaptation-summary / resolve-fortress-assault /
    # select-bark; neither segment is stateful — ledger/counter/nemesis
    # dicts are threaded by the caller per request).
    # + 24 L2-ROUTES-02 social expansion rows over L2-EXPOSE-03:
    # make-memory-event / record-memory / sync-faction-to-edge /
    # sync-diplomacy-pair / pair-effective-dims / evaluate-diplomacy-state /
    # apply-diplomacy-transition / evaluate-bond / register-bond /
    # dissolve-bond / jealousy-flags / breakup-report / record-breakup /
    # bond-is-grieving / issue-loan / accrue-interest / repay-loan /
    # forgive-loan / debt-forgiveness-event / apply-debt-forgiveness /
    # gossip-tick / eligible-greetings / pick-greeting /
    # pick-greeting-for-edge; social is NOT stateful — store state +
    # loans/bonds/gossip/lifecycle dicts are threaded by the caller.
    # + 15 L2-ROUTES-03 fighting rows on the existing combat segment
    # over L2-EXPOSE-04: evaluate-brutality / evaluate-brutalities /
    # brutality-gate / finisher-gore-gate / finisher-cosmetic-pack /
    # gated-finish-check / fatal-blow-spend-result / fatal-blow-gain /
    # fatal-blow-try-spend / tag-call-assist / tag-resolve-tag /
    # tag-assist-cooldown-remaining / input-buffer-push /
    # input-buffer-drain / input-buffer-flush; combat is NOT stateful —
    # meter_state / tag_state / buffer dicts are threaded by the caller.
    # + 7 L2-ROUTES-04 rows: economy vendor-price-breakdown (EXP-P2-11,
    # route-local request model — no service_api model exists; economy
    # already stateful for ledger rows, harmless for this pure row) /
    # cosmetics pack-versions (EXP-P2-13) / quests seed-lore-codex +
    # apply-lore-discovery + lore-codex-view + surface-rumour
    # (EXP-P2-12; codex entries / rumours dict-threaded by the caller) /
    # equipment scale-build (EXP-P2-17); cosmetics / quests / equipment
    # are NOT stateful (no __init__ / no instance-state assignment).
    # + 7 L2-ROUTES-05 rows: combat martial-economy-hud (EXP-P2-18;
    # stateless — no __init__, state/defense dicts parsed per call) /
    # character set-saved-outfit-favourite + assign-loadout-slot +
    # clear-loadout-slot + loadout-view (EXP-P2-19; __init__ stores
    # only the delegate, loadout methods run pure expansions2 fns over
    # copied wardrobe dicts threaded by the caller) / llm-dialogue
    # assemble-context + generate-template-line (EXP-P2-25; new kebab
    # segment, stateless — no __init__, packet dict threaded by the
    # caller); none of combat / character / llm-dialogue is stateful.
    # + 4 L2-ROUTES-06 rows on the new detective segment over
    # L2-EXPOSE-05: collect-clue / deduction-report / accusation-score /
    # case-report; detective is NOT stateful (no __init__ / no
    # instance-state assignment; case/clue/link/solution dicts are
    # threaded by the caller).
    # + 5 L2-ROUTES-07 rows: nemesis apply-shaming (EXP-P2-32;
    # stateless — nemesis dict parsed fresh per call, updated dict
    # threaded by the caller) / multiplayer new-rating-record +
    # apply-rating-result + make-ticket + form-matches (EXP-P2-30;
    # stateless — no __init__ / no instance-state assignment, rating
    # records / tickets dict-threaded by the caller); neither nemesis
    # nor multiplayer is stateful for these rows.
    # + 6 L2-ROUTES-11 rows on the existing traversal segment over
    # L2-EXPOSE-06: wrap-rope / step-wrapped-swing / unwrap-rope /
    # effective-rope / rope-path / validate-wrap; traversal is NOT
    # stateful (no __init__ / no instance-state assignment; the rope
    # state dict is threaded by the caller between POSTs).
    # + 2 L2-ROUTES-12 rows on the existing farming segment over
    # FarmingMechanicsService (EXP-P2-51): advance-work-order /
    # tick-work-orders; farming is NOT stateful (no __init__ / no
    # instance-state assignment; a fresh FarmSim is built per call and
    # the order/plot dicts are deep-copied in and threaded by the
    # caller between POSTs).
    # + 1 L2-ROUTES-13 row on the existing combat segment over
    # CombatMechanicsService (EXP-P2-52): melee-sequence-simulation;
    # combat is NOT stateful (no __init__ / no instance-state
    # assignment; the combo is resolved fresh per call and the
    # caller's press rows run through the pure simulation).
    # + 4 L2-ROUTES-14 rows on the new assets segment over
    # AssetsMechanicsService (EXP-P2-56): evaluate-acceptance /
    # evaluate-fixture-harness / validate-manifest / preset-catalogue;
    # assets is NOT stateful (no __init__ / no instance-state
    # assignment; evaluation is pure over the caller's manifest
    # dict(s), deep-copied per call, gate failures are quarantine
    # data).
    # + 89 WAVE0-2/6-ROUTES rows (save 5 / events 6 / survival 7 /
    # inventory 6 / security 14 / crowd 8 / hunting 9 / law 13 /
    # factions 6 / psych 5 / discovery 5 / vehicles-combat 5 — the
    # Wave 0-2/6 mechanics facades; all eleven stateful segments join
    # _STATEFUL_SEGMENTS except inventory, which is stateless with a
    # caller-threaded state dict).
    # + 15 WAVE0-2/6-ROUTES-R2 rows (mining 11 over
    # MiningMechanicsService / cosmos 4 over CosmosMechanicsService —
    # the round-2 facades; both segments are STATEFUL and join
    # _STATEFUL_SEGMENTS: mining owns its deposit/cell/survey/packet/
    # lot registries, cosmos its system registry + surface cache;
    # cosmos gates on TERRAFORGE_COSMOS_ENABLED inside the service;
    # the system_at_tick alias and clear_registry helper excluded).
    # Count measured live from the imported router 2026-12-15 (255),
    # updated for WAVE0-2/6-ROUTES (+89 = 344) and R2 (+15 = 359).
    # + 8 WAVE5C-ROUTES rows on the new space segment over
    # SpaceMechanicsService (register-ship / get-ship / plan-burn /
    # apply-burn / refuel-ship / propagate-ship / scan-salvage /
    # claim-salvage; space is STATEFUL — it owns its ship + salvage
    # registries, and gates on GAME_ENGINE_ENABLED inside the service
    # with no sub-flag; plan-burn binds the route-local model
    # (_SpacePlanBurnRequest — the service model names to_orbit but
    # the method takes to_orbit_or_delta_v); the propagate alias and
    # the clear_registry test helper are excluded).
    # + 27 MECHANICS-R4-ROUTES rows (medical 3 over
    # MedicalMechanicsService — triage / apply-treatment / tick-patient,
    # NOT stateful, patient dict threaded by the caller; missions 8
    # over MissionGraphService — STATEFUL, graph + fact store +
    # profile states, load-state binds the route-local model
    # (_MissionsLoadStateRequest — the service model names state but
    # the method takes snapshot) and dump-state the aliased model, the
    # set_fact alias excluded; detective-evidence 16 over
    # DetectiveEvidenceService — STATEFUL, custody/feed/hypothesis
    # registries, every method binds a route-local model because the
    # service_api layer defines none, the reset helper excluded).
    # + 87 MECHANICS-R5-ROUTES rows (table-games 8 / mobility 4 /
    # training 6 / rpg-condition 3 / combat-flanking 15 /
    # stealth-sensors 5 / factions-logistics 10 / infection-mutations
    # 4 / destruction-nav 11 / law-evidence 14 / builds 7 — the
    # round-5 facades; ALL eleven segments are STATEFUL and join
    # _STATEFUL_SEGMENTS, each owning instance registries its op
    # sequences depend on between POSTs; destruction-nav is a new
    # segment (its router singleton is wired with the save snapshot
    # store — see mechanics_router._service_for); route-local models
    # bind where the service_api layer defines none or a service
    # model's field names mismatch the method signature, per the
    # router docstring's Signature deviations).
    # + 17 SETTLEMENT-BUILDER-ROUTES rows on the existing settlement
    # segment over SettlementMechanicsService: 8 supply-lines/themes
    # (transport-report-to-supply-edges / shared-stocks-by-class /
    # cover-deficit / settlement-theme-catalogue / settlement-themes-for /
    # settlement-theme-by-id / catalogue-is-disjoint-from-ssot-c /
    # select-settlement-theme) + 8 builder rows (building-catalogue /
    # building-def-by-id / settlement-presets / adapt-parcel /
    # place-building / store-building / scrap-building / move-building,
    # gated by SETTLEMENT_BUILDER_ENABLED inside the service) +
    # restore-on-start; the segment is now STATEFUL (its singleton owns
    # the builder persistence store restore-on-start reads).
    # + 2 WORLD-HOST-ROUTES rows on the new world-host segment over
    # WorldHostService (tick-world / get-world-state; dump/load/
    # register-adapter host ops excluded — no @node, composition-time).
    # world-host is STATEFUL (singleton = get_default_host()).
    # + 1 DETECTIVE-TICK-ROUTES row on the existing detective segment
    # over DetectiveTickService (tick-case; stateLESS like the other
    # detective rows — case dict threaded by the caller, binds its
    # TickCaseRequest service model verbatim).
    # + 5 ACTIVITY-MINIGAME-ROUTES rows (T059 follow-up) on the existing
    # ui segment over UiMechanicsService (fishing-session-run /
    # qte-generate-sequence / qte-evaluate / rhythm-generate-grid /
    # rhythm-score; stateLESS — no __init__ / no instance state, the
    # activity methods rebuild their session/sequence/grid per call;
    # each binds its service request model verbatim).
    # + 1 RIG-INFO-ROUTES row on the existing animation segment over the
    # dedicated RigInfoService facade (rig-info; gates on
    # GAME_ENGINE_ENABLED and delegates to the morph-library GLB probe;
    # animation stays NOT stateful).
    assert len(post_routes) == 507
    assert len(router.routes) == 507


def test_rpg_compute_stats_200_shape(client):
    resp = client.post(
        f"{BASE}/rpg/compute-stats",
        json={
            "base_attrs": {"str": 18.0},
            "modifiers": [
                {
                    "target_stat": "str",
                    "kind": "flat",
                    "value": 2.0,
                    "source_id": "gear",
                }
            ],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["stats"]["str"] == pytest.approx(20.0)
    assert body["modifier_count"] == 1


def test_stealth_sample_perception_200_shape(client):
    resp = client.post(
        f"{BASE}/stealth/sample-perception",
        json={
            "observer": {"id": "g1", "pos": [0.0, 0.0, 0.0], "facing_yaw_deg": 0.0},
            "targets": [{"id": "p1", "pos": [10.0, 0.0, 0.0]}],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    vision = [s for s in body["stimuli"] if s["sense"] == "vision"]
    assert vision and vision[0]["strength"] > 0.0


def test_nemesis_generate_200_deterministic(client):
    payload = {"seed": 42, "tier": "captain", "archetype": "warrior"}
    first = client.post(f"{BASE}/nemesis/generate-nemesis", json=payload)
    second = client.post(f"{BASE}/nemesis/generate-nemesis", json=payload)
    assert first.status_code == 200 and second.status_code == 200
    assert first.json()["nemesis"] == second.json()["nemesis"]  # seeded determinism
    assert first.json()["nemesis"]["id"]


def test_loot_list_builtin_tables_200_empty_body(client):
    resp = client.post(f"{BASE}/loot/list-builtin-tables", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert "loot.wolf_pack" in body["table_ids"]


def test_spend_skill_points_missing_tree_400_typed(client):
    resp = client.post(
        f"{BASE}/rpg/spend-skill-points",
        json={"state": {"points": 1, "ranks": {}}, "node_ids": ["power"]},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert "tree" in detail["details"]["field"]


def test_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/rpg/compute-stats",
        json={"base_attrs": {"str": 10.0}},
    )
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


def test_equipment_resolve_build_200_anchor(client):
    # INT-3e: (33 rifle base + 5 heavy receiver) x 1.25 Mighty = 47.5.
    resp = client.post(
        f"{BASE}/equipment/resolve-build",
        json={
            "item_id": "rifle",
            "installed": {"receiver": "parts:rifle_receiver_heavy"},
            "affix_ids": ["equipment:mighty"],
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["stats"]["damage"] == pytest.approx(47.5)
    assert body["archetype"] == "rifle"


def test_equipment_list_catalogue_200_empty_body(client):
    resp = client.post(f"{BASE}/equipment/list-catalogue", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["archetype_names"] == ["pistol", "rifle", "sniper", "shotgun"]


def test_unknown_module_path_404(client):
    resp = client.post(f"{BASE}/nope/nope", json={})
    assert resp.status_code == 404


# ----------------------------------------------------------------------
# WAVE0-2/6-ROUTES: save / events / survival / inventory / security /
# crowd / hunting / law / factions / psych / discovery /
# vehicles-combat registrations (89 rows, 255 -> 344).
# ----------------------------------------------------------------------

WAVE0_2_6_SEGMENT_COUNTS = {
    "save": 5,
    "events": 6,
    "survival": 7,
    "inventory": 6,
    "security": 14,
    "crowd": 8,
    "hunting": 9,
    "law": 13,
    "factions": 6,
    "psych": 5,
    "discovery": 5,
    "vehicles-combat": 5,
}

WAVE0_2_6_STATEFUL = {
    "save",
    "events",
    "survival",
    "security",
    "crowd",
    "hunting",
    "law",
    "factions",
    "psych",
    "discovery",
    "vehicles-combat",
}


def test_wave0_2_6_registered_counts_and_stateful(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    for segment, expected in WAVE0_2_6_SEGMENT_COUNTS.items():
        actual = {p for p in paths if p.startswith(f"/{segment}/")}
        assert len(actual) == expected, segment
    # Singleton decisions: stateful facades share one router-local
    # instance per service class; inventory stays per-request.
    assert WAVE0_2_6_STATEFUL <= set(_STATEFUL_SEGMENTS)
    assert "inventory" not in _STATEFUL_SEGMENTS
    # vehicles/apply-damage still belongs to the drivable facade; the
    # combat registry lives on its own segment (no path collision).
    assert "/vehicles/apply-damage" in paths
    assert "/vehicles-combat/apply-damage" in paths


def test_wave0_2_6_smoke_every_segment_not_404(client):
    # One representative POST per new segment with an empty body:
    # 200 (read/default-state ops) or a typed 400 (lookup ops) are
    # both non-404; a 404 would mean the route never registered.
    smoke_paths = [
        "/save/list-saves",
        "/events/list-events",
        "/survival/get-physiology-state",
        "/inventory/get-encumbrance",
        "/security/get-network-state",
        "/crowd/list-agents",
        "/hunting/species-table",
        "/law/list-units",
        "/factions/get-territory-map",
        "/psych/get-psych-state",
        "/discovery/get-discoveries",
        "/vehicles-combat/vehicle-state",
    ]
    for path in smoke_paths:
        resp = client.post(f"{BASE}{path}", json={})
        assert resp.status_code != 404, path
        assert resp.status_code in (200, 400), (path, resp.status_code, resp.text)


def test_save_create_list_load_continuity(client):
    # Stateful segment: the sealed save created in one POST must be
    # listable/loadable in later POSTs (one shared service instance).
    profile_id = "wave0-save-profile"
    created = client.post(
        f"{BASE}/save/create-save",
        json={
            "profile_id": profile_id,
            "payload": {"scene": "harbour", "hp": 7},
            "schema_version": 1,
        },
    )
    assert created.status_code == 200, created.text
    cbody = created.json()
    assert cbody["status"] == "ok"
    assert cbody["profile_id"] == profile_id
    save_id = cbody["save_id"]
    assert save_id

    listed = client.post(f"{BASE}/save/list-saves", json={"profile_id": profile_id})
    assert listed.status_code == 200, listed.text
    lbody = listed.json()
    assert lbody["status"] == "ok"
    assert lbody["count"] >= 1
    assert save_id in {s["slot_id"] for s in lbody["saves"]} | {
        s.get("save_id") for s in lbody["saves"]
    }

    loaded = client.post(f"{BASE}/save/load-save", json={"save_id": save_id})
    assert loaded.status_code == 200, loaded.text
    assert loaded.json()["status"] == "ok"


def test_survival_get_tick_eat_continuity(client):
    # Stateful segment: physiology persists across POSTs per profile.
    # profile_id is not a declared request field; the service models
    # ride extra="allow", so it passes through model_dump().
    profile_id = "wave0-survival-profile"
    got = client.post(
        f"{BASE}/survival/get-physiology-state", json={"profile_id": profile_id}
    )
    assert got.status_code == 200, got.text
    gbody = got.json()
    assert gbody["status"] == "ok"
    assert gbody["profile_id"] == profile_id

    ticked = client.post(
        f"{BASE}/survival/tick-physiology",
        json={"profile_id": profile_id, "dt_seconds": 60.0},
    )
    assert ticked.status_code == 200, ticked.text
    assert ticked.json()["profile_id"] == profile_id

    ate = client.post(
        f"{BASE}/survival/apply-eat",
        json={"profile_id": profile_id, "nutrition": 10.0},
    )
    assert ate.status_code == 200, ate.text
    abody = ate.json()
    assert abody["status"] == "ok"
    assert abody["profile_id"] == profile_id
    assert "state" in abody


def test_law_configure_add_unit_report_get_wanted(client):
    # Stateful segment: zone graph + unit + wanted profile persist
    # across POSTs on the one shared LawMechanicsService instance.
    configured = client.post(
        f"{BASE}/law/configure-world",
        json={
            "zones": ["wave0-a", "wave0-b"],
            "distances": {"wave0-a": {"wave0-b": 10.0}},
        },
    )
    assert configured.status_code == 200, configured.text
    assert configured.json()["status"] == "ok"

    unit = client.post(
        f"{BASE}/law/add-unit",
        json={"unit_id": "wave0-unit-1", "kind": "patrol", "zone": "wave0-a"},
    )
    assert unit.status_code == 200, unit.text
    assert unit.json()["status"] == "ok"

    reported = client.post(
        f"{BASE}/law/report-crime",
        json={
            "profile_id": "wave0-suspect",
            "crime_type": "theft",
            "zone": "wave0-a",
            "witnesses": 2,
        },
    )
    assert reported.status_code == 200, reported.text
    rbody = reported.json()
    assert rbody["status"] == "ok"
    assert rbody["heat_gain"] > 0.0

    wanted = client.post(f"{BASE}/law/get-wanted", json={"profile_id": "wave0-suspect"})
    assert wanted.status_code == 200, wanted.text
    wbody = wanted.json()
    assert wbody["status"] == "ok"
    assert wbody["profile"]["profile_id"] == "wave0-suspect"


def test_wave0_2_6_flag_off_503_typed(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/save/create-save",
        json={"profile_id": "wave0-flag-off", "payload": {"x": 1}},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


def test_vehicles_combat_flag_off_names_subflag(client, monkeypatch):
    # vehicles-combat gates on GAME_MECHANICS_VEHICLES_ENABLED
    # (parent-chained to the disabled master) inside the service.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/vehicles-combat/vehicle-state", json={"vehicle_id": "wave0-v"}
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "GAME_MECHANICS_VEHICLES_ENABLED" in detail["error"]
    assert detail["details"] == {"flag": "GAME_MECHANICS_VEHICLES_ENABLED"}


# ----------------------------------------------------------------------
# WAVE0-2/6-ROUTES-R2: mining / cosmos registrations (15 rows,
# 344 -> 359). Both facades are stateful; mining binds its service
# request models verbatim, cosmos atmosphere-query binds the
# route-local model (its service model declares planet_id, which the
# method does not accept — clients send planet + system_id).
# ----------------------------------------------------------------------

MINING_COSMOS_SEGMENT_COUNTS = {
    "mining": 11,
    "cosmos": 4,
}


def test_mining_cosmos_registered_counts_and_stateful(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    for segment, expected in MINING_COSMOS_SEGMENT_COUNTS.items():
        actual = {p for p in paths if p.startswith(f"/{segment}/")}
        assert len(actual) == expected, segment
    # Singleton decisions: both round-2 facades own instance registries
    # their op sequences depend on between POSTs.
    assert {"mining", "cosmos"} <= set(_STATEFUL_SEGMENTS)
    # Exclusions: the system_at_tick alias and the clear_registry
    # test-isolation helper get no route (ephemeris / reset_state
    # precedents); the canonical get-system-at-tick does.
    assert "/cosmos/system-at-tick" not in paths
    assert "/cosmos/clear-registry" not in paths
    assert "/cosmos/get-system-at-tick" in paths


def test_mining_generate_get_extract_continuity(client):
    # Stateful segment: deposits seeded in one POST stay addressable
    # (and extractable) in later POSTs on the one shared instance.
    generated = client.post(
        f"{BASE}/mining/generate-deposits",
        json={
            "seed": 7,
            "cells": [{"cell_id": "r2-c0", "x": 0.0, "y": 0.0}],
            "zone_id": "zone_r2",
            "veins_per_cell": 1,
        },
    )
    assert generated.status_code == 200, generated.text
    gbody = generated.json()
    assert gbody["status"] == "ok"
    assert gbody["count"] >= 1
    deposit_id = gbody["deposits"][0]["deposit_id"]
    assert deposit_id

    got = client.post(f"{BASE}/mining/get-deposit", json={"deposit_id": deposit_id})
    assert got.status_code == 200, got.text
    assert got.json()["status"] == "ok"
    assert got.json()["deposit"]["deposit_id"] == deposit_id

    extracted = client.post(
        f"{BASE}/mining/extract",
        json={"deposit_id": deposit_id, "tool_tier": 3, "roll": 0.9, "tick": 5.0},
    )
    assert extracted.status_code == 200, extracted.text
    ebody = extracted.json()
    assert ebody["status"] == "ok"
    assert ebody["packet"]["packet_id"]


def test_cosmos_generate_tick_surface_atmosphere_continuity(client):
    # Stateful segment: the system registered in one POST resolves in
    # later POSTs (tick / surface / atmosphere) on the one instance.
    generated = client.post(
        f"{BASE}/cosmos/generate-star-system",
        json={"seed": 42, "params": {"planet_count": 2}},
    )
    assert generated.status_code == 200, generated.text
    gbody = generated.json()
    assert gbody["status"] == "ok"
    assert gbody["planet_count"] == 2
    system_id = gbody["system_id"]
    assert system_id

    ticked = client.post(
        f"{BASE}/cosmos/get-system-at-tick",
        json={"system_id": system_id, "tick_years": 0.25},
    )
    assert ticked.status_code == 200, ticked.text
    tbody = ticked.json()
    assert tbody["status"] == "ok"
    assert len(tbody["positions"]) == 2

    surfaced = client.post(
        f"{BASE}/cosmos/generate-planet-surface",
        json={"system_id": system_id, "planet_id": "planet_1", "resolution": 4},
    )
    assert surfaced.status_code == 200, surfaced.text
    sbody = surfaced.json()
    assert sbody["status"] == "ok"
    assert sbody["vertex_count"] == 6 * 16 + 2

    # Route-local model: planet addressed as the id string the method
    # accepts (no planet_id field on this route — see router docstring).
    atm = client.post(
        f"{BASE}/cosmos/atmosphere-query",
        json={"planet": "planet_1", "system_id": system_id, "altitude_m": 1000.0},
    )
    assert atm.status_code == 200, atm.text
    abody = atm.json()
    assert abody["status"] == "ok"
    assert abody["planet_id"] == "planet_1"
    assert abody["altitude_m"] == pytest.approx(1000.0)


def test_mining_flag_off_503_typed(client, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/mining/generate-deposits",
        json={
            "seed": 7,
            "cells": [{"cell_id": "r2-flag-off", "x": 0.0, "y": 0.0}],
        },
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


def test_cosmos_flag_off_names_subflag(client, monkeypatch):
    # cosmos gates on TERRAFORGE_COSMOS_ENABLED (parent-chained to the
    # disabled master) inside the service — the vehicles-combat pattern.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/cosmos/generate-star-system",
        json={"seed": 42, "params": {"planet_count": 1}},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "TERRAFORGE_COSMOS_ENABLED" in detail["error"]
    assert detail["details"] == {"flag": "TERRAFORGE_COSMOS_ENABLED"}


# ----------------------------------------------------------------------
# WAVE5C-ROUTES: space registration (8 rows, 359 -> 367). The facade
# is stateful (ship + salvage registries) and gates on
# GAME_ENGINE_ENABLED directly inside the service (no sub-flag);
# plan-burn binds the route-local model (to_orbit_or_delta_v, not the
# service model's to_orbit — see router docstring).
# ----------------------------------------------------------------------

SPACE_SEGMENT_COUNTS = {
    "space": 8,
}


def test_space_registered_counts_and_stateful(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    for segment, expected in SPACE_SEGMENT_COUNTS.items():
        actual = {p for p in paths if p.startswith(f"/{segment}/")}
        assert len(actual) == expected, segment
    # Singleton decision: the facade owns the ship + salvage registries
    # its register -> burn/propagate -> scan/claim flow depends on.
    assert "space" in _STATEFUL_SEGMENTS
    # Exclusions: the propagate brief-alias and the clear_registry
    # test-isolation helper get no route (ephemeris / reset_state
    # precedents); the canonical propagate-ship does.
    assert "/space/propagate" not in paths
    assert "/space/clear-registry" not in paths
    assert "/space/propagate-ship" in paths


def test_space_register_plan_propagate_continuity(client):
    # Stateful segment: the ship registered in one POST resolves in
    # later POSTs (plan-burn / propagate / get) on the one shared
    # instance. Unique ship_id: the router singleton outlives the test.
    ship_id = "wave5c-space-1"
    registered = client.post(
        f"{BASE}/space/register-ship",
        json={
            "ship": {
                "ship_id": ship_id,
                "dry_mass_kg": 10000.0,
                "propellant_kg": 200000.0,
                "propellant_capacity_kg": 200000.0,
                "orbit": {"semi_major_axis_au": 1.0},
            }
        },
    )
    assert registered.status_code == 200, registered.text
    rbody = registered.json()
    assert rbody["status"] == "ok"
    assert rbody["ship"]["ship_id"] == ship_id
    assert rbody["ship"]["delta_v_budget_m_s"] > 0

    # Route-local model: the target rides to_orbit_or_delta_v (the
    # service model's to_orbit field is not accepted by the method).
    planned = client.post(
        f"{BASE}/space/plan-burn",
        json={"ship_id": ship_id, "to_orbit_or_delta_v": {"semi_major_axis_au": 1.5}},
    )
    assert planned.status_code == 200, planned.text
    pbody = planned.json()
    assert pbody["status"] == "ok"
    assert pbody["feasible"] is True
    assert pbody["dv1_m_s"] > 0 and pbody["dv2_m_s"] > 0
    assert pbody["fuel_required_kg"] > 0

    propagated = client.post(
        f"{BASE}/space/propagate-ship",
        json={"ship_id": ship_id, "dt_years": 0.1},
    )
    assert propagated.status_code == 200, propagated.text
    prbody = propagated.json()
    assert prbody["status"] == "ok"
    assert prbody["ship"]["ship_id"] == ship_id
    assert len(prbody["position"]["position_au"]) == 3

    fetched = client.post(f"{BASE}/space/get-ship", json={"ship_id": ship_id})
    assert fetched.status_code == 200, fetched.text
    fbody = fetched.json()
    assert fbody["status"] == "ok"
    assert fbody["ship"]["ship_id"] == ship_id
    # Propagation persisted on the registry entry (epoch advanced).
    assert fbody["ship"]["orbit"]["epoch_tick_years"] == pytest.approx(0.1)


def test_space_flag_off_503_typed(client, monkeypatch):
    # space gates on GAME_ENGINE_ENABLED directly inside the service
    # (no sub-flag, unlike cosmos/vehicles-combat).
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/space/register-ship",
        json={
            "ship": {
                "ship_id": "wave5c-flag-off",
                "dry_mass_kg": 10000.0,
                "propellant_kg": 200000.0,
                "propellant_capacity_kg": 200000.0,
                "orbit": {"semi_major_axis_au": 1.0},
            }
        },
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


# ----------------------------------------------------------------------
# MECHANICS-R4-ROUTES: medical / missions / detective-evidence
# registrations (27 rows, 367 -> 394). medical is stateless (patient
# dict threaded by the caller); missions (graph + fact store +
# profile states) and detective-evidence (custody/feed/hypothesis
# registries) are stateful router singletons. missions load-state
# binds the route-local model (snapshot, not the service model's
# state); every detective-evidence method binds a route-local model
# (the service_api layer defines none).
# ----------------------------------------------------------------------

MECHANICS_R4_SEGMENT_COUNTS = {
    "medical": 3,
    "missions": 8,
    "detective-evidence": 16,
}


def test_mechanics_r4_registered_counts_and_stateful(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    for segment, expected in MECHANICS_R4_SEGMENT_COUNTS.items():
        actual = {p for p in paths if p.startswith(f"/{segment}/")}
        assert len(actual) == expected, segment
    # Singleton decisions: missions + detective-evidence own registries
    # their op sequences depend on between POSTs; medical is stateless
    # (no __init__, patient dict threaded by the caller).
    assert {"missions", "detective-evidence"} <= set(_STATEFUL_SEGMENTS)
    assert "medical" not in _STATEFUL_SEGMENTS
    # Exclusions: the set_fact alias and the evidence reset helper get
    # no route (ephemeris / reset_state precedents).
    assert "/missions/set-fact" not in paths
    assert "/detective-evidence/reset-default-detective-evidence-service" not in paths
    assert "/missions/record-fact" in paths
    assert "/detective-evidence/custody-collect" in paths


def test_medical_triage_tick_happy(client):
    # Stateless segment: the patient dict travels in/out per request;
    # triage is a pure read, tick-patient returns the updated patient.
    triaged = client.post(
        f"{BASE}/medical/triage",
        json={"patient": {"patient_id": "r4-patient-1"}},
    )
    assert triaged.status_code == 200, triaged.text
    tbody = triaged.json()
    assert tbody["status"] == "ok"
    assert tbody["patient_id"] == "r4-patient-1"
    assert "consciousness" in tbody
    assert "priority" in tbody

    ticked = client.post(
        f"{BASE}/medical/tick-patient",
        json={"patient": {"patient_id": "r4-patient-1"}, "dt_ticks": 1.0},
    )
    assert ticked.status_code == 200, ticked.text
    kbody = ticked.json()
    assert kbody["status"] == "ok"
    assert kbody["patient"]["patient_id"] == "r4-patient-1"
    assert "assessment" in kbody


def test_missions_register_available_state_continuity(client):
    # Stateful segment: the graph registered in one POST is visible to
    # available-missions / get-mission-state in later POSTs on the one
    # shared MissionGraphService instance.
    registered = client.post(
        f"{BASE}/missions/register-graph",
        json={
            "graph": {
                "graph_id": "r4-graph",
                "version": "1",
                "nodes": [{"id": "r4-m1", "objectives": [{"id": "r4-obj-1"}]}],
            }
        },
    )
    assert registered.status_code == 200, registered.text
    rbody = registered.json()
    assert rbody["status"] == "ok"
    assert rbody["graph_id"] == "r4-graph"
    assert rbody["mission_count"] == 1

    available = client.post(
        f"{BASE}/missions/available-missions",
        json={"profile_id": "r4-profile-1"},
    )
    assert available.status_code == 200, available.text
    abody = available.json()
    assert abody["status"] == "ok"
    assert "r4-m1" in abody["available_ids"]

    state = client.post(
        f"{BASE}/missions/get-mission-state",
        json={"profile_id": "r4-profile-1"},
    )
    assert state.status_code == 200, state.text
    sbody = state.json()
    assert sbody["status"] == "ok"
    assert sbody["graph_registered"] is True
    assert sbody["graph_id"] == "r4-graph"
    assert "r4-m1" in sbody["available_ids"]


def test_detective_evidence_custody_collect_verify_continuity(client):
    # Stateful segment: the chain seeded by custody-collect in one POST
    # verifies intact in a later POST on the one shared
    # DetectiveEvidenceService instance. Unique evidence_id: the
    # router singleton outlives the test.
    import uuid

    evidence_id = f"r4-evidence-{uuid.uuid4().hex[:8]}"
    collected = client.post(
        f"{BASE}/detective-evidence/custody-collect",
        json={
            "evidence_id": evidence_id,
            "holder": "r4-officer",
            "tick": 1.0,
            "note": "seeded by route test",
        },
    )
    assert collected.status_code == 200, collected.text
    cbody = collected.json()
    assert cbody["status"] == "ok"
    assert cbody["evidence_id"] == evidence_id
    assert cbody["chain_length"] == 1
    assert cbody["current_holder"] == "r4-officer"

    verified = client.post(
        f"{BASE}/detective-evidence/custody-verify",
        json={"evidence_id": evidence_id},
    )
    assert verified.status_code == 200, verified.text
    vbody = verified.json()
    assert vbody["status"] == "ok"
    assert vbody["intact"] is True


def test_mechanics_r4_flag_off_503_typed(client, monkeypatch):
    # medical gates on GAME_ENGINE_ENABLED directly inside the service
    # (no sub-flag, like space) — the wave0/space 503 pattern.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/medical/triage",
        json={"patient": {"patient_id": "r4-flag-off"}},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


# ----------------------------------------------------------------------
# MECHANICS-R5-ROUTES: table-games / mobility / training /
# rpg-condition / combat-flanking / stealth-sensors /
# factions-logistics / infection-mutations / destruction-nav /
# law-evidence / builds registrations (87 rows, 394 -> 481). Every
# segment is stateful (router-local singleton per service class).
# Route-local models bind where a service_api layer defines none
# (table-games / training / combat-flanking / stealth-sensors) or a
# service model's field names mismatch the method signature
# (factions-logistics get/load-state, builds create/derive/load,
# 8 law-evidence ops) — see mechanics_router.py Signature deviations.
# ----------------------------------------------------------------------

MECHANICS_R5_SEGMENT_COUNTS = {
    "table-games": 8,
    "mobility": 4,
    "training": 6,
    "rpg-condition": 3,
    "combat-flanking": 15,
    "stealth-sensors": 5,
    "factions-logistics": 10,
    "infection-mutations": 4,
    "destruction-nav": 11,
    "law-evidence": 14,
    "builds": 7,
}


def test_mechanics_r5_registered_counts_and_stateful(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    for segment, expected in MECHANICS_R5_SEGMENT_COUNTS.items():
        actual = {p for p in paths if p.startswith(f"/{segment}/")}
        assert len(actual) == expected, segment
    # Singleton decisions: every round-5 facade owns instance state
    # its op sequences depend on between POSTs.
    assert set(MECHANICS_R5_SEGMENT_COUNTS) <= set(_STATEFUL_SEGMENTS)
    # Exclusions: the flanking reset test helper, the law-evidence
    # record_crime_heat alias and the host export/restore-state ops
    # get no route (reset_state / ephemeris precedents); the
    # canonical names do.
    assert "/combat-flanking/reset" not in paths
    assert "/law-evidence/record-crime-heat" not in paths
    assert "/law-evidence/export-state" not in paths
    assert "/combat-flanking/flank-angle" in paths
    assert "/law-evidence/record-jurisdiction-crime" in paths
    # destruction-nav is a NEW segment in this slice (the pre-existing
    # stateless destruction segment is untouched).
    assert "/destruction-nav/repair-cells" in paths
    assert "/destruction-nav/persist-snapshot" in paths
    assert "/destruction/apply-delta" in paths


def test_table_games_create_session_happy(client):
    # Stateful segment: the session created via the route-local model
    # is owned by the one shared TableGamesService instance.
    resp = client.post(
        f"{BASE}/table-games/create-session",
        json={
            "game": "token_race.classic",
            "players": ["r5-tg-p1", "r5-tg-p2"],
            "seed": "r5-seed",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["session"]["id"]


def test_mobility_profile_happy(client):
    resp = client.post(
        f"{BASE}/mobility/mobility-profile",
        json={"profile_id": "r5-mob-1"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["profile_id"] == "r5-mob-1"
    assert "mobility" in body


def test_training_get_skills_happy(client):
    resp = client.post(
        f"{BASE}/training/get-skills",
        json={"profile_id": "r5-train-1"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["profile_id"] == "r5-train-1"
    assert "catalogue" in body


def test_rpg_condition_score_happy(client):
    resp = client.post(
        f"{BASE}/rpg-condition/condition-score",
        json={"profile_id": "r5-cond-1"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["profile_id"] == "r5-cond-1"
    assert "score" in body


def test_combat_flanking_register_unit_happy(client):
    # Unique unit id: the router singleton outlives the test.
    resp = client.post(
        f"{BASE}/combat-flanking/register-unit",
        json={"unit_id": "r5-flank-unit-1", "pos": [0.0, 0.0], "facing_deg": 0.0},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["unit_id"] == "r5-flank-unit-1"


def test_stealth_sensors_occlusion_query_happy(client):
    resp = client.post(
        f"{BASE}/stealth-sensors/occlusion-query",
        json={"from_pos": [0.0, 0.0], "to_pos": [1.0, 0.0], "obstacles": []},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["blocked"] is False


def test_factions_logistics_get_state_happy(client):
    # Route-local model: state/faction_state only (no faction field).
    resp = client.post(f"{BASE}/factions-logistics/get-state", json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert "state" in body


def test_infection_mutations_tick_happy(client):
    resp = client.post(
        f"{BASE}/infection-mutations/tick-mutations",
        json={"dt": 1},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"


def test_destruction_nav_grid_info_happy(client):
    resp = client.post(f"{BASE}/destruction-nav/grid-info", json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert "grid" in body


def test_law_evidence_register_happy(client):
    # Unique evidence id: the router singleton outlives the test.
    resp = client.post(
        f"{BASE}/law-evidence/register-evidence",
        json={"evidence_id": "r5-evidence-1", "kind": "physical", "reliability": 0.9},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["evidence"]["evidence_id"] == "r5-evidence-1"


def test_builds_create_profile_happy(client):
    # Route-local model: profile defaults to None, so the explicit
    # build_id/name fields drive the create (see router docstring).
    resp = client.post(
        f"{BASE}/builds/create-build-profile",
        json={"build_id": "r5-build-1", "name": "R5 Build"},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["build_id"] == "r5-build-1"


# --- settlement builder segment (SETTLEMENT-BUILDER-ROUTES) ---
# The segment is stateful (router singleton owns the persistence
# store), so place -> restore continuity holds across POSTs; unique
# profile ids keep these rows independent of the shared singleton.


def test_settlement_builder_catalogue_presets_200(client):
    resp = client.post(f"{BASE}/settlement/building-catalogue", json={})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["count"] == 12

    resp = client.post(f"{BASE}/settlement/settlement-presets", json={})
    assert resp.status_code == 200, resp.text
    assert resp.json()["count"] == 4


def test_settlement_place_restore_continuity(client):
    state = {
        "id": "routes-s1",
        "parcels": [
            {
                "parcel_id": 1,
                "zone": "residential",
                "bounds": {"x": 0, "y": 0, "w": 40, "d": 40},
            }
        ],
        "buildings": [],
        "stocks": {"wood": 10.0, "steel": 10.0, "components": 5.0},
        "population": 0,
        "preset": "survival",
        "build_budget": 1000.0,
    }
    resp = client.post(
        f"{BASE}/settlement/place-building",
        json={
            "state": state,
            "building_def_id": "bed",
            "footprint": {"x": 0, "y": 0, "w": 2, "d": 1},
            "parcel": state["parcels"][0],
            "bounds": {"x": 0, "y": 0, "w": 100, "d": 100},
            "actor": "player-1",
            "profile_id": "routes-profile-s1",
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["ok"] is True
    assert body["state"]["stocks"]["wood"] == 8.0

    # restore-on-start reads the state the place op persisted (the
    # settlement singleton's store outlives the single request).
    resp = client.post(
        f"{BASE}/settlement/restore-on-start",
        json={"profile_id": "routes-profile-s1"},
    )
    assert resp.status_code == 200, resp.text
    restored = resp.json()
    assert restored["found"] is True
    assert restored["state"] == body["state"]
    assert restored["resources"]["wood"] == 8.0


def test_settlement_builder_flag_off_503_typed(client, monkeypatch):
    # Builder ops gate on SETTLEMENT_BUILDER_ENABLED (parent-chained);
    # with the master flag off the typed 503 names the master flag.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}/settlement/building-catalogue", json={})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


def test_mechanics_r5_flag_off_503_typed(client, monkeypatch):
    # mobility gates on GAME_ENGINE_ENABLED directly inside the
    # service (no sub-flag) — the medical/space 503 pattern.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/mobility/mobility-profile",
        json={"profile_id": "r5-flag-off"},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


# ----------------------------------------------------------------------
# WORLD-HOST-ROUTES: world-host registration (2 rows, 498 -> 500).
# tick_world / get_world_state only — dump_state / load_state /
# register_adapter (+ unregister / restore) are host ops per the host
# service_api docstring (no @node; composition-time / persistence
# seam) and deliberately get no route. The segment is stateful: its
# router singleton is get_default_host() (see _service_for).
# WORLD-HOST-PERSISTENCE: survival / psych router singletons are
# constructed with snapshot_store=get_default_save_service() and
# restored once at creation (guarded) — pinned by the wiring test.
# ----------------------------------------------------------------------

WORLD_HOST_SEGMENT_COUNTS = {
    "world-host": 2,
}


def test_world_host_registered_counts_and_stateful(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    for segment, expected in WORLD_HOST_SEGMENT_COUNTS.items():
        actual = {p for p in paths if p.startswith(f"/{segment}/")}
        assert len(actual) == expected, segment
    # Singleton decision: the host owns the unified world state +
    # tick count + adapter registry between POSTs.
    assert "world-host" in _STATEFUL_SEGMENTS
    assert "/world-host/tick-world" in paths
    assert "/world-host/get-world-state" in paths
    # Exclusions: the host dump/load/register ops get no route.
    assert "/world-host/dump-state" not in paths
    assert "/world-host/load-state" not in paths
    assert "/world-host/register-adapter" not in paths
    assert "/world-host/unregister-adapter" not in paths
    assert "/world-host/restore-from-snapshots" not in paths


def test_world_host_get_state_and_tick_smoke(client):
    # Real default host (router singleton = get_default_host()): the
    # composition root wires every subsystem adapter, so a state read
    # lists them and a dt=0 tick succeeds (200 — status may be "ok"
    # or "partial" if a subsystem adapter reports an error on the
    # empty world; the tick itself must never 404/500).
    state = client.post(f"{BASE}/world-host/get-world-state", json={})
    assert state.status_code == 200, state.text
    sbody = state.json()
    assert sbody["status"] == "ok"
    assert set(sbody["adapters"]) >= {
        "survival",
        "psych",
        "crowd",
        "hunting",
        "infection",
        "factions",
        "law",
    }

    ticked = client.post(f"{BASE}/world-host/tick-world", json={"dt": 0.0})
    assert ticked.status_code == 200, ticked.text
    tbody = ticked.json()
    assert tbody["status"] in ("ok", "partial")
    assert tbody["tick_count"] >= 1
    assert tbody["dt"] == pytest.approx(0.0)
    assert "states" in tbody
    assert "events" in tbody


def test_world_host_flag_off_503_typed(client, monkeypatch):
    # Registered route (503, not 404) gated inside the service on
    # GAME_ENGINE_ENABLED directly (no sub-flag) — the wave0 pattern.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}/world-host/tick-world", json={"dt": 0.0})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


def test_survival_psych_router_singleton_persistence_wiring():
    # WORLD-HOST-PERSISTENCE: _service_for constructs the survival /
    # psych singletons with snapshot_store=get_default_save_service()
    # (lazy import inside the factory) and restores once at creation.
    # A mutating tick on the router singleton must therefore land a
    # snapshot in the shared save registry; created rows are deleted
    # afterwards so the durable store is left as found.
    from app.modules.game_engine.routes.mechanics_router import _service_for
    from common_lib.modules.game_engine.mechanics.psych.service_api import (
        PsychMechanicsService,
    )
    from common_lib.modules.game_engine.mechanics.save.service_api import (
        get_default_save_service,
    )
    from common_lib.modules.game_engine.mechanics.survival.service_api import (
        SurvivalMechanicsService,
    )

    save_service = get_default_save_service()
    before_ids = {
        row["snapshot_id"]
        for row in save_service.list_snapshots(service_name="survival")["snapshots"]
    }

    service = _service_for("survival", SurvivalMechanicsService)
    assert getattr(service, "_snapshot_store", None) is not None
    psych_service = _service_for("psych", PsychMechanicsService)
    assert getattr(psych_service, "_snapshot_store", None) is not None

    new_rows = []
    try:
        result = service.tick_physiology(
            profile_id="world-host-survival-wire-profile", dt_seconds=1.0
        )
        assert result["status"] == "ok"
        after = save_service.list_snapshots(service_name="survival")["snapshots"]
        new_rows = [row for row in after if row["snapshot_id"] not in before_ids]
        assert new_rows, (
            "survival tick did not persist a snapshot via the router singleton"
        )
    finally:
        for row in new_rows:
            save_service.delete_snapshot(row["snapshot_id"])


# ----------------------------------------------------------------------
# DETECTIVE-TICK-ROUTES: detective tick-case registration (1 row,
# 500 -> 501). tick_case over DetectiveTickService
# (mechanics/detective/service_api_tick.py; @node
# game_engine.detective_tick_case) on the existing detective segment.
# The service is stateless (no __init__ / no instance state — the
# case dict is threaded in/out and carries its current_tick stamp),
# so detective stays out of _STATEFUL_SEGMENTS; TickCaseRequest
# binds verbatim.
# ----------------------------------------------------------------------


def test_detective_tick_case_registered_stateless(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    assert "/detective/tick-case" in paths
    # Singleton decision: DetectiveTickService holds no registry —
    # the pre-existing detective stateless verdict is unchanged.
    assert "detective" not in _STATEFUL_SEGMENTS


def test_detective_tick_case_200_shape(client):
    # One clue expiring at tick 5, ticked to 10: the clue reports
    # newly expired and the returned case carries the stamp.
    resp = client.post(
        f"{BASE}/detective/tick-case",
        json={
            "case": {
                "case_id": "case-tick-1",
                "clues": [
                    {
                        "clue_id": "clue-1",
                        "kind": "forensic",
                        "reliability": 0.8,
                        "source_id": "lab",
                        "discovered_at_tick": 0.0,
                        "expires_tick": 5.0,
                    }
                ],
            },
            "tick": 10.0,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["case_id"] == "case-tick-1"
    assert body["tick"] == pytest.approx(10.0)
    assert body["newly_expired_clue_ids"] == ["clue-1"]
    assert body["newlyExpiredClueIds"] == ["clue-1"]
    assert body["case"]["case_id"] == "case-tick-1"
    assert body["case"]["current_tick"] == pytest.approx(10.0)


def test_detective_tick_case_flag_off_503_typed(client, monkeypatch):
    # Registered route (503, not 404) gated inside the service on
    # GAME_ENGINE_ENABLED (no sub-flag) — the wave0/space pattern.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(
        f"{BASE}/detective/tick-case",
        json={"case": {"case_id": "case-tick-off"}, "tick": 1.0},
    )
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


# ----------------------------------------------------------------------
# ACTIVITY-MINIGAME-ROUTES (T059 follow-up): ui activity registration
# (5 rows, 501 -> 506). fishing_session_run / qte_generate_sequence /
# qte_evaluate / rhythm_generate_grid / rhythm_score over
# UiMechanicsService (mechanics/ui/service_api.py, EXP-UI-07) on the
# existing ui segment. The service is stateless (no __init__ / no
# instance state — each activity method rebuilds its
# FishingSession / QteSequence / RhythmGrid per call from the
# caller's seed/params/script), so ui stays out of
# _STATEFUL_SEGMENTS; each row binds its service request model
# verbatim.
# ----------------------------------------------------------------------

_ACTIVITY_PATHS = {
    "/ui/fishing-session-run",
    "/ui/qte-generate-sequence",
    "/ui/qte-evaluate",
    "/ui/rhythm-generate-grid",
    "/ui/rhythm-score",
}


def test_ui_activity_minigames_registered_stateless(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import (
        _STATEFUL_SEGMENTS,
        router,
    )

    post_paths = [r.path for r in router.routes if "POST" in (r.methods or set())]
    paths = set(post_paths)
    assert len(post_paths) == 507 == len(router.routes)
    assert len(paths) == len(post_paths)  # no duplicate registrations
    assert _ACTIVITY_PATHS <= paths
    # Singleton decision: UiMechanicsService holds no registry —
    # the pre-existing ui stateless verdict is unchanged.
    assert "ui" not in _STATEFUL_SEGMENTS


def test_ui_fishing_session_run_200_shape(client):
    # Empty step script reads as the untouched idle snapshot.
    resp = client.post(f"{BASE}/ui/fishing-session-run", json={"seed": 7})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["steps_applied"] == 0
    assert isinstance(body["session"], dict)


def test_ui_qte_generate_sequence_200_shape(client):
    resp = client.post(
        f"{BASE}/ui/qte-generate-sequence", json={"seed": 7, "difficulty": "normal"}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert len(body["sequence"]["prompts"]) > 0


def test_ui_qte_evaluate_200_shape(client):
    # Thread a generated sequence into the evaluator (the FE flow).
    gen = client.post(
        f"{BASE}/ui/qte-generate-sequence", json={"seed": 7, "difficulty": "normal"}
    )
    assert gen.status_code == 200, gen.text
    resp = client.post(
        f"{BASE}/ui/qte-evaluate",
        json={"sequence": gen.json()["sequence"], "inputs": []},
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert "score" in body


def test_ui_rhythm_generate_grid_200_shape(client):
    resp = client.post(
        f"{BASE}/ui/rhythm-generate-grid", json={"seed": 7, "bpm": 120.0}
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["grid"]["bpm"] == pytest.approx(120.0)
    assert isinstance(body["grid"]["notes"], list)


def test_ui_rhythm_score_200_shape(client):
    resp = client.post(
        f"{BASE}/ui/rhythm-score",
        json={
            "grid": {
                "notes": [{"step_index": 0, "time_ms": 0.0, "key": "A"}],
                "bpm": 120.0,
                "steps": 16,
            },
            "inputs": [{"t_ms": 0.0, "key": "A"}],
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert "score" in body


def test_ui_activity_minigame_flag_off_503_typed(client, monkeypatch):
    # Registered route (503, not 404) gated inside the service on
    # GAME_ENGINE_ENABLED (no sub-flag) — the detective pattern.
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}/ui/fishing-session-run", json={"seed": 7})
    assert resp.status_code == 503
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}


# ----------------------------------------------------------------------
# RIG-INFO-ROUTES: animation/rig-info (1 row, 506 -> 507). Dedicated
# RigInfoService facade over the morph-library GLB probe; animation is
# NOT stateful. The facade lazily builds MorphLibraryService() per
# request, so the fixture patches the morph service class to a tmp-root
# instance (no real resources DB is touched).
# ----------------------------------------------------------------------


def _rig_glb_bytes(bone_names):
    import json as _json
    import struct as _struct

    nodes = [
        {"name": name, **({"children": [i + 1]} if i + 1 < len(bone_names) else {})}
        for i, name in enumerate(bone_names)
    ]
    js = {
        "asset": {"version": "2.0"},
        "meshes": [{"primitives": [{"attributes": {"POSITION": 0}, "indices": 1}]}],
        "accessors": [{"count": 3, "type": "VEC3"}, {"count": 3}],
        "nodes": nodes,
        "skins": [{"joints": list(range(len(bone_names))), "inverseBindMatrices": 1}],
        "animations": [{"name": "Walk", "channels": [], "samplers": []}],
    }
    raw = _json.dumps(js).encode()
    raw += b" " * ((4 - len(raw) % 4) % 4)
    return (
        _struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(raw))
        + _struct.pack("<I4s", len(raw), b"JSON")
        + raw
    )


@pytest.fixture()
def rig_morph_service(tmp_path, monkeypatch):
    from common_lib.modules.game_engine.mechanics.character.morph_library import (
        service as morph_service_module,
    )
    from common_lib.modules.game_engine.mechanics.character.morph_library.service import (
        MorphLibraryService,
    )

    svc = MorphLibraryService(
        db_url=f"sqlite:///{tmp_path / 'rig.db'}", root=tmp_path / "bodies"
    )
    monkeypatch.setattr(
        morph_service_module, "MorphLibraryService", lambda *a, **k: svc
    )
    return svc


def test_animation_rig_info_registered(app: FastAPI):
    from app.modules.game_engine.routes.mechanics_router import router

    post_paths = {r.path for r in router.routes if "POST" in (r.methods or set())}
    assert "/animation/rig-info" in post_paths
    assert len(post_paths) == 507


def test_animation_rig_info_by_asset_and_rel_path(client, rig_morph_service, tmp_path):
    bones = ["pelvis", "spine", "head"]
    up = rig_morph_service.upload_character_asset(
        data=_rig_glb_bytes(bones),
        filename="hero.glb",
        kind="rigged_mesh",
        display_name="Rig Route Hero",
    )
    asset_id = up["asset"]["id"]
    resp = client.post(f"{BASE}/animation/rig-info", json={"asset_id": asset_id})
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ok"
    assert body["bone_names"] == bones
    assert body["parent_by_bone"] == {
        "pelvis": None,
        "spine": "pelvis",
        "head": "spine",
    }
    assert body["bone_count"] == 3 and body["skin_count"] == 1
    assert body["has_skin"] is True
    assert body["embedded_animations"] == ["Walk"]
    assert body["canonical_coverage"]["total"] == 54

    rel_file = rig_morph_service._root / "rigs" / "hero2.glb"  # noqa: SLF001
    rel_file.parent.mkdir(parents=True, exist_ok=True)
    rel_file.write_bytes(_rig_glb_bytes(bones))
    resp = client.post(
        f"{BASE}/animation/rig-info", json={"rel_path": "rigs/hero2.glb"}
    )
    assert resp.status_code == 200, resp.text
    assert resp.json()["bone_names"] == bones


def test_animation_rig_info_selector_errors_and_unknown_404(client, rig_morph_service):
    neither = client.post(f"{BASE}/animation/rig-info", json={})
    assert neither.status_code == 400, neither.text
    assert "asset_id" in neither.json()["detail"]["details"]["field"]

    both = client.post(
        f"{BASE}/animation/rig-info",
        json={"asset_id": "some_asset", "rel_path": "rigs/hero.glb"},
    )
    assert both.status_code == 400, both.text

    unknown = client.post(f"{BASE}/animation/rig-info", json={"asset_id": "nope_asset"})
    assert unknown.status_code == 404, unknown.text


def test_animation_rig_info_flag_off_503(client, rig_morph_service, monkeypatch):
    monkeypatch.setenv("GAME_ENGINE_ENABLED", "0")
    resp = client.post(f"{BASE}/animation/rig-info", json={"asset_id": "some_asset"})
    assert resp.status_code == 503, resp.text
    detail = resp.json()["detail"]
    assert "disabled" in detail["error"].lower()
    assert detail["details"] == {"flag": "GAME_ENGINE_ENABLED"}
