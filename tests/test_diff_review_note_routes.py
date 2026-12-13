"""Route tests for reduced no-schema DiffReviewNotes Wave 3 transport."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from common_lib.modules.common.feature_flags import (
    FeatureFlagStore,
    get_registered_flags,
)
from common_lib.modules.orchestration.review_framework.open_code_review import nodes
from common_lib.modules.orchestration.review_framework.open_code_review.feature_flags import (
    DIFF_REVIEW_NOTES_FLAG,
)
from common_lib.modules.orchestration.review_framework.open_code_review.models import (
    CodeReviewFinding,
    CodeReviewSession,
    FindingSeverity,
)
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlmodel import Session, SQLModel, create_engine, select

from app.modules.open_code_review.routes import diff_notes_routes
from app.modules.open_code_review.routes.router import router

_TABLES = [CodeReviewSession.__table__, CodeReviewFinding.__table__]

BASE_NOTE: dict[str, object] = {
    "id": "note-1",
    "worktree_id": "session-1",
    "file_path": "src/app.py",
    "line_number": 3,
    "start_line": 1,
    "body": "Please adjust this.",
    "created_at": 1_700_000_000_000,
    "side": "modified",
    "source": "diff",
}


def note(**overrides: object) -> dict[str, object]:
    value = copy.deepcopy(BASE_NOTE)
    value.update(overrides)
    return value


@pytest.fixture()
def session(tmp_path: Path) -> Iterator[Session]:
    engine = create_engine(f"sqlite:///{tmp_path / 'diff_notes_routes.db'}")
    SQLModel.metadata.create_all(engine, tables=_TABLES)
    with Session(engine) as db:
        yield db


@pytest.fixture()
def client(session: Session) -> Iterator[TestClient]:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/code-review")
    app.dependency_overrides[diff_notes_routes.get_db_session] = lambda: session
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture()
def flag_on(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FeatureFlagStore()
    monkeypatch.setitem(store._overrides, DIFF_REVIEW_NOTES_FLAG, True)
    monkeypatch.setitem(store._file_cache, DIFF_REVIEW_NOTES_FLAG, True)


@pytest.fixture()
def flag_off(monkeypatch: pytest.MonkeyPatch) -> None:
    store = FeatureFlagStore()
    monkeypatch.setitem(store._overrides, DIFF_REVIEW_NOTES_FLAG, False)
    monkeypatch.setitem(store._file_cache, DIFF_REVIEW_NOTES_FLAG, False)


def seed_findings(session: Session) -> None:
    session.add(
        CodeReviewSession(
            id="session-1",
            repo_url="https://github.com/acme/widgets",
            repo_name="acme/widgets",
            branch="main",
            commit_sha="abc123",
            trigger_type="manual",
        )
    )
    session.add(
        CodeReviewSession(
            id="session-2",
            repo_url="https://github.com/acme/other",
            repo_name="acme/other",
            branch="main",
            commit_sha="def456",
            trigger_type="manual",
        )
    )
    session.add(
        CodeReviewFinding(
            id="finding-high",
            session_id="session-1",
            file_path="src/app.py",
            start_line=3,
            end_line=4,
            severity=FindingSeverity.HIGH.value,
            rule_id="sec-1",
            rule_name="Security",
            message="Validate input.",
            created_at=datetime(2026, 1, 1, 12, 0, 0, tzinfo=UTC),
        )
    )
    session.add(
        CodeReviewFinding(
            id="finding-low",
            session_id="session-1",
            file_path="src/other.py",
            start_line=1,
            severity=FindingSeverity.LOW.value,
            rule_id="style-1",
            rule_name="Style",
            message="Format.",
        )
    )
    session.add(
        CodeReviewFinding(
            id="finding-other-session",
            session_id="session-2",
            file_path="src/app.py",
            start_line=1,
            severity=FindingSeverity.HIGH.value,
            rule_id="sec-1",
            rule_name="Security",
            message="Other session.",
        )
    )
    session.commit()


def test_served_diff_notes_paths_and_only_specified_routes(client: TestClient) -> None:
    schema = client.app.openapi()  # type: ignore[attr-defined]
    diff_paths = {
        path: operations
        for path, operations in schema["paths"].items()
        if path.startswith("/api/v1/code-review/diff-notes")
    }

    assert set(diff_paths) == {
        "/api/v1/code-review/diff-notes",
        "/api/v1/code-review/diff-notes/format",
        "/api/v1/code-review/diff-notes/merge",
        "/api/v1/code-review/diff-notes/prepare",
    }
    assert set(diff_paths["/api/v1/code-review/diff-notes"]) == {"get"}
    assert set(diff_paths["/api/v1/code-review/diff-notes/format"]) == {"post"}
    assert set(diff_paths["/api/v1/code-review/diff-notes/merge"]) == {"post"}
    assert set(diff_paths["/api/v1/code-review/diff-notes/prepare"]) == {"post"}
    assert all("send" not in path for path in diff_paths)
    assert all("sent" not in path for path in diff_paths)
    assert all("resolve" not in path for path in diff_paths)
    assert all(
        "review" not in path.removeprefix("/api/v1/code-review/diff-notes")
        for path in diff_paths
    )


def test_router_mounts_diff_notes_prefix_and_preserves_code_review_mount() -> None:
    app = FastAPI()
    app.include_router(router, prefix="/api/v1/code-review")
    paths = app.openapi()["paths"]
    assert "/api/v1/code-review/diff-notes" in paths
    assert "/api/v1/code-review/diff-notes/format" in paths
    assert "/api/v1/code-review/sessions" in paths


def test_diff_review_notes_feature_flag_registered_off() -> None:
    registered = get_registered_flags()
    assert registered[DIFF_REVIEW_NOTES_FLAG] is False
    assert DIFF_REVIEW_NOTES_FLAG == "open_code_review.diff_notes.enabled"


def test_get_findings_returns_current_code_review_finding_list(
    client: TestClient,
    session: Session,
    flag_on: None,
) -> None:
    seed_findings(session)
    response = client.get(
        "/api/v1/code-review/diff-notes",
        params={"session_id": "session-1"},
    )

    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 2
    assert payload["page"] == 1
    assert payload["page_size"] == 50
    assert payload["total_pages"] == 1
    item = next(item for item in payload["items"] if item["id"] == "finding-high")
    assert item["session_id"] == "session-1"
    assert item["file_path"] == "src/app.py"
    assert item["start_line"] == 3
    assert item["end_line"] == 4
    assert item["severity"] == "high"
    assert item["rule_id"] == "sec-1"
    assert item["message"] == "Validate input."
    assert "sent_at" not in item
    assert "line_number" not in item
    assert "worktree_id" not in item
    assert "body" not in item


def test_get_findings_filters_severity_file_path_rule_and_pagination(
    client: TestClient,
    session: Session,
    flag_on: None,
) -> None:
    seed_findings(session)
    response = client.get(
        "/api/v1/code-review/diff-notes",
        params={
            "session_id": "session-1",
            "severity": "high",
            "file_path": "app",
            "rule_id": "sec-1",
            "page": 1,
            "page_size": 1,
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["total"] == 1
    assert payload["page_size"] == 1
    assert [item["id"] for item in payload["items"]] == ["finding-high"]

    second_page = client.get(
        "/api/v1/code-review/diff-notes",
        params={"session_id": "session-1", "page": 1, "page_size": 1},
    ).json()
    assert second_page["total"] == 2
    assert len(second_page["items"]) == 1
    assert second_page["total_pages"] == 2


def test_get_findings_query_validation_and_filters_do_not_invent_order(
    client: TestClient,
    flag_on: None,
) -> None:
    base = "/api/v1/code-review/diff-notes"
    assert client.get(base).status_code == 422
    assert (
        client.get(base, params={"session_id": "session-1", "page": 0}).status_code
        == 422
    )
    assert (
        client.get(
            base, params={"session_id": "session-1", "page_size": 501}
        ).status_code
        == 422
    )
    assert (
        client.get(base, params={"session_id": "session-1", "page_size": 0}).status_code
        == 422
    )
    assert (
        client.get(
            base, params={"session_id": "session-1", "severity": "Scope:diff"}
        ).status_code
        == 422
    )
    assert (
        client.get(base, params={"session_id": "session-1", "page": "nope"}).status_code
        == 422
    )


def test_format_route_formats_diff_review_notes(
    client: TestClient,
    flag_on: None,
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/format",
        json={"comments": [note()]},
    )

    assert response.status_code == 200
    formatted = response.json()["formatted"]
    assert "File: src/app.py" in formatted
    assert "Lines: 1-3" in formatted
    assert 'User comment: "Please adjust this."' in formatted
    assert "Session:" not in formatted
    assert "Severity:" not in formatted
    assert "Scope:diff" not in formatted


def test_format_route_whole_file_scope_and_quote_safe_body(
    client: TestClient,
    flag_on: None,
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/format",
        json={
            "comments": [
                note(
                    id="note-file",
                    line_number=0,
                    start_line=None,
                    body='Say "hello"\nnext line',
                )
            ]
        },
    )
    assert response.status_code == 200
    formatted = response.json()["formatted"]
    assert "Scope: file" in formatted
    assert 'Say \\"hello\\"\\nnext line' in formatted


def test_format_route_matches_unified_diff_review_node(
    client: TestClient,
    flag_on: None,
) -> None:
    comments = [note(), note(id="note-2", file_path="README.md", source="markdown")]
    response = client.post(
        "/api/v1/code-review/diff-notes/format",
        json={"comments": comments},
    )
    direct = nodes.format_diff_review_notes(comments)
    assert response.status_code == 200
    assert response.json() == direct


@pytest.mark.parametrize(
    "overrides",
    [
        {"source": "Scope:diff"},
        {"source": "scope"},
        {"line_number": -1},
        {"line_number": 1, "start_line": 0},
        {"line_number": 1, "start_line": 2},
        {"side": "Scope:diff"},
        {"unknown_field": "nope"},
    ],
)
def test_format_route_rejects_invalid_diff_review_note_shape(
    client: TestClient,
    flag_on: None,
    overrides: dict[str, object],
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/format",
        json={"comments": [note(**overrides)]},
    )
    assert response.status_code == 422
    assert response.json()["detail"]


def test_format_route_rejects_missing_or_wrong_shape_inputs(
    client: TestClient,
    flag_on: None,
) -> None:
    base = "/api/v1/code-review/diff-notes/format"
    assert client.post(base, json={}).status_code == 422
    assert client.post(base, json={"comments": {}}).status_code == 422
    assert client.post(base, json={"comments": ["nope"]}).status_code == 422
    assert client.post(base, json={"comments": []}).status_code == 200


def test_merge_route_merges_three_way_note_mutation(
    client: TestClient,
    flag_on: None,
) -> None:
    original = note(id="note-1", body="Original.")
    concurrent = note(id="note-1", body="Concurrent.", updated_at=1_700_000_000_100)
    requested = note(id="note-1", body="Requested.")
    addition = note(id="note-2", file_path="src/new.py", body="Added.")

    response = client.post(
        "/api/v1/code-review/diff-notes/merge",
        json={
            "base": [original],
            "current": [concurrent],
            "requested": [requested, addition],
        },
    )

    assert response.status_code == 200
    merged = response.json()["merged"]
    assert [item["id"] for item in merged] == ["note-1", "note-2"]
    note1 = next(item for item in merged if item["id"] == "note-1")
    assert note1["body"] == "Requested."
    assert note1["body"] != concurrent["body"]
    assert note1["worktree_id"] == "session-1"


def test_merge_route_preserves_concurrent_current_when_requested_matches_base(
    client: TestClient,
    flag_on: None,
) -> None:
    base = [note()]
    current = [note(body="Concurrent.")]
    response = client.post(
        "/api/v1/code-review/diff-notes/merge",
        json={"base": base, "current": current, "requested": base},
    )
    assert response.status_code == 200
    merged = response.json()["merged"]
    assert len(merged) == 1
    assert merged[0]["body"] == "Concurrent."


@pytest.mark.parametrize(
    "payload",
    [
        {},
        {"current": [], "requested": []},
        {"base": [], "requested": []},
        {"base": [], "current": []},
        {"base": {}, "current": [], "requested": []},
        {"base": [], "current": {}, "requested": []},
        {"base": [], "current": [], "requested": {}},
    ],
)
def test_merge_route_required_keys_and_shapes(
    client: TestClient,
    flag_on: None,
    payload: dict[str, object],
) -> None:
    response = client.post("/api/v1/code-review/diff-notes/merge", json=payload)
    assert response.status_code == 422


def test_merge_route_rejects_invalid_note_in_any_bucket(
    client: TestClient,
    flag_on: None,
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/merge",
        json={
            "base": [note(source="Scope:diff")],
            "current": [],
            "requested": [],
        },
    )
    assert response.status_code == 422


def test_prepare_route_builds_prompt_with_instructions_acceptance_and_current_diff(
    client: TestClient,
    flag_on: None,
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/prepare",
        json={
            "comments": [note()],
            "instructions": "Review carefully.",
            "acceptance": ["Tests pass.", "No regressions."],
            "current_diff": "diff --git a/src/app.py b/src/app.py",
        },
    )

    assert response.status_code == 200
    prompt = response.json()["prompt"]
    assert "Instructions:\nReview carefully." in prompt
    assert "Review comments:\nFile: src/app.py" in prompt
    assert 'User comment: "Please adjust this."' in prompt
    assert "Acceptance criteria:\n- Tests pass.\n- No regressions." in prompt
    assert "Current diff:\ndiff --git a/src/app.py b/src/app.py" in prompt


def test_prepare_route_defaults_and_output_can_seed_chat_or_agent(
    client: TestClient,
    flag_on: None,
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/prepare",
        json={"comments": [note()]},
    )
    assert response.status_code == 200
    prompt = response.json()["prompt"]
    assert prompt.startswith("Review comments:\n")
    assert "Instructions:" not in prompt
    assert "Acceptance criteria:" not in prompt
    assert "Current diff:" not in prompt


@pytest.mark.parametrize(
    "overrides",
    [
        {"instructions": None},
        {"instructions": 1},
        {"acceptance": "Tests pass."},
        {"acceptance": ["Tests pass.", 1]},
        {"current_diff": None},
        {"current_diff": False},
    ],
)
def test_prepare_route_rejects_invalid_optional_field_types(
    client: TestClient,
    flag_on: None,
    overrides: dict[str, object],
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/prepare",
        json={"comments": [note()], **overrides},
    )
    assert response.status_code == 422


def test_prepare_route_rejects_invalid_comments(
    client: TestClient, flag_on: None
) -> None:
    response = client.post(
        "/api/v1/code-review/diff-notes/prepare",
        json={"comments": [note(source="Scope:diff")]},
    )
    assert response.status_code == 422


def test_all_routes_flag_off_return_503_and_do_no_work(
    client: TestClient,
    session: Session,
    flag_off: None,
) -> None:
    seed_findings(session)
    invalid = {"comments": [note(source="Scope:diff")], "base": None}

    responses = [
        client.get(
            "/api/v1/code-review/diff-notes", params={"session_id": "session-1"}
        ),
        client.post("/api/v1/code-review/diff-notes/format", json=invalid),
        client.post("/api/v1/code-review/diff-notes/merge", json=invalid),
        client.post("/api/v1/code-review/diff-notes/prepare", json=invalid),
    ]

    assert [response.status_code for response in responses] == [503, 503, 503, 503]
    assert all("disabled" in str(response.json()["detail"]) for response in responses)
    assert len(session.exec(select(CodeReviewFinding)).all()) == 3


def test_underlying_nodes_still_fail_closed_when_route_check_is_bypassed(
    flag_off: None,
) -> None:
    with pytest.raises(nodes.DiffReviewNotesDisabledError):
        nodes.format_diff_review_notes([note(source="Scope:diff")])  # type: ignore[arg-type]


def test_no_new_diff_review_note_persistence_tables(session: Session) -> None:
    names = {table.name for table in SQLModel.metadata.tables.values()}
    assert names
    # The scoped test itself creates only the existing tables; no DiffReviewNote table.
    assert not any(name.startswith("diff_review_note") for name in names)
