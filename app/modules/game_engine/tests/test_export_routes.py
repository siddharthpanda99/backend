"""Wave-6 export route tests: real service paths, minimal app.

Covers the thin ``/export/*`` handlers (fresh world per request,
points <= 800 typed 400, flag-off 503, content types +
Content-Disposition filenames). Fixtures come from the sibling
``conftest.py`` (flags enabled per-test via monkeypatch).
"""

import struct

BASE = "/api/v1/game-engine/terraforge"
Q = "seed=42&points=300"


def test_export_world_json_200(client):
    resp = client.get(f"{BASE}/export/world.json?{Q}")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("application/json")
    body = resp.json()
    assert len(body["cells"]) == 300
    assert body["seed"] == "42"


def test_export_geojson_200_counts(client):
    resp = client.get(f"{BASE}/export/world.geojson?{Q}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["type"] == "FeatureCollection"
    kinds = [f["properties"]["kind"] for f in body["features"]]
    assert kinds.count("cell") == 300
    assert kinds.count("burg") >= 1


def test_export_csvs_200_content_type_and_disposition(client):
    resp = client.get(f"{BASE}/export/burgs.csv?{Q}")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/csv")
    assert (
        'filename="terraforge-seed42-burgs.csv"' in resp.headers["content-disposition"]
    )
    lines = resp.text.strip().splitlines()
    assert lines[0].startswith("id,name,cell_id,")
    assert len(lines) >= 2

    resp = client.get(f"{BASE}/export/cells.csv?{Q}")
    assert resp.status_code == 200
    assert resp.text.splitlines()[0].startswith("id,x,y,x_m,y_m,")
    assert len(resp.text.strip().splitlines()) == 301  # header + 300 cells


def test_export_map_fmg_json_200_lite_labels(client):
    resp = client.get(f"{BASE}/export/map.fmg.json?{Q}")
    assert resp.status_code == 200
    body = resp.json()
    assert body["format"] == "terraforge-fmg-map-lite"
    assert body["fmg_load_claim"] is False
    assert len(body["cells"]["x"]) == 300


def test_export_map_svg_200(client):
    resp = client.get(f"{BASE}/export/map.svg?{Q}")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("image/svg+xml")
    assert "terraforge-seed42-map.svg" in resp.headers["content-disposition"]
    assert "<svg" in resp.text


def test_export_heightmap_png_200(client):
    resp = client.get(f"{BASE}/export/heightmap.png?{Q}&res=64")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert "heightmap.png" in resp.headers["content-disposition"]
    assert resp.content[:8] == b"\x89PNG\r\n\x1a\n"


def test_export_heightmap_r16_200(client):
    resp = client.get(f"{BASE}/export/heightmap.r16?{Q}&res=32")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/octet-stream"
    assert len(resp.content) == 32 * 32 * 2


def test_export_heightmap_exr_200_magic(client):
    resp = client.get(f"{BASE}/export/heightmap.exr?{Q}&res=16")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "application/octet-stream"
    assert struct.unpack_from("<I", resp.content, 0)[0] == 20000630


def test_export_points_cap_400_typed(client):
    resp = client.get(f"{BASE}/export/world.json?seed=1&points=801")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "points"
    assert detail["details"]["requested"] == 801
    assert detail["details"]["maximum"] == 800


def test_export_heightmap_res_cap_400_typed(client):
    resp = client.get(f"{BASE}/export/heightmap.png?{Q}&res=1025")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "res"
    assert detail["details"]["maximum"] == 1024


def test_export_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    for path in (
        "/export/world.json",
        "/export/world.geojson",
        "/export/burgs.csv",
        "/export/map.svg",
        "/export/heightmap.png",
    ):
        resp = client.get(f"{BASE}{path}?{Q}&res=16")
        assert resp.status_code == 503, path
        assert "disabled" in resp.json()["detail"]["error"].lower()
