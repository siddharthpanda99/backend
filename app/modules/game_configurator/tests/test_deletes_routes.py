"""Wave-10 B3 missing-delete routes: create -> delete -> 404 on get and
on a second delete, for all 8 newly-deletable resources."""

BASE = "/api/v1/game-configurator"


def _assert_404(resp):
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert "not found" in detail["message"]
    assert detail["details"]["resource"]


def test_delete_profile_route(client):
    assert (
        client.post(
            f"{BASE}/profiles",
            json={"entity_key": "npc_mira", "profile": {"mood": "calm"}},
        ).status_code
        == 200
    )
    resp = client.delete(f"{BASE}/profiles/npc_mira")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "npc_mira"}
    _assert_404(client.get(f"{BASE}/profiles/npc_mira"))
    _assert_404(client.delete(f"{BASE}/profiles/npc_mira"))


def test_delete_skill_tree_route(client):
    assert (
        client.post(
            f"{BASE}/skills",
            json={
                "owner_key": "npc_mira",
                "skill_id": "stealth",
                "tree": {"nodes": []},
            },
        ).status_code
        == 200
    )
    resp = client.delete(f"{BASE}/skills/npc_mira/stealth")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "npc_mira:stealth"}
    _assert_404(client.get(f"{BASE}/skills/npc_mira/stealth"))
    _assert_404(client.delete(f"{BASE}/skills/npc_mira/stealth"))


def test_delete_dialogue_tree_route(client):
    assert (
        client.post(
            f"{BASE}/dialogues",
            json={"id": "dlg_1", "npc_role": "innkeeper", "tree": {"root": "hi"}},
        ).status_code
        == 200
    )
    resp = client.delete(f"{BASE}/dialogues/dlg_1")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "dlg_1"}
    _assert_404(client.get(f"{BASE}/dialogues/dlg_1"))
    _assert_404(client.delete(f"{BASE}/dialogues/dlg_1"))


def test_delete_quest_route(client):
    assert (
        client.post(
            f"{BASE}/quests",
            json={"id": "q_intro", "title": "Intro", "stages": [], "rewards": {}},
        ).status_code
        == 200
    )
    resp = client.delete(f"{BASE}/quests/q_intro")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "q_intro"}
    _assert_404(client.get(f"{BASE}/quests/q_intro"))
    _assert_404(client.delete(f"{BASE}/quests/q_intro"))


def test_delete_trigger_route(client):
    assert (
        client.post(
            f"{BASE}/triggers", json={"id": "t_1", "rule": {"on": "enter"}}
        ).status_code
        == 200
    )
    resp = client.delete(f"{BASE}/triggers/t_1")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "t_1"}
    _assert_404(client.get(f"{BASE}/triggers/t_1"))
    _assert_404(client.delete(f"{BASE}/triggers/t_1"))


def test_delete_relationship_route(client):
    assert (
        client.post(
            f"{BASE}/relationships",
            json={
                "from_key": "npc_mira",
                "to_key": "npc_bo",
                "kind": "rival",
                "weight": 0.5,
            },
        ).status_code
        == 200
    )
    params = {"from_key": "npc_mira", "to_key": "npc_bo", "kind": "rival"}
    resp = client.delete(f"{BASE}/relationships", params=params)
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "npc_mira:npc_bo:rival"}
    assert (
        client.get(f"{BASE}/relationships", params={"entity_key": "npc_mira"}).json()
        == []
    )
    _assert_404(client.delete(f"{BASE}/relationships", params=params))


def test_delete_save_envelope_route(client):
    assert (
        client.post(
            f"{BASE}/saves", json={"slot_id": "slot_1", "envelope": {"scene": "town"}}
        ).status_code
        == 200
    )
    resp = client.delete(f"{BASE}/saves/slot_1")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "slot_1"}
    _assert_404(client.get(f"{BASE}/saves/slot_1"))
    _assert_404(client.delete(f"{BASE}/saves/slot_1"))


def test_delete_agent_def_route(client):
    assert (
        client.post(
            f"{BASE}/agents/defs",
            json={"entity_key": "npc_mira", "bounds": {"x": [0, 10]}},
        ).status_code
        == 200
    )
    resp = client.delete(f"{BASE}/agents/defs/npc_mira")
    assert resp.status_code == 200
    assert resp.json() == {"deleted": True, "id": "npc_mira"}
    _assert_404(client.get(f"{BASE}/agents/defs/npc_mira"))
    _assert_404(client.delete(f"{BASE}/agents/defs/npc_mira"))
