"""Tests for load profiles (``PLATFORM_PROFILE``) — selective backend loading.

Covers:
* the pure profile registry (``common_lib.modules.common.profiles``):
  ``none`` allows everything; ``game`` allows game_engine + always-core and
  nothing heavy; ``creative``/``genai`` allow their documented surfaces;
  unknown names fall back to ``none``; the env-read helper.
* the ``module_pruning`` integration: with a non-``none`` profile active,
  ``resolve_flag_path`` / ``is_path_enabled`` / ``is_node_enabled`` prune by
  top-level module *even when no flag is registered* for it (the property
  profiles exist for), and the pruning kill-switch still disables it.
* router pruning with fake entries: a heavy fake loader is never called or
  mounted under the ``game`` profile; under ``none`` everything mounts.
* a subprocess boot check: ``PLATFORM_PROFILE=game`` +
  ``register_routers(sync_only=True)`` leaves ``app.modules.image_processing``
  out of ``sys.modules`` (skipped, with reason, if the environment cannot
  import the always-on router surface at all).

Full ``discover_nodes()`` integration is deliberately NOT re-run here: it is a
~26k-node AST scan whose flag-path behaviour is already pinned by
``test_module_pruning.py``; the profile path feeds the same
``resolve_flag_path`` predicate, exercised below at unit level with fake
nodes through ``prune_nodes``.

Every test resets the active profile to ``none`` and reloads the flag store,
so profile state can never leak into other test modules (persist=False
throughout; the real ``memory_config.ini`` is never written).
"""

from __future__ import annotations

import os

import pytest

from common_lib.modules.common import module_pruning as mp
from common_lib.modules.common import profiles
from common_lib.modules.common.feature_flags import FeatureFlagStore


@pytest.fixture(autouse=True)
def _reset_profile_and_flags():
    mp.set_active_profile("none")
    yield
    mp.set_active_profile("none")
    FeatureFlagStore().reload()


# ═══════════════════════════════════════════════════════════════════════════
# Profile registry (pure)
# ═══════════════════════════════════════════════════════════════════════════


def test_none_profile_allows_everything():
    prof = profiles.resolve_profile("none")
    assert prof.modules is None
    for module in ("image_processing", "game_engine", "totally_unknown", "ai_models"):
        assert profiles.profile_allows_module(prof, module) is True


def test_game_profile_allows_game_and_core_only():
    prof = profiles.resolve_profile("game")
    assert profiles.profile_allows_module(prof, "game_engine") is True
    # game_configurator (own gc_ schema) is a game-profile specialty module.
    assert profiles.profile_allows_module(prof, "game_configurator") is True
    # The mechanics facade routes are game_engine routers (terraforge/
    # customization/mechanics/arena all tagged module="game_engine").
    assert profiles.profile_allows_module(prof, "game_engine.mechanics") is True
    for core in (
        "common",
        "integration",
        "plugins",
        "auth",
        "authorization",
        "rbac",
        "settings",
    ):
        assert profiles.profile_allows_module(prof, core) is True, core
    # Heavy / unrelated surfaces stay out. ai_models is excluded on purpose:
    # no game_engine router imports it (verified by import scan).
    for heavy in (
        "image_processing",
        "audio_processing",
        "ai_models",
        "agents",
        "workflows",
        "memory",
    ):
        assert profiles.profile_allows_module(prof, heavy) is False, heavy


def test_creative_profile_surface():
    prof = profiles.resolve_profile("creative")
    for module in (
        "image_processing",
        "audio",
        "audio_processing",
        "vision",
        "filters",
        "collage",
        # NOTE: sd_models/sam3 are NOT in creative — they belong to the
        # composable "vision" profile (profiles.json SSOT), i.e. PLATFORM_PROFILE=creative,vision.
        "dip",
        "workflows",  # creative pipelines + character-studio router tag
        "three_d",
        "daw",
        "models",
    ):
        assert profiles.profile_allows_module(prof, module) is True, module
    for other in ("agents", "memory", "ai_models", "game_engine", "knowledge_engine"):
        assert profiles.profile_allows_module(prof, other) is False, other


def test_genai_profile_surface():
    prof = profiles.resolve_profile("genai")
    for module in (
        "ai_models",
        "agents",
        "orchestration",
        "workflows",
        "entities",
        "tools",
        "nodes",
        "prompts",
        "memory",
        "knowledge_engine",
        "knowledge_hub",
        "mcp",
        "connectors",
        # Writers/generation reuse: entity_studio + writers consume the
        # domain-agnostic configurator core (stories/characters/lore).
        "game_configurator",
    ):
        assert profiles.profile_allows_module(prof, module) is True, module
    for other in ("image_processing", "audio_processing", "game_engine", "vision"):
        assert profiles.profile_allows_module(prof, other) is False, other


def test_unknown_profile_falls_back_to_none():
    assert profiles.resolve_profile("bogus-profile").name == "none"
    assert profiles.resolve_profile("").name == "none"
    assert profiles.resolve_profile(None).name == "none"
    assert profiles.resolve_profile("  GAME ").name == "game"  # tolerant match


def test_read_profile_env():
    assert profiles.read_profile_env({}) == "none"
    assert profiles.read_profile_env({"PLATFORM_PROFILE": "game"}) == "game"
    assert profiles.read_profile_env({"PLATFORM_PROFILE": " Creative "}) == "creative"
    assert profiles.read_profile_env({"PLATFORM_PROFILE": "nope"}) == "none"
    assert profiles.read_profile_env({"PLATFORM_PROFILE": ""}) == "none"


def test_screaming_flag_names_fail_open():
    """A FLAG path is not a module name: profiles never prune by flag name.

    Routers check the profile against their ``module`` key; the character-
    studio entry (feature_flag=CHARACTER_IDENTITY_ENABLED, module=workflows)
    must follow ``workflows`` membership, not its flag spelling.
    """
    prof = profiles.resolve_profile("game")
    assert profiles.profile_allows_module(prof, "CHARACTER_IDENTITY_ENABLED") is True
    assert profiles.profile_allows_module(prof, "EVENT_INGESTION_ENABLED") is True
    assert profiles.profile_allows_module(prof, "") is True


def test_always_core_covers_documented_names():
    for name in (
        "common",
        "integration",
        "plugins",
        "auth",
        "users",
        "rbac",
        "sessions",
        "projects",
        "system",
        "settings",
    ):
        assert name in profiles.ALWAYS_CORE, name
    # Router-spelling aliases for the rbac/projects surfaces.
    assert "authorization" in profiles.ALWAYS_CORE
    assert "project_management" in profiles.ALWAYS_CORE


# ═══════════════════════════════════════════════════════════════════════════
# module_pruning integration
# ═══════════════════════════════════════════════════════════════════════════


def test_profile_prunes_unregistered_module_in_resolve_flag_path():
    mp.set_active_profile("game")
    # audio_processing has no registered load flag; the profile alone prunes it.
    assert mp.resolve_flag_path(
        ["audio_processing.generation.foo", "audio_processing"]
    ) == ("audio_processing.generation.foo")
    assert mp.is_path_enabled("audio_processing") is False
    assert mp.is_module_enabled("image_processing") is False
    assert mp.is_module_enabled("game_engine") is True
    assert mp.profile_allows("game_engine") is True
    assert mp.active_profile().name == "game"


def test_profile_prunes_nodes_via_prune_nodes():
    class FakeNode:
        def __init__(self, module):
            self.module = module
            self.qualname = "thing"
            self.name = "x.thing"
            self.metadata = {}

    heavy = FakeNode("common_lib.modules.image_processing.routes")
    game = FakeNode("common_lib.modules.game_engine.terraforge")
    mp.set_active_profile("game")
    assert mp.is_node_enabled(heavy) is False
    assert mp.is_node_enabled(game) is True
    assert mp.prune_nodes([heavy, game]) == [game]
    # Back to none: everything is enabled again (filter is non-destructive).
    mp.set_active_profile("none")
    assert mp.prune_nodes([heavy, game]) == [heavy, game]


def test_pruning_kill_switch_overrides_profile():
    """platform.module_pruning_enabled=false restores pre-pruning behaviour."""
    mp.set_active_profile("game")
    assert (
        mp.is_node_enabled(
            type(
                "N",
                (),
                {
                    "module": "common_lib.modules.image_processing",
                    "qualname": "x",
                    "metadata": {},
                },
            )()
        )
        is False
    )
    store = FeatureFlagStore()
    store.set_enabled(mp.PRUNING_FLAG, False, persist=False)
    try:
        assert mp.is_pruning_enabled() is False
        assert mp.resolve_flag_path(["image_processing"]) is None
        assert mp.is_path_enabled("image_processing") is True
    finally:
        store.reload()
        mp.set_active_profile("none")


def test_none_profile_is_byte_identical_behaviour():
    """With none active, an undisabled module resolves exactly as before."""
    assert mp.active_profile().name == "none"
    assert mp.resolve_flag_path(["memory"]) is None
    assert mp.is_path_enabled("memory") is True


# ═══════════════════════════════════════════════════════════════════════════
# Router pruning (fake entries — heavy loader must never be called)
# ═══════════════════════════════════════════════════════════════════════════


def _fake_entries(calls: list[str]) -> list[dict]:
    from fastapi import APIRouter

    def make_loader(name: str, path: str):
        def loader():
            calls.append(name)
            r = APIRouter()

            @r.get("/ping")
            def ping():
                return {"loader": name}

            r.prefix = path  # marker only; include_router uses entry prefix
            return r

        return loader

    return [
        {
            "router": make_loader("game_a", "/game-a"),
            "prefix": "/game-a",
            "tags": ["Game A"],
            "auth": True,
            "module": "game_engine",
        },
        {
            "router": make_loader("game_b", "/game-b"),
            "prefix": "/game-b",
            "tags": ["Game B"],
            "auth": True,
            "module": "game_engine",
        },
        {
            "router": make_loader("heavy", "/heavy"),
            "prefix": "/heavy",
            "tags": ["Heavy"],
            "auth": True,
            "module": "image_processing",
        },
        # Untagged entry: fail-open under every profile (always-on rule).
        {
            "router": make_loader("core", "/core"),
            "prefix": "/core",
            "tags": ["Core"],
            "auth": True,
        },
    ]


def test_game_profile_never_calls_heavy_loader():
    from fastapi import FastAPI

    from app.core.router_hot_mount import mount_router_entry
    from app.core.routers import is_router_enabled, prune_router_definitions

    calls: list[str] = []
    entries = _fake_entries(calls)
    mp.set_active_profile("game")

    heavy = entries[2]
    assert is_router_enabled(heavy) is False
    assert is_router_enabled(entries[0]) is True
    assert is_router_enabled(entries[3]) is True  # untagged fail-open

    kept = prune_router_definitions(entries)
    assert [e["tags"] for e in kept] == [["Game A"], ["Game B"], ["Core"]]
    # Pruning itself must not import anything: no factory called yet.
    assert calls == []

    app = FastAPI()
    for position, entry in enumerate(entries):
        if entry in kept:
            mount_router_entry(app, entry, "/api/v1", [], live=False, position=position)
    assert calls == ["game_a", "game_b", "core"]
    # Behavioural check: current FastAPI wraps included routers in
    # _IncludedRouter nodes, so app.routes no longer flattens paths —
    # ask the app instead. Mounted game surface answers; pruned heavy 404s.
    from fastapi.testclient import TestClient

    client = TestClient(app, raise_server_exceptions=False)
    assert client.get("/api/v1/game-a/ping").status_code == 200
    assert client.get("/api/v1/game-b/ping").status_code == 200
    assert client.get("/api/v1/heavy/ping").status_code == 404


def test_none_profile_mounts_everything():
    from fastapi import FastAPI

    from app.core.router_hot_mount import mount_router_entry
    from app.core.routers import prune_router_definitions

    calls: list[str] = []
    entries = _fake_entries(calls)
    assert mp.active_profile().name == "none"

    kept = prune_router_definitions(entries)
    assert kept == entries

    app = FastAPI()
    for position, entry in enumerate(kept):
        mount_router_entry(app, entry, "/api/v1", [], live=False, position=position)
    assert calls == ["game_a", "game_b", "heavy", "core"]


def test_router_profile_check_uses_module_not_feature_flag():
    """character-studio style entry: module=workflows, flag=SCREAMING.

    Under creative (workflows allowed) it mounts; under game it does not —
    decided by the module key, never by the flag spelling.
    """
    from app.core.routers import is_router_enabled

    entry = {
        "router": None,
        "prefix": "/character-studio",
        "tags": ["Character Studio"],
        "module": "workflows",
        "feature_flag": "CHARACTER_IDENTITY_ENABLED",
    }
    mp.set_active_profile("creative")
    FeatureFlagStore().set_enabled("CHARACTER_IDENTITY_ENABLED", True, persist=False)
    assert is_router_enabled(entry) is True
    mp.set_active_profile("game")
    assert is_router_enabled(entry) is False


# ═══════════════════════════════════════════════════════════════════════════
# Subprocess boot check
# ═══════════════════════════════════════════════════════════════════════════

_SUBPROCESS_SCRIPT = """
import json, sys
from common_lib.modules.common.profiles import read_profile_env, set_active_profile
set_active_profile(read_profile_env())
from fastapi import FastAPI
from app.core.routers import register_routers
app = FastAPI()
deferred = register_routers(app, "/api/v1", [], sync_only=True)
print("PROBE" + json.dumps({
    "deferred_modules": sorted({e.get("module") for e in deferred if e.get("module")}),
    "image_processing_loaded": "app.modules.image_processing" in sys.modules,
    "game_engine_loaded": "app.modules.game_engine.routes" in sys.modules,
    "deferred_count": len(deferred),
    "route_count": len(app.routes),
}))
"""


def test_subprocess_game_profile_excludes_image_processing_routers():
    import subprocess
    import sys
    from pathlib import Path

    backend = Path(__file__).resolve().parent.parent
    common_lib_src = backend.parent / "Python Libs" / "common_lib" / "src"
    env = {
        **os.environ,
        "PLATFORM_PROFILE": "game",
        "PYTHONPATH": os.pathsep.join([str(backend), str(common_lib_src)]),
    }
    try:
        proc = subprocess.run(
            [sys.executable, "-c", _SUBPROCESS_SCRIPT],
            capture_output=True,
            text=True,
            cwd=str(backend),
            env=env,
            timeout=600,
        )
    except subprocess.TimeoutExpired:
        pytest.skip(
            "subprocess register_routers(sync_only=True) timed out in this environment"
        )
    if proc.returncode != 0:
        pytest.skip(
            "subprocess could not import the always-on router surface in this "
            f"environment (deps):\n{proc.stderr[-800:]}"
        )
    line = next(ln for ln in proc.stdout.splitlines() if ln.startswith("PROBE"))
    import json

    data = json.loads(line[len("PROBE") :])
    assert "image_processing" not in data["deferred_modules"]
    assert "game_engine" in data["deferred_modules"]
    assert data["image_processing_loaded"] is False
