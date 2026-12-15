"""TF-3D-08 globe texture route tests: real service path, minimal app.

Covers ``GET /globe/texture`` (PNG magic + content type + ETag/sha
headers, flag-off 503, oversize width/points typed 400). Fixtures
come from the sibling ``conftest.py`` (flags enabled per-test via
monkeypatch). Generation points kept small (200) for speed.
"""

import hashlib
import io

from PIL import Image

BASE = "/api/v1/game-engine/terraforge"


def test_globe_texture_200_png_magic_etag(client):
    resp = client.get(f"{BASE}/globe/texture?seed=42&points=200&width=64")
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert "globe.png" in resp.headers["content-disposition"]
    digest = hashlib.sha256(resp.content).hexdigest()
    assert resp.headers["etag"] == f'"{digest}"'
    assert resp.headers["x-terraforge-globe-sha256"] == digest
    with Image.open(io.BytesIO(resp.content)) as img:
        assert img.size == (64, 32)
        assert img.mode == "RGB"


def test_globe_texture_deterministic_bytes(client):
    url = f"{BASE}/globe/texture?seed=42&points=200&width=64"
    first = client.get(url)
    second = client.get(url)
    assert first.status_code == 200
    assert second.status_code == 200
    assert first.content == second.content


def test_globe_texture_width_cap_400_typed(client):
    resp = client.get(f"{BASE}/globe/texture?seed=42&points=200&width=2049")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "width"
    assert detail["details"]["requested"] == 2049
    assert detail["details"]["maximum"] == 2048


def test_globe_texture_points_cap_400_typed(client):
    resp = client.get(f"{BASE}/globe/texture?seed=42&points=10001&width=64")
    assert resp.status_code == 400
    detail = resp.json()["detail"]
    assert detail["details"]["field"] == "points"
    assert detail["details"]["requested"] == 10001
    assert detail["details"]["maximum"] == 10000


def test_globe_texture_flag_off_503(client, monkeypatch):
    monkeypatch.setenv("TERRAFORGE_ENABLED", "0")
    resp = client.get(f"{BASE}/globe/texture?seed=42&points=200&width=64")
    assert resp.status_code == 503
    assert "disabled" in resp.json()["detail"]["error"].lower()
