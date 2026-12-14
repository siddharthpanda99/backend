"""TF-59j: ``scripts/check_godot_importer_sync.py`` -- importer sync checker.

The checker codifies the PROVENANCE.md (TF-59h) sync procedure: canonical
sha256 vs the PROVENANCE hash-table pins, external sha256 vs canonical,
and external git HEAD vs the PROVENANCE-recorded HEAD. These tests build
fake canonical/external trees under ``tmp_path`` only (PROVENANCE hash
table generated in-test from computed hashes) and drive the script via
``subprocess`` with explicit ``--canonical``/``--external`` args -- the
real canonical dir is never mutated or used as a subprocess target.
"""

from __future__ import annotations

import hashlib
import importlib.util
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

_FILES: dict[str, bytes] = {
    "terraforge_importer.gd": b"class_name TerraForgeImporter\nextends RefCounted\n",
    "plugin.cfg": b'[plugin]\nname="TerraForge Importer"\nversion="1.0"\n',
    "README.md": b"# TerraForge Importer\nheightmap.r16 R16\n",
}


def _find_script() -> Path:
    for parent in Path(__file__).resolve().parents:
        candidate = parent / "scripts" / "check_godot_importer_sync.py"
        if candidate.is_file():
            return candidate
    raise AssertionError(
        "scripts/check_godot_importer_sync.py not found above test file"
    )


_SCRIPT = _find_script()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _provenance_text(
    files: dict[str, bytes],
    head_full: str | None = None,
    head_short: str | None = None,
) -> str:
    lines = [
        "# Provenance -- fake (TF-59j test)",
        "",
        "## Source",
        "",
        "| Field | Value |",
        "|---|---|",
    ]
    if head_short is not None:
        lines.append(f"| Source git HEAD (short) | `{head_short}` |")
    if head_full is not None:
        lines.append(f"| Source git HEAD (full) | `{head_full}` (fake) |")
    lines += ["", "## Files and sha256", "", "| File | sha256 |", "|---|---|"]
    for name, data in files.items():
        annotation = " (401 lines)" if name.endswith(".gd") else ""
        lines.append(f"| `{name}`{annotation} | `{_sha256(data)}` |")
    lines.append("")
    return "\n".join(lines)


def _write_tree(root: Path, files: dict[str, bytes]) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    for name, data in files.items():
        (root / name).write_bytes(data)
    return root


def _make_pair(
    tmp_path: Path,
    canonical_files: dict[str, bytes] | None = None,
    external_files: dict[str, bytes] | None = None,
    head_full: str | None = None,
    head_short: str | None = None,
) -> tuple[Path, Path]:
    """Fake canonical (with PROVENANCE pinning canonical_files) + external."""
    canonical_files = _FILES if canonical_files is None else canonical_files
    external_files = canonical_files if external_files is None else external_files
    canonical = _write_tree(tmp_path / "canonical", canonical_files)
    (canonical / "PROVENANCE.md").write_text(
        _provenance_text(canonical_files, head_full=head_full, head_short=head_short),
        encoding="utf-8",
    )
    external = _write_tree(
        tmp_path / "external-proj" / "addons" / "terraforge_importer", external_files
    )
    return canonical, external


def _run(canonical: Path, external: Path, *extra: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [
            sys.executable,
            str(_SCRIPT),
            "--canonical",
            str(canonical),
            "--external",
            str(external),
            *extra,
        ],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def test_in_sync_exit0_human(tmp_path: Path) -> None:
    canonical, external = _make_pair(tmp_path)
    proc = _run(canonical, external)
    assert proc.returncode == 0, proc.stdout + proc.stderr
    assert "status: in-sync" in proc.stdout
    assert "OK terraforge_importer.gd" in proc.stdout
    assert "problems: none" in proc.stdout
    # No git repo under tmp_path -> HEAD is best-effort unverified, not drift.
    assert "head: unverified" in proc.stdout


def test_json_mode_in_sync_parses(tmp_path: Path) -> None:
    canonical, external = _make_pair(tmp_path)
    proc = _run(canonical, external, "--json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["status"] == "in-sync"
    assert result["exit_code"] == 0
    assert result["external_present"] is True
    assert result["head_status"] == "unverified"
    assert result["problems"] == []
    assert result["pinned"] == {name: _sha256(data) for name, data in _FILES.items()}
    by_file = {entry["file"]: entry for entry in result["files"]}
    assert set(by_file) == set(_FILES)
    for name, data in _FILES.items():
        entry = by_file[name]
        assert entry["canonical_sha256"] == _sha256(data)
        assert entry["external_sha256"] == _sha256(data)
        assert entry["pinned_sha256"] == _sha256(data)
        assert entry["canonical_ok"] is True
        assert entry["external_ok"] is True


def test_drifted_external_exit1_lists_file(tmp_path: Path) -> None:
    drifted = dict(_FILES)
    drifted["plugin.cfg"] = b'[plugin]\nname="Tampered"\nversion="9.9"\n'
    canonical, external = _make_pair(tmp_path, external_files=drifted)
    proc = _run(canonical, external, "--json")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["status"] == "drift"
    assert result["exit_code"] == 1
    kinds = {(p["kind"], p["file"]) for p in result["problems"]}
    assert ("external-drift", "plugin.cfg") in kinds
    drifted_entry = next(e for e in result["files"] if e["file"] == "plugin.cfg")
    assert drifted_entry["external_ok"] is False
    assert drifted_entry["canonical_ok"] is True
    # Untouched files stay OK.
    assert all(
        e["external_ok"] is True for e in result["files"] if e["file"] != "plugin.cfg"
    )
    # Human mode also lists the drifted file.
    human = _run(canonical, external)
    assert human.returncode == 1
    assert "DRIFT plugin.cfg" in human.stdout


def test_tampered_canonical_exit1(tmp_path: Path) -> None:
    canonical, external = _make_pair(tmp_path)
    (canonical / "README.md").write_bytes(b"tampered after pinning\n")
    proc = _run(canonical, external, "--json")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["status"] == "drift"
    kinds = {(p["kind"], p["file"]) for p in result["problems"]}
    assert ("canonical-hash-mismatch", "README.md") in kinds
    entry = next(e for e in result["files"] if e["file"] == "README.md")
    assert entry["canonical_ok"] is False
    assert entry["canonical_sha256"] == _sha256(b"tampered after pinning\n")
    assert entry["pinned_sha256"] == _sha256(_FILES["README.md"])


def test_external_absent_exit0_status(tmp_path: Path) -> None:
    canonical, _external = _make_pair(tmp_path)
    absent = tmp_path / "no-such-external"
    proc = _run(canonical, absent, "--json")
    assert proc.returncode == 0, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["status"] == "external-absent"
    assert result["exit_code"] == 0
    assert result["external_present"] is False
    assert result["head_status"] == "external-absent"
    assert result["external_head"] is None
    assert result["problems"] == []
    assert all(e["canonical_ok"] is True for e in result["files"])
    assert all(e["external_sha256"] is None for e in result["files"])
    assert all(e["external_ok"] is None for e in result["files"])
    assert any("external dir absent" in note for note in result["notes"])


def test_missing_canonical_dir_exit2(tmp_path: Path) -> None:
    canonical, external = _make_pair(tmp_path)
    proc = _run(tmp_path / "missing-canonical", external, "--json")
    assert proc.returncode == 2, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    assert result["status"] == "error"
    assert result["exit_code"] == 2
    assert result["problems"][0]["kind"] == "io-error"
    assert canonical.is_dir()  # the real fake tree was untouched


def test_missing_pinned_external_file_exit1(tmp_path: Path) -> None:
    canonical, external = _make_pair(tmp_path)
    (external / "README.md").unlink()
    proc = _run(canonical, external, "--json")
    assert proc.returncode == 1, proc.stdout + proc.stderr
    result = json.loads(proc.stdout)
    kinds = {(p["kind"], p["file"]) for p in result["problems"]}
    assert ("external-missing-file", "README.md") in kinds


def test_default_canonical_resolution_from_script_location() -> None:
    spec = importlib.util.spec_from_file_location("check_godot_importer_sync", _SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    expected = _SCRIPT.resolve().parents[1] / Path(
        "Backend Monorepo/Python Libs/common_lib/src/common_lib/modules/game_engine"
        "/terraforge/asset_production/importers/godot"
    )
    assert module._default_canonical_dir() == expected


def _git(repo: Path, *args: str) -> str:
    proc = subprocess.run(
        ["git", "-C", str(repo), *args],
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )
    assert proc.returncode == 0, proc.stdout + proc.stderr
    return proc.stdout


def test_external_git_head_match_then_mismatch(tmp_path: Path) -> None:
    if shutil.which("git") is None:
        pytest.skip("git not available for HEAD-match fixture")
    repo = tmp_path / "new-game-project"
    external = _write_tree(repo / "addons" / "terraforge_importer", _FILES)
    _git(repo, "init", "-q")
    _git(repo, "add", "-A")
    _git(
        repo,
        "-c",
        "user.name=TF Test",
        "-c",
        "user.email=test@example.invalid",
        "commit",
        "-qm",
        "fake proven importer",
    )
    head = _git(repo, "rev-parse", "HEAD").strip()
    assert len(head) == 40

    canonical, _ = _make_pair(tmp_path, head_full=head, head_short=head[:7])
    # _make_pair wrote its own external tree; point --external at the git one.
    match = _run(canonical, external, "--json")
    assert match.returncode == 0, match.stdout + match.stderr
    match_result = json.loads(match.stdout)
    assert match_result["status"] == "in-sync"
    assert match_result["external_head"] == head
    assert match_result["provenance_head_full"] == head
    assert match_result["head_status"] == "match"

    # Same trees, PROVENANCE records a different HEAD -> drift (exit 1).
    (canonical / "PROVENANCE.md").write_text(
        _provenance_text(_FILES, head_full="0" * 40, head_short="0000000"),
        encoding="utf-8",
    )
    mismatch = _run(canonical, external, "--json")
    assert mismatch.returncode == 1, mismatch.stdout + mismatch.stderr
    mismatch_result = json.loads(mismatch.stdout)
    assert mismatch_result["status"] == "drift"
    assert mismatch_result["head_status"] == "mismatch"
    assert any(p["kind"] == "head-mismatch" for p in mismatch_result["problems"])
