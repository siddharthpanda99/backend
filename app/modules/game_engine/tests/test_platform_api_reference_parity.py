"""PLATFORM_API_REFERENCE terraforge-section parity guard (TF-73b).

Parses the terraforge HTTP-routes table appended at the END of the repo-root
``PLATFORM_API_REFERENCE.md`` (section 7, added 2026-12-14) and asserts set
equality of ``(method, path)`` pairs against live FastAPI introspection of
the terraforge router mounted on a minimal app — the same mounting the
sibling route tests use via ``conftest.py`` (``/api/v1/game-engine/terraforge``).

Scope is ONLY ``terraforge_router`` (incl. its 6 generation-graph routes);
the customization/mechanics routers are out of scope. ``HEAD``/``OPTIONS``
auto-methods are excluded from both sides (the doc lists declared methods).

Skips ONLY when the terraforge router cannot be imported in this
environment (explicit reason); a missing/unparseable reference section is
a hard failure, never a skip.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

PREFIX = "/api/v1/game-engine/terraforge"
REFERENCE_NAME = "PLATFORM_API_REFERENCE.md"
SECTION_HEADING = "## 7. TerraForge HTTP Routes"
ROW_RE = re.compile(
    r"^\|\s*`(GET|POST|PUT|DELETE|PATCH)`\s*\|\s*`(/api/v1/game-engine/terraforge[^`]*)`\s*\|",
    re.MULTILINE,
)


def _reference_path() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / REFERENCE_NAME
        if candidate.is_file():
            return candidate
    raise AssertionError(
        f"{REFERENCE_NAME} not found walking up from {__file__} — "
        "the parity guard cannot run without the reference doc"
    )


def _documented_routes() -> set[tuple[str, str]]:
    text = _reference_path().read_text(encoding="utf-8")
    start = text.find(SECTION_HEADING)
    assert start != -1, (
        f"terraforge section heading {SECTION_HEADING!r} not found in "
        f"{REFERENCE_NAME} — TF-73b section must be appended at END"
    )
    section = text[start:]
    rows = ROW_RE.findall(section)
    assert rows, "no terraforge route rows parsed from the TF-73b section"
    assert len(rows) == len(set(rows)), (
        "duplicate (method, path) rows in TF-73b section"
    )
    return set(rows)


def _live_routes() -> set[tuple[str, str]]:
    try:
        from app.modules.game_engine.routes import router as terraforge_router
        from fastapi import FastAPI
        from fastapi.routing import APIRoute
    except ImportError as exc:  # import unavailable in this env (e.g. no Backend venv)
        pytest.skip(f"terraforge router import unavailable in this env: {exc!r}")
    app = FastAPI()
    app.include_router(terraforge_router, prefix=PREFIX)
    live: set[tuple[str, str]] = set()
    for route in app.routes:
        if isinstance(route, APIRoute):
            for method in sorted((route.methods or set()) - {"HEAD", "OPTIONS"}):
                live.add((method, route.path))
            continue
        # GENQ-11D: newer FastAPI wraps included routers in an
        # ``_IncludedRouter`` (no ``APIRoute`` members on ``app.routes``),
        # which made this guard see an empty live set for every route.
        # Unwrap via ``original_router`` and re-prefix its relative paths.
        original = getattr(route, "original_router", None)
        if original is not None:
            for sub in original.routes:
                if not isinstance(sub, APIRoute):
                    continue
                for method in sorted((sub.methods or set()) - {"HEAD", "OPTIONS"}):
                    live.add((method, PREFIX + sub.path))
    return live


def test_platform_api_reference_terraforge_routes_match_live_router():
    documented = _documented_routes()
    live = _live_routes()
    missing = sorted(live - documented)
    extra = sorted(documented - live)
    assert not missing and not extra, (
        "PLATFORM_API_REFERENCE.md §7 terraforge table drifted from the live "
        f"terraforge_router.\n  live but undocumented: {missing}\n"
        f"  documented but not live: {extra}"
    )


def test_terraforge_section_includes_generation_graph_routes():
    documented = _documented_routes()
    generation_graph = {
        (method, path) for method, path in documented if "/generation-graph/" in path
    }
    assert len(generation_graph) == 6, (
        f"expected the 6 generation-graph routes inside terraforge_router, "
        f"documented: {sorted(generation_graph)}"
    )
