"""Wave-5a full-world + catalogues route tests: real service paths.

Covers ``POST /generate/world`` (full ``SemanticWorld``, HTTP points
cap 10000, flag gate, downstream count validation) and
``GET /catalogues`` (static Wave-4 catalogue tables). Minimal app +
flag fixtures come from the sibling ``conftest.py``.
"""

BASE = "/api/v1/game-engine/terraforge"

_CELL_FIELDS = {
    "id",
    "x",
    "y",
    "elevation",
    "biome_id",
    "temperature",
    "precipitation",
    "flux",
    "state_id",
    "province_id",
    "culture_id",
    "religion_id",
    "population",
    "neighbors",
}

_WORLD_KEYS = {
    "seed",
    "world_size_m",
    "sea_level_m",
    "cells",
    "rivers",
    "routes",
    "burgs",
    "biomes",
    "lakes",
    "features",
    "states",
    "provinces",
    "cultures",
    "religions",
    "goods",
    "markets",
    "story_markers",
    "notes",
    "journeys",
    "labels",
    "legends",
    "measurers",
}


def test_world_200_shape_small_fixture(client):
    resp = client.post(f"{BASE}/generate/world", json={"seed": 42, "points": 300})
    assert resp.status_code == 200
    body = resp.json()
    assert _WORLD_KEYS <= set(body)
    # build_graph yields exactly `points` centres -> cells == requested.
    assert len(body["cells"]) == 300
    assert _CELL_FIELDS <= set(body["cells"][0])
    assert len(body["burgs"]) >= 1
    assert len(body["states"]) >= 1
    assert len(body["provinces"]) >= 1
    # Burg Wave-2/3 fields ride every settlement.
    burg = body["burgs"][0]
    assert burg["rank"] in {"capital", "city", "town", "village"}
    assert "produces" in burg
    # Biome table keyed by id (JSON string keys), ocean present.
    assert "0" in body["biomes"]
    for route in body["routes"]:
        assert "transport" in route


def test_world_points_cap_400_typed_body(client):
    resp = client.post(f"{BASE}/generate/world", json={"seed": 1, "points": 10001})
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "points"
    assert detail["details"]["requested"] == 10001
    assert detail["details"]["maximum"] == 10000


def test_world_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    resp = client.post(f"{BASE}/generate/world", json={"seed": 1, "points": 100})
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()


def test_world_invalid_count_400_typed_body(client):
    # journeys_count is pipeline-validated; states_count in polities.
    resp = client.post(
        f"{BASE}/generate/world",
        json={"seed": 1, "points": 300, "journeys_count": -1},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "journeys_count"

    resp = client.post(
        f"{BASE}/generate/world",
        json={"seed": 1, "points": 300, "states_count": 0},
    )
    assert resp.status_code == 400
    assert resp.json()["detail"]["details"]["field"] == "states_count"


def test_catalogues_200_contains_templates_goods_biomes(client):
    resp = client.get(f"{BASE}/catalogues")
    assert resp.status_code == 200
    body = resp.json()
    template_ids = {row["id"] for row in body["templates"]}
    assert template_ids == {
        "continent",
        "large_island",
        "archipelago",
        "peninsula",
        "coastal_realm",
    }
    assert body["goods_kinds"] == list(body["goods"].keys())
    assert len(body["goods_kinds"]) == 14
    assert body["goods"]["timber"]["label"] == "Timber"
    # biome ids 0..12 as JSON string keys.
    assert set(body["biomes"].keys()) == {str(i) for i in range(13)}
    assert body["biomes"]["0"]["name"] == "Ocean"
    assert body["marker_icons"]["fair"] == "marker.fair"
    assert body["burg_icons"]["capital"] == "burg.capital"
    assert body["terrain_characters"] == ["smooth", "gentle", "rough", "rugged"]


def test_world_payload_size_bound(client):
    # Measured seed-42 HTTP: 800pts = 291,570 B (~0.29 MB), 2500pts = 888,683 B (~0.89 MB).
    for points in (800, 2500):
        resp = client.post(
            f"{BASE}/generate/world", json={"seed": 42, "points": points}
        )
        assert resp.status_code == 200
        size_mb = len(resp.content) / 1_000_000
        print(
            f"world payload points={points} bytes={len(resp.content)} MB={size_mb:.2f}"
        )
        assert len(resp.content) < 5_000_000
