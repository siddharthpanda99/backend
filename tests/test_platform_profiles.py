"""Tests for the 30-profile expansion of load profiles (``PLATFORM_PROFILE``).

Expansion scope on top of the W207 four-profile design (``test_profiles.py``,
which keeps passing unchanged):

* ``Backend/app/core/profiles.json`` is the single-source-of-truth map read by
  BOTH the Python registry (``common_lib.modules.common.profiles``) and
  ``clean-start.sh`` — these tests pin: file parses, exactly 30 profile keys
  (the directive's list), ``none`` is null/all, every listed module name
  exists in the enumerated universe (router ``module`` tags + ``app/modules``
  dirs + ``common_lib/modules`` dirs — no invented/stale names), and
  alwaysCore is inside every non-``none`` profile's effective set.
* Comma-union semantics on the Python side (unknown names ignored
  individually; all-unknown → none), including via ``module_pruning``.
* ``clean-start.sh`` static contract (the full script is never executed):
  ``bash -n`` clean, the in-script ``PLATFORM_PROFILE="none"`` assignment
  exists (env-wins capture lines present), ``export PLATFORM_PROFILE``
  present, NO profile CLI flag anywhere (variable-only selection per the
  amendment), ``profiles.json`` validation/banner present, positional
  ``CONFIG_PATH`` usage and the ``set -uo pipefail`` discipline intact.
* Router-count proof at AST level: under ``game``, strictly fewer literal
  ``ROUTER_DEFINITIONS`` entries survive pruning than under ``none``.

Profile state is reset to ``none`` around every test (``persist=False``
throughout; the real ``memory_config.ini`` is never written).
"""

from __future__ import annotations

import ast
import json
import re
import subprocess
from pathlib import Path

import pytest

from common_lib.modules.common import module_pruning as mp
from common_lib.modules.common import profiles
from common_lib.modules.common.feature_flags import FeatureFlagStore

BACKEND = Path(__file__).resolve().parent.parent
MONOREPO = BACKEND.parent
PROFILES_JSON = BACKEND / "app" / "core" / "profiles.json"
CLEAN_START = BACKEND / "clean-start.sh"

EXPECTED_PROFILES = [
    "none",
    "minimal",
    "game",
    "creative",
    "genai",
    "audio",
    "vision",
    "video",
    "agents",
    "memory",
    "knowledge",
    "data",
    "automation",
    "security",
    "admin",
    "marketplace",
    "docs",
    "mobile",
    "economy",
    "workflows",
    "media3d",
    "research",
    "commerce",
    "social",
    "iot",
    "education",
    "simulation",
    "testing",
    "devtools",
    "full-lite",
]


@pytest.fixture(autouse=True)
def _reset_profile_and_flags():
    mp.set_active_profile("none")
    yield
    mp.set_active_profile("none")
    FeatureFlagStore().reload()


def _load_json() -> dict:
    return json.loads(PROFILES_JSON.read_text(encoding="utf-8"))


def _enumerated_universe() -> set[str]:
    """Real module names: router tags + app/modules dirs + common_lib dirs."""
    routers_src = (BACKEND / "app" / "core" / "routers.py").read_text(encoding="utf-8")
    tags = {
        m.group(1) for m in re.finditer(r'"module"\s*:\s*"([^"]+)"', routers_src)
    } - {"<top-level module name>"}
    app_dirs = {p.name for p in (BACKEND / "app" / "modules").iterdir() if p.is_dir()}
    cl_root = MONOREPO / "Python Libs" / "common_lib" / "src" / "common_lib" / "modules"
    cl_dirs = {
        p.name for p in cl_root.iterdir() if p.is_dir() and p.name != "__pycache__"
    }
    return tags | app_dirs | cl_dirs


# ═══════════════════════════════════════════════════════════════════════════
# profiles.json — the SSOT file itself
# ═══════════════════════════════════════════════════════════════════════════


def test_profiles_json_parses_with_exactly_30_profiles():
    data = _load_json()
    assert set(data.keys()) >= {"comment", "alwaysCore", "profiles"}
    assert list(data["profiles"].keys()) == EXPECTED_PROFILES
    assert len(data["profiles"]) == 30


def test_profiles_json_none_is_null_all():
    data = _load_json()
    assert data["profiles"]["none"] is None
    assert "null" in data["comment"] and "ALL" in data["comment"]
    assert profiles.resolve_profile("none").modules is None
    assert profiles.resolve_profile_modules("none") is None


def test_every_listed_module_exists_in_enumerated_universe():
    data = _load_json()
    universe = _enumerated_universe()
    assert universe, "enumeration unexpectedly empty"
    listed = set(data["alwaysCore"])
    for spec in data["profiles"].values():
        if spec:
            listed.update(spec)
    stale = sorted(listed - universe)
    assert stale == [], f"stale/invented module names in profiles.json: {stale}"


def test_always_core_present_in_every_non_none_profile():
    data = _load_json()
    core = set(data["alwaysCore"])
    assert core, "alwaysCore must be non-empty"
    for name, spec in data["profiles"].items():
        if name == "none":
            continue
        effective = core | set(spec or [])
        assert core <= effective, name
        # Specialty lists never duplicate the core (clean counting).
        assert not (set(spec or []) & core), name


def test_specialty_sets_match_json_through_python_registry():
    data = _load_json()
    assert profiles.profile_names() == tuple(data["profiles"].keys())
    assert len(profiles.profile_names()) == 30
    assert profiles.ALWAYS_CORE == frozenset(m.lower() for m in data["alwaysCore"])
    for name, spec in data["profiles"].items():
        if name == "none":
            continue
        expected = frozenset(data["alwaysCore"]) | frozenset(spec or [])
        assert profiles.resolve_profile(name).modules == expected, name
    assert profiles.resolve_profile("minimal").modules == profiles.ALWAYS_CORE


# ═══════════════════════════════════════════════════════════════════════════
# Comma unions / unknown handling (Python side)
# ═══════════════════════════════════════════════════════════════════════════


def test_comma_union_is_set_union_plus_core_once():
    game = profiles.resolve_profile("game")
    creative = profiles.resolve_profile("creative")
    union = profiles.resolve_profile("game,creative")
    assert union.name == "game,creative"
    assert union.modules == (game.modules | creative.modules)
    assert profiles.resolve_profile_modules("game,creative") == union.modules
    assert "game_engine" in union.modules
    assert "image_processing" in union.modules  # from creative
    assert "ai_models" not in union.modules  # in neither (game excludes it)


def test_unknown_names_ignored_individually_all_unknown_is_none():
    assert profiles.resolve_profile("game,bogus-profile").name == "game"
    assert profiles.resolve_profile("bogus-profile").name == "none"
    assert profiles.resolve_profile_modules("bogus,also-bogus") is None
    assert profiles.read_profile_env({"PLATFORM_PROFILE": "game, nope"}) == "game"
    assert profiles.read_profile_env({"PLATFORM_PROFILE": "nope"}) == "none"
    assert profiles.read_profile_env({}) == "none"


def test_none_inside_union_loads_all():
    assert profiles.resolve_profile("game,none").modules is None
    assert profiles.read_profile_env({"PLATFORM_PROFILE": "game,none"}) == "none"


def test_module_pruning_union_activation():
    mp.set_active_profile("game,creative")
    assert mp.active_profile().name == "game,creative"
    assert mp.profile_allows("game_engine") is True
    assert mp.profile_allows("audio_processing") is True  # via creative
    assert mp.profile_allows("memory") is False  # in neither game nor creative
    mp.set_active_profile("none")
    assert mp.profile_allows("memory") is True


def test_env_read_feeds_create_app_path():
    # The exact pair app.main.create_app uses.
    prof = profiles.set_active_profile(
        profiles.read_profile_env({"PLATFORM_PROFILE": "audio"})
    )
    assert prof.name == "audio"
    assert profiles.profile_allows_module(prof, "audio_processing") is True
    assert profiles.profile_allows_module(prof, "game_engine") is False


# ═══════════════════════════════════════════════════════════════════════════
# Router pruning under the expanded registry (fake entries, no heavy imports)
# ═══════════════════════════════════════════════════════════════════════════


def test_game_profile_prunes_to_game_plus_core_fake_entries():
    from app.core.routers import prune_router_definitions

    def entry(module):
        e = {"router": None, "prefix": "/x", "tags": [module or "core"], "auth": True}
        if module:
            e["module"] = module
        return e

    entries = [
        entry("game_engine"),
        entry("image_processing"),
        entry("audio_processing"),
        entry(None),  # untagged always-on: fail-open under every profile
        entry("common"),
    ]
    mp.set_active_profile("game")
    kept = prune_router_definitions(entries)
    assert [e["tags"] for e in kept] == [["game_engine"], ["core"], ["common"]]

    mp.set_active_profile("game,creative")
    kept_union = prune_router_definitions(entries)
    assert [e["tags"] for e in kept_union] == [
        ["game_engine"],
        ["image_processing"],
        ["audio_processing"],
        ["core"],
        ["common"],
    ]


def test_ast_router_count_game_prunes_more_than_none():
    """Startup-proof count: literal ROUTER_DEFINITIONS entries by profile."""
    src = (BACKEND / "app" / "core" / "routers.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    definitions = None
    for node in ast.walk(tree):
        if isinstance(node, ast.Assign) and any(
            isinstance(t, ast.Name) and t.id == "ROUTER_DEFINITIONS"
            for t in node.targets
        ):
            definitions = node.value
    assert isinstance(definitions, ast.List)

    def entry_module(elt):
        if not isinstance(elt, ast.Dict):
            return "__splat__"
        for key, value in zip(elt.keys, elt.values):
            if (
                isinstance(key, ast.Constant)
                and key.value == "module"
                and isinstance(value, ast.Constant)
            ):
                return value.value
        return None  # untagged always-on

    modules = [entry_module(e) for e in definitions.elts]
    assert len(modules) >= 250  # the real registry, not a toy list

    game_allowed = profiles.resolve_profile("game").modules
    assert game_allowed is not None
    game_kept = [
        m for m in modules if m is None or m == "__splat__" or m in game_allowed
    ]
    # Untagged/splat always survive; tagged game entries survive; the heavy
    # majority does not. `none` keeps every literal entry.
    assert 0 < len(game_kept) < len(modules)
    assert modules.count("game_engine") >= 1
    assert sum(1 for m in modules if m == "game_engine") <= len(game_kept)


# ═══════════════════════════════════════════════════════════════════════════
# clean-start.sh — static contract (never executed)
# ═══════════════════════════════════════════════════════════════════════════


def test_clean_start_script_static_contract():
    text = CLEAN_START.read_text(encoding="utf-8")

    # In-script editable variable (the chosen selection mechanism) + env wins.
    assert 'PLATFORM_PROFILE="none"' in text
    assert '_CALLER_PLATFORM_PROFILE="${PLATFORM_PROFILE:-}"' in text
    assert "export PLATFORM_PROFILE" in text

    # No profile CLI flag anywhere — selection is variable/env only, so the
    # historical positional CONFIG_PATH keeps its meaning.
    assert "--profile" not in text
    assert "[CONFIG_PATH]" in text
    assert "-c, --config PATH" in text

    # Validation + banner read the same SSOT JSON (python3 primary).
    assert "profiles.json" in text
    assert "command -v python3" in text
    assert "Platform profile:" in text
    assert "PYEOF" in text
    assert "Unknown PLATFORM_PROFILE" in text

    # Usage documents the variable + valid values, pointing at the doc.
    assert "Edit PLATFORM_PROFILE in the CONFIGURATION section" in text
    assert "PLATFORM_PROFILES.md" in text
    assert "full-lite" in text

    # set -uo pipefail discipline preserved (the later, deliberate relax of -e).
    assert "set -uo pipefail" in text


def test_clean_start_bash_syntax_clean():
    proc = subprocess.run(
        ["bash", "-n", str(CLEAN_START)],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert proc.returncode == 0, proc.stderr


def test_clean_start_assignment_lines_are_the_documented_ones():
    lines = CLEAN_START.read_text(encoding="utf-8").splitlines()
    assert 'PLATFORM_PROFILE="none"' in lines
    # The editable line sits in the CONFIGURATION section, before usage().
    idx_assign = lines.index('PLATFORM_PROFILE="none"')
    idx_usage = next(i for i, l in enumerate(lines) if l.startswith("usage()"))
    assert idx_assign < idx_usage
