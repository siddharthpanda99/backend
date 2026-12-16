"""Game Configurator prompt-library route tests (wave 10): CRUD + master + render."""

BASE = "/api/v1/game-configurator"


def _prompt(pid="p-1", **over):
    body = {
        "id": pid,
        "system_key": "characters",
        "tool_key": "character_builder",
        "category": "characters",
        "title": "Hero sheet",
        "kind": "library",
        "body": "Create {{name}}, a {{role}}.",
        "variables": [
            {"name": "name", "type": "string", "required": True},
            {"name": "role", "type": "string", "required": False, "default": "mentor"},
        ],
        "modalities": ["text"],
        "enabled": True,
    }
    body.update(over)
    return body


def test_prompt_crud_roundtrip(client):
    created = client.post(f"{BASE}/prompts", json=_prompt())
    assert created.status_code == 200
    assert created.json()["id"] == "p-1"
    assert created.json()["version"] == 1

    fetched = client.get(f"{BASE}/prompts/p-1")
    assert fetched.status_code == 200
    assert fetched.json()["title"] == "Hero sheet"

    listed = client.get(f"{BASE}/prompts", params={"system_key": "characters"})
    assert listed.status_code == 200
    assert [p["id"] for p in listed.json()] == ["p-1"]

    deleted = client.delete(f"{BASE}/prompts/p-1")
    assert deleted.status_code == 200
    assert deleted.json() == {"deleted": True, "id": "p-1"}
    assert client.get(f"{BASE}/prompts/p-1").status_code == 404


def test_prompt_404_typed(client):
    resp = client.get(f"{BASE}/prompts/nope")
    assert resp.status_code == 404
    detail = resp.json()["detail"]
    assert detail["details"]["resource"] == "prompt"


def test_prompt_template_error_422(client):
    resp = client.post(
        f"{BASE}/prompts",
        json=_prompt(body="Hello {{undeclared}}", variables=[{"name": "name"}]),
    )
    assert resp.status_code == 422
    errors = resp.json()["detail"]["details"]["errors"]
    assert errors[0]["code"] == "undeclared_variable"
    assert errors[0]["variable"] == "undeclared"


def test_prompt_schema_validation_422(client):
    # missing required system_key/tool_key -> FastAPI schema 422
    resp = client.post(f"{BASE}/prompts", json={"title": "no keys"})
    assert resp.status_code == 422
    # render without system_key -> 422
    resp = client.post(f"{BASE}/prompts/render", json={"tool_key": "x"})
    assert resp.status_code == 422


def test_master_promote_demote_and_get_master_route(client):
    assert client.post(f"{BASE}/prompts", json=_prompt("p-a")).status_code == 200
    assert (
        client.post(f"{BASE}/prompts", json=_prompt("p-b", title="Second")).status_code
        == 200
    )

    # no master yet -> null (route must not be captured by /prompts/{id})
    resp = client.get(
        f"{BASE}/prompts/master",
        params={"system": "characters", "tool": "character_builder"},
    )
    assert resp.status_code == 200
    assert resp.json() is None

    promoted = client.post(f"{BASE}/prompts/p-a/master")
    assert promoted.status_code == 200
    assert promoted.json()["kind"] == "master"

    promoted_b = client.post(f"{BASE}/prompts/p-b/master")
    assert promoted_b.status_code == 200
    assert client.get(f"{BASE}/prompts/p-a").json()["kind"] == "library"

    master = client.get(
        f"{BASE}/prompts/master",
        params={"system": "characters", "tool": "character_builder"},
    )
    assert master.status_code == 200
    assert master.json()["id"] == "p-b"

    # master for unknown pair -> 404 typed at render time
    missing = client.post(
        f"{BASE}/prompts/render",
        json={"system_key": "nope", "tool_key": "nope"},
    )
    assert missing.status_code == 404
    assert missing.json()["detail"]["details"]["resource"] == "prompt_master"


def test_duplicate_route(client):
    assert (
        client.post(f"{BASE}/prompts", json=_prompt("p-src", kind="master")).status_code
        == 200
    )
    dup = client.post(f"{BASE}/prompts/p-src/duplicate", json={})
    assert dup.status_code == 200
    assert dup.json()["id"] != "p-src"
    assert dup.json()["kind"] == "library"
    assert dup.json()["title"] == "Hero sheet (copy)"


def test_category_filter_off_lists_whole_library(client):
    client.post(f"{BASE}/prompts", json=_prompt("p-1"))
    client.post(
        f"{BASE}/prompts",
        json=_prompt(
            "p-2",
            system_key="lore",
            tool_key="lore_writer",
            category="lore",
            title="Lore",
        ),
    )
    only_lore = client.get(f"{BASE}/prompts", params={"category": "lore"})
    assert [p["id"] for p in only_lore.json()] == ["p-2"]
    whole = client.get(f"{BASE}/prompts")
    assert {p["id"] for p in whole.json()} == {"p-1", "p-2"}
    whole2 = client.get(
        f"{BASE}/prompts", params={"category": "lore", "include_all_categories": "true"}
    )
    assert {p["id"] for p in whole2.json()} == {"p-1", "p-2"}


def test_seed_masters_and_render(client):
    seeded = client.post(f"{BASE}/prompts/seed-masters", json={"force": False})
    assert seeded.status_code == 200
    assert seeded.json() == {"created": 12, "skipped": 0}
    again = client.post(f"{BASE}/prompts/seed-masters", json={"force": False})
    assert again.json() == {"created": 0, "skipped": 12}

    rendered = client.post(
        f"{BASE}/prompts/render",
        json={
            "system_key": "mesh_pipeline",
            "tool_key": "mesh_image_prompt",
            "variables": {"subject": "a moss-covered golem"},
        },
    )
    assert rendered.status_code == 200
    body = rendered.json()
    assert "a moss-covered golem" in body["rendered_text"]
    assert body["missing_vars"] == []
    assert body["master_prompt_id"] == "master:mesh_pipeline:mesh_image_prompt"
    assert body["injection_id"]

    # required var with no value is listed, not raised
    missing = client.post(
        f"{BASE}/prompts/render",
        json={"system_key": "characters", "tool_key": "character_builder"},
    )
    assert missing.status_code == 200
    assert "name" in missing.json()["missing_vars"]

    injections = client.get(
        f"{BASE}/prompt-injections", params={"system_key": "mesh_pipeline"}
    )
    assert injections.status_code == 200
    assert len(injections.json()) == 1
    assert injections.json()[0]["prompt_id"] == "master:mesh_pipeline:mesh_image_prompt"
