"""DiffReviewNotes routes (Wave 3 reduced no-schema transport)."""

from __future__ import annotations

import logging
from typing import Annotated, NoReturn

from common_lib.modules.integration.adapters.database_adapter import get_db_port
from common_lib.modules.integration.core.tracing import traced
from common_lib.modules.orchestration.review_framework.open_code_review.feature_flags import (
    DIFF_REVIEW_NOTES_FLAG,
    diff_review_notes_enabled,
)
from common_lib.modules.orchestration.review_framework.open_code_review.models import (
    FindingSeverity,
)
from common_lib.modules.orchestration.review_framework.open_code_review.nodes import (
    DiffReviewNotesDisabledError,
)
from common_lib.modules.orchestration.review_framework.open_code_review.nodes import (
    format_diff_review_notes as format_diff_review_notes_node,
)
from common_lib.modules.orchestration.review_framework.open_code_review.nodes import (
    merge_diff_review_note_mutation as merge_diff_review_note_mutation_node,
)
from common_lib.modules.orchestration.review_framework.open_code_review.nodes import (
    prepare_diff_review_prompt as prepare_diff_review_prompt_node,
)
from common_lib.modules.orchestration.review_framework.open_code_review.review_notes import (
    DiffReviewNoteValidationError,
)
from common_lib.modules.orchestration.review_framework.open_code_review.schemas import (
    CodeReviewFindingList,
)
from common_lib.modules.orchestration.review_framework.open_code_review.service import (
    get_open_code_review_service,
)
from fastapi import APIRouter, Depends, HTTPException, Query
from sqlmodel import Session

logger = logging.getLogger(__name__)

router = APIRouter()


def get_db_session() -> Session:
    """Get database session via integration port."""

    engine = get_db_port().get_engine()
    return Session(engine)


def _check_diff_notes() -> None:
    """Fail closed unless ``open_code_review.diff_notes.enabled`` is on."""

    if not diff_review_notes_enabled():
        _raise_disabled()


def _raise_disabled(exc: DiffReviewNotesDisabledError | None = None) -> NoReturn:
    error = HTTPException(
        status_code=503,
        detail=(f"DiffReviewNotes feature flag {DIFF_REVIEW_NOTES_FLAG!r} is disabled"),
    )
    raise error from exc


def _unprocessable(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


def _payload_list(payload: dict[str, object], key: str) -> list[dict[str, object]]:
    if key not in payload:
        raise DiffReviewNoteValidationError(f"{key} is required")
    value = payload[key]
    if not isinstance(value, list):
        raise DiffReviewNoteValidationError(f"{key} must be a list")

    result: list[dict[str, object]] = []
    for index, item in enumerate(value):
        if not isinstance(item, dict):
            raise DiffReviewNoteValidationError(f"{key}[{index}] must be an object")
        checked_item: dict[str, object] = {}
        for item_key, item_value in item.items():
            if not isinstance(item_key, str):
                raise DiffReviewNoteValidationError(
                    f"{key}[{index}] keys must be strings"
                )
            checked_item[item_key] = item_value
        result.append(checked_item)
    return result


def _payload_str(
    payload: dict[str, object],
    key: str,
    *,
    default: str = "",
    required: bool = False,
) -> str:
    if key not in payload:
        if required:
            raise DiffReviewNoteValidationError(f"{key} is required")
        return default
    value = payload[key]
    if not isinstance(value, str):
        raise DiffReviewNoteValidationError(f"{key} must be a string")
    return value


def _payload_acceptance(payload: dict[str, object]) -> list[str] | None:
    if "acceptance" not in payload or payload["acceptance"] is None:
        return None
    value = payload["acceptance"]
    if not isinstance(value, list):
        raise DiffReviewNoteValidationError("acceptance must be a list")

    result: list[str] = []
    for index, item in enumerate(value):
        if not isinstance(item, str):
            raise DiffReviewNoteValidationError(f"acceptance[{index}] must be a string")
        result.append(item)
    return result


@router.get("", response_model=CodeReviewFindingList, summary="List diff review notes")
@traced
def list_diff_review_notes(
    session_id: Annotated[str, Query(description="Code review session id")],
    db: Annotated[Session, Depends(get_db_session)],
    severity: Annotated[
        FindingSeverity | None, Query(description="Filter by finding severity")
    ] = None,
    file_path: Annotated[str | None, Query(description="Filter by file path")] = None,
    rule_id: Annotated[str | None, Query(description="Filter by rule id")] = None,
    page: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(ge=1, le=500)] = 50,
) -> CodeReviewFindingList:
    """Return current CodeReviewFindings for a session with filters."""

    _check_diff_notes()
    event = "diff_notes.list"
    logger.info("%s.started", event, extra={"session_id": session_id})
    try:
        service = get_open_code_review_service(db)
        result = service.get_findings(
            session_id=session_id,
            severity=severity,
            file_path=file_path,
            rule_id=rule_id,
            page=page,
            page_size=page_size,
        )
        checked = CodeReviewFindingList.model_validate(result)
    except DiffReviewNotesDisabledError as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        _raise_disabled(exc)
    except (DiffReviewNoteValidationError, ValueError, TypeError, KeyError) as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        raise _unprocessable(exc) from exc

    logger.info("%s.completed", event, extra={"session_id": session_id})
    return checked


@router.post("/format", summary="Format diff review notes")
@traced
def format_diff_review_notes_route(payload: dict[str, object]) -> dict[str, str]:
    """Format canonical DiffReviewNote dictionaries without sending them."""

    _check_diff_notes()
    event = "diff_notes.format"
    logger.info("%s.started", event)
    try:
        comments = _payload_list(payload, "comments")
        result = format_diff_review_notes_node(comments=comments)
        formatted = result["formatted"]
        if not isinstance(formatted, str):
            raise TypeError("format_diff_review_notes returned a non-string result")
    except DiffReviewNotesDisabledError as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        _raise_disabled(exc)
    except (DiffReviewNoteValidationError, ValueError, TypeError, KeyError) as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        raise _unprocessable(exc) from exc

    logger.info("%s.completed", event)
    return {"formatted": formatted}


@router.post("/merge", summary="Merge diff review note mutation")
@traced
def merge_diff_review_notes_route(payload: dict[str, object]) -> dict[str, object]:
    """Merge base/current/requested DiffReviewNotes with Orca conflict policy."""

    _check_diff_notes()
    event = "diff_notes.merge"
    logger.info("%s.started", event)
    try:
        base = _payload_list(payload, "base")
        current = _payload_list(payload, "current")
        requested = _payload_list(payload, "requested")
        result = merge_diff_review_note_mutation_node(
            base=base,
            current=current,
            requested=requested,
        )
        merged = result["merged"]
    except DiffReviewNotesDisabledError as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        _raise_disabled(exc)
    except (DiffReviewNoteValidationError, ValueError, TypeError, KeyError) as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        raise _unprocessable(exc) from exc

    logger.info("%s.completed", event)
    return {"merged": merged}


@router.post("/prepare", summary="Prepare diff review prompt")
@traced
def prepare_diff_review_prompt_route(payload: dict[str, object]) -> dict[str, str]:
    """Prepare a prompt from DiffReviewNotes without dispatching it."""

    _check_diff_notes()
    event = "diff_notes.prepare"
    logger.info("%s.started", event)
    try:
        comments = _payload_list(payload, "comments")
        instructions = _payload_str(payload, "instructions")
        acceptance = _payload_acceptance(payload)
        current_diff = _payload_str(payload, "current_diff")
        result = prepare_diff_review_prompt_node(
            comments=comments,
            instructions=instructions,
            acceptance=acceptance,
            current_diff=current_diff,
        )
        prompt = result["prompt"]
        if not isinstance(prompt, str):
            raise TypeError("prepare_diff_review_prompt returned a non-string result")
    except DiffReviewNotesDisabledError as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        _raise_disabled(exc)
    except (DiffReviewNoteValidationError, ValueError, TypeError, KeyError) as exc:
        logger.error("%s.failed", event, extra={"error_class": type(exc).__name__})
        raise _unprocessable(exc) from exc

    logger.info("%s.completed", event)
    return {"prompt": prompt}
