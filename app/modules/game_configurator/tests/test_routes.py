"""Game Configurator thin-route tests: minimal app, real service paths."""

BASE = "/api/v1/game-configurator"


def test_health_200(client):
    resp = client.get(f"{BASE}/health")
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "ok"
    assert body["module"] == "game_configurator"
    assert body["flags"]["GAME_CONFIGURATOR_ENABLED"] is True


def test_entity_crud_roundtrip(client):
    created = client.post(
        f"{BASE}/entities",
        json={
            "id": "npc_mira",
            "kind": "npc",
            "label": "Mira",
            "tags": ["quest"],
            "region_id": "town",
            "x": 1.5,
        },
    )
    assert created.status_code == 200
    assert created.json()["label"] == "Mira"

    fetched = client.get(f"{BASE}/entities/npc_mira")
    assert fetched.status_code == 200
    assert fetched.json()["tags"] == ["quest"]

    listed = client.get(f"{BASE}/entities", params={"kind": "npc"})
    assert listed.status_code == 200
    assert [e["id"] for e in listed.json()] == ["npc_mira"]

    deleted = client.delete(f"{BASE}/entities/npc_mira")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": "npc_mira"}


def test_entity_404_typed_body(client):
    resp = client.get(f"{BASE}/entities/nope")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["message"] == "entity 'nope' not found"
    assert detail["details"] == {"resource": "entity", "resource_id": "nope"}


def test_profile_save_and_get(client):
    saved = client.post(
        f"{BASE}/profiles",
        json={"entity_key": "npc_mira", "profile": {"mood": "curious"}},
    )
    assert saved.status_code == 200
    assert saved.json()["version"] == 1

    again = client.post(
        f"{BASE}/profiles",
        json={"entity_key": "npc_mira", "profile": {"mood": "calm"}},
    )
    assert again.json()["version"] == 2

    fetched = client.get(f"{BASE}/profiles/npc_mira")
    assert fetched.status_code == 200
    assert fetched.json()["profile"] == {"mood": "calm"}


def test_profile_validation_400_typed(client):
    resp = client.post(
        f"{BASE}/profiles",
        json={"entity_key": "npc_mira", "profile": {}, "version": 0},
    )
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "version"


def test_profile_404_typed(client):
    resp = client.get(f"{BASE}/profiles/nope")
    assert resp.status_code == 404
    assert resp.json()["detail"]["details"]["resource"] == "profile"


def test_attachment_save_and_list(client):
    resp = client.post(
        f"{BASE}/attachments",
        json={
            "entity_key": "npc_mira",
            "attach_kind": "appearance",
            "payload": {"hair": "red"},
        },
    )
    assert resp.status_code == 200
    listed = client.get(f"{BASE}/attachments", params={"entity_key": "npc_mira"})
    assert listed.status_code == 200
    assert listed.json()[0]["payload"] == {"hair": "red"}


def test_save_envelope_roundtrip(client):
    saved = client.post(
        f"{BASE}/saves",
        json={"slot_id": "slot_1", "envelope": {"scene": "town"}, "playtime_sec": 42},
    )
    assert saved.status_code == 200
    loaded = client.get(f"{BASE}/saves/slot_1")
    assert loaded.status_code == 200
    assert loaded.json()["envelope"] == {"scene": "town"}
    slots = client.get(f"{BASE}/saves")
    assert slots.status_code == 200
    assert [s["slot_id"] for s in slots.json()] == ["slot_1"]


def test_history_record_and_list(client):
    recorded = client.post(
        f"{BASE}/history",
        json={"sec": 3.5, "kind": "talk", "entity_key": "npc_mira", "label": "hi"},
    )
    assert recorded.status_code == 200
    listed = client.get(f"{BASE}/history", params={"kind": "talk"})
    assert listed.status_code == 200
    assert [r["label"] for r in listed.json()] == ["hi"]


def _seed_mechanic_defs():
    """Sync real scoped discovery into the test service (no global scan)."""
    import importlib

    # importlib, not `import ... as`: the routes package re-exports the
    # APIRouter as `router`, shadowing the submodule attribute.
    gc_router_module = importlib.import_module(
        "app.modules.game_configurator.routes.router"
    )
    from common_lib.modules.nodes_registry import discover_nodes_in_package

    result = gc_router_module._service().sync_mechanic_defs(
        discover_nodes_in_package("game_configurator", force=True), source="scoped"
    )
    assert result["synced"] == 5
    return result


def test_mechanic_defs_empty_before_sync(client):
    resp = client.get(f"{BASE}/mechanics")
    assert resp.status_code == 200
    assert resp.json()["total"] == 0
    assert resp.json()["items"] == []


def test_mechanic_def_404_typed(client):
    resp = client.get(f"{BASE}/mechanics/game.nope")
    assert resp.status_code == 404
    assert resp.json()["detail"]["details"]["resource"] == "mechanic_def"


def test_mechanics_list_docs_shape(client):
    _seed_mechanic_defs()
    resp = client.get(f"{BASE}/mechanics", params={"q": "loot"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] == 1
    item = body["items"][0]
    assert item["mechanic_id"] == "game.roll_loot"
    rarity = item["input_schema"]["properties"]["rarity"]
    assert rarity["enum_values"] == ["common", "uncommon", "rare", "epic", "legendary"]
    assert item["description"]
    assert item["examples"]

    single = client.get(f"{BASE}/mechanics/game.set_time_of_day")
    assert single.status_code == 200
    hour = single.json()["input_schema"]["properties"]["hour"]
    assert hour["minimum"] == 0 and hour["maximum"] == 23 and hour["default"] == 12


def test_mechanic_attachments_list_path(client):
    attached = client.post(
        f"{BASE}/mechanics",
        json={
            "entity_key": "npc_mira",
            "mechanic_id": "combat",
            "params": {"dmg": 3},
            "enabled": True,
        },
    )
    assert attached.status_code == 200
    listed = client.get(
        f"{BASE}/mechanic-attachments", params={"entity_key": "npc_mira"}
    )
    assert listed.status_code == 200
    assert listed.json()[0]["mechanic_id"] == "combat"


def test_mechanic_config_put_merge_delete_and_422(client):
    _seed_mechanic_defs()
    saved = client.put(
        f"{BASE}/configs/npc_mira/game.set_time_of_day", json={"params": {"hour": 19}}
    )
    assert saved.status_code == 200
    assert saved.json()["params"] == {"hour": 19}

    fetched = client.get(f"{BASE}/configs/npc_mira")
    assert fetched.status_code == 200
    configs = fetched.json()["configs"]
    assert configs[0]["mechanic_id"] == "game.set_time_of_day"
    assert configs[0]["defaults"] == {"hour": 12}
    assert configs[0]["merged"] == {"hour": 19}

    out_of_range = client.put(
        f"{BASE}/configs/npc_mira/game.set_time_of_day", json={"params": {"hour": 99}}
    )
    assert out_of_range.status_code == 422
    errors = out_of_range.json()["detail"]["details"]["errors"]
    assert errors[0]["field"] == "hour"

    unknown = client.put(
        f"{BASE}/configs/npc_mira/game.set_time_of_day", json={"params": {"bogus": 1}}
    )
    assert unknown.status_code == 422
    assert unknown.json()["detail"]["details"]["errors"][0]["field"] == "bogus"

    deleted = client.delete(f"{BASE}/configs/npc_mira/game.set_time_of_day")
    assert deleted.status_code == 200
    assert deleted.json()["deleted"] is True
    assert client.get(f"{BASE}/configs/npc_mira").json()["configs"] == []


def test_mechanic_config_list_detail_preview_and_assist(client, monkeypatch):
    _seed_mechanic_defs()
    saved = client.put(
        f"{BASE}/configs/npc_mira/game.set_time_of_day",
        json={
            "params": {"hour": 10},
            "variables": [
                {"name": "offset", "type": "number", "default": 2, "description": ""}
            ],
            "logic": [
                {
                    "id": "evening",
                    "name": "Evening shift",
                    "when": "hour >= 10",
                    "set": {"hour": "=hour + offset"},
                    "enabled": True,
                }
            ],
        },
    )
    assert saved.status_code == 200
    assert saved.json()["variables"][0]["name"] == "offset"
    assert saved.json()["logic"][0]["id"] == "evening"

    listed = client.get(
        f"{BASE}/configs", params={"entity_key": "npc_mira", "mechanic_id": "game.set_time_of_day"}
    )
    assert listed.status_code == 200
    body = listed.json()
    assert body["total"] == 1
    assert body["items"][0]["merged"] == {"hour": 10}
    assert body["items"][0]["logic"][0]["when"] == "hour >= 10"

    detail = client.get(f"{BASE}/configs/npc_mira/game.set_time_of_day")
    assert detail.status_code == 200
    assert detail.json()["variables"][0]["default"] == 2

    preview = client.post(
        f"{BASE}/mechanics/game.set_time_of_day/preview",
        json={
            "params": {"hour": 10},
            "variables": [{"name": "offset", "type": "number", "default": 2}],
            "logic": [
                {
                    "id": "evening",
                    "when": "hour >= 10",
                    "set": {"hour": "=hour + offset"},
                    "enabled": True,
                }
            ],
        },
    )
    assert preview.status_code == 200
    preview_body = preview.json()
    assert preview_body["status"] == "ok"
    assert preview_body["applied_params"]["hour"] == 12
    assert preview_body["result"]["phase"] == "midday"

    import importlib

    from common_lib.modules.gpt_builder import llm as llm_mod

    class FakeLLM:
        async def generate(self, **kwargs):
            class R:
                success = True
                error = ""
                text = '{"reply": "try midnight", "params": {"hour": 0}}'

            return R()

    monkeypatch.setattr(llm_mod, "get_gpt_builder_llm", lambda: FakeLLM())
    assisted = client.post(
        f"{BASE}/mechanics/game.set_time_of_day/assist",
        json={"message": "make it night", "entity_key": "npc_mira", "params": {"hour": 19}},
    )
    assert assisted.status_code == 200
    assist_body = assisted.json()
    assert assist_body["source"] == "llm"
    assert assist_body["proposal"]["params"] == {"hour": 0}

    deleted = client.delete(f"{BASE}/configs/npc_mira/game.set_time_of_day")
    assert deleted.status_code == 200
    assert client.get(f"{BASE}/configs", params={"entity_key": "npc_mira"}).json()["total"] == 0


def test_agent_memory_roundtrip(client):
    recorded = client.post(
        f"{BASE}/agents/memories",
        json={"entity_key": "guard_1", "memory": {"kindness": 2, "secrets": ["gate"]}},
    )
    assert recorded.status_code == 200
    fetched = client.get(f"{BASE}/agents/memories/guard_1")
    assert fetched.status_code == 200
    assert fetched.json()["memory"]["kindness"] == 2.0
    assert fetched.json()["memory"]["secrets"] == ["gate"]
