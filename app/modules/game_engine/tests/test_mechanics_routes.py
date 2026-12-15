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
    # Count measured live from the imported router 2026-12-15.
    assert len(post_routes) == 255
    assert len(router.routes) == 255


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
