"""TF-MAT-01W: ``biome_materials`` wired into ``GET /catalogues``.

The TF-MAT-01 builder (``two_d.biomes.biome_materials_catalogue()``)
now rides the additive ``CataloguesResponse.biome_materials`` field
(G4): the route populates it, legacy payloads without the field parse
with the ``None`` default, and the catalogues handler stays ungated
(as-read: pure-data assembly, no flag check — flag-off behaviour is
unchanged). Minimal app + flag fixtures come from the sibling
``conftest.py``.
"""

BASE = "/api/v1/game-engine/terraforge"

_LEGACY_KEYS = {
    "status",
    "templates",
    "goods",
    "goods_kinds",
    "biomes",
    "biome_colors",
    "marker_icons",
    "burg_icons",
    "terrain_characters",
}

_ROW_KEYS = {
    "biome_id",
    "base_material",
    "tile_scale_m",
    "rock_slope_threshold_deg",
    "snow_elevation_m",
    "wet_darkening",
}


def test_catalogues_carries_13_material_rows(client):
    resp = client.get(f"{BASE}/catalogues")
    assert resp.status_code == 200
    rows = resp.json()["biome_materials"]
    assert len(rows) == 13
    assert [row["biome_id"] for row in rows] == list(range(13))
    for row in rows:
        assert set(row) == _ROW_KEYS
        assert isinstance(row["biome_id"], int)
        assert isinstance(row["base_material"], str)
        assert isinstance(row["tile_scale_m"], (int, float))
        assert isinstance(row["rock_slope_threshold_deg"], (int, float))
        assert row["snow_elevation_m"] is None or isinstance(
            row["snow_elevation_m"], (int, float)
        )
        assert isinstance(row["wet_darkening"], (int, float))
    by_id = {row["biome_id"]: row for row in rows}
    assert by_id[0]["base_material"] == "water_shallow"
    assert by_id[1]["base_material"] == "desert_sand"
    assert by_id[11]["base_material"] == "snow"
    assert by_id[12]["base_material"] == "rock"
    # Temperature-governed / ocean biomes carry no elevation snowline.
    assert by_id[0]["snow_elevation_m"] is None
    assert by_id[10]["snow_elevation_m"] is None
    assert by_id[11]["snow_elevation_m"] is None


def test_catalogues_legacy_keys_unchanged_plus_new_field(client):
    resp = client.get(f"{BASE}/catalogues")
    assert resp.status_code == 200
    # Exact key-set pin: legacy keys plus the one additive field.
    assert set(resp.json()) == _LEGACY_KEYS | {"biome_materials"}


def test_catalogues_response_default_is_none_additive():
    from common_lib.modules.game_engine.terraforge.schemas import CataloguesResponse

    # Pre-wiring / hand-built payloads parse unchanged (G4).
    assert CataloguesResponse().biome_materials is None
    legacy = CataloguesResponse.model_validate(
        {"status": "ok", "terrain_characters": ["rough"]}
    )
    assert legacy.biome_materials is None


def test_catalogues_flag_off_unchanged(client, monkeypatch):
    # As-read: the catalogues handler has no flag gate (pure-data
    # assembly, ``/devices`` precedent), so TERRAFORGE_ENABLED=0
    # changes nothing — 200 with the same material rows.
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    resp = client.get(f"{BASE}/catalogues")
    assert resp.status_code == 200
    assert len(resp.json()["biome_materials"]) == 13


def test_catalogues_materials_fresh_copies(client):
    first = client.get(f"{BASE}/catalogues").json()["biome_materials"]
    first[0]["base_material"] = "mutated"
    second = client.get(f"{BASE}/catalogues").json()["biome_materials"]
    assert second[0]["base_material"] == "water_shallow"
