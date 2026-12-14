"""TF-67g F2 — the global HTTP exception handler must not mangle dict details.

## Why this file exists

``app.core.exceptions.http_exception_handler`` (registered in
``app/main.py`` for ``StarletteHTTPException``) used to render every
``HTTPException`` as ``message=str(exc.detail), detail=None``. For the
structured dict details raised across the codebase — canonically
terraforge's ``_http_error`` raising
``HTTPException(detail={"error": exc.message, "details": exc.details})``
— the live envelope was::

    {"error": "HTTP_400", "message": "{'error': ...} repr", "detail": null}

while a bare ``TestClient`` app (Starlette's default handler) showed
``{"detail": {"error": ..., "details": {...}}}``. Tests asserted the
default-handler shape; live clients got a repr string and ``null``.

The fix preserves a dict ``exc.detail`` verbatim as the envelope's
``detail``, derives ``message`` from ``detail["error"]`` (falling back
to ``str(detail)``), and passes ``exc.headers`` through. Non-dict details
keep the legacy rendering byte-identically (pinned below).

TF-67g F2b (residuals, intentional changes — pins updated deliberately):

1. Headers pass through on the NON-dict path too. Before F2b a
   string-detail 401 with ``WWW-Authenticate`` silently dropped the
   header; after F2b the header reaches the response. Body bytes are
   unchanged (``message=str(detail), detail=None``) — only the header
   may now appear where it was previously dropped.
2. Dict ``message`` fallback: ``message`` derivation is now
   ``detail.get("error") or detail.get("message") or str(detail)``.
   Before F2b a dict like audio's ``{"message": "lyrics rejected",
   ...}`` rendered ``message`` as the ``str(detail)`` repr; after F2b
   it extracts ``detail["message"]``. Detail itself is still preserved
   verbatim, and ``{"errors": [...]}`` dicts (decision routes,
   agentic_os) still fall back to ``str(detail)`` since they carry
   neither key. Envelope top-level keys are unchanged in all paths.

Registration mirrors ``app/main.py``::

    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
"""

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import http_exception_handler

DICT_DETAIL = {"error": "project nope not found", "details": {"project_id": "nope"}}


@pytest.fixture()
def client():
    app = FastAPI()
    # Same registration as app/main.py (_setup_exception_handlers).
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)

    @app.get("/ok")
    def ok():
        return {"ok": True}

    @app.get("/dict-error")
    def dict_error():
        # The terraforge _http_error shape: dict detail + custom header.
        raise HTTPException(
            status_code=404, detail=dict(DICT_DETAIL), headers={"Retry-After": "5"}
        )

    @app.get("/dict-auth")
    def dict_auth():
        raise HTTPException(
            status_code=401,
            detail={"error": "unauthorized", "details": {"reason": "token expired"}},
            headers={"WWW-Authenticate": "Bearer"},
        )

    @app.get("/dict-no-error")
    def dict_no_error():
        raise HTTPException(status_code=422, detail={"errors": ["a", "b"]})

    @app.get("/dict-message")
    def dict_message():
        # The audio music.py shape: {"message": ..., **lint} — no "error".
        raise HTTPException(
            status_code=400,
            detail={"message": "lyrics rejected", "hint": "too long"},
        )

    @app.get("/plain")
    def plain():
        raise HTTPException(status_code=404, detail="plain")

    @app.get("/plain-auth")
    def plain_auth():
        # String detail + header: F2b must pass the header through
        # while keeping the legacy body byte-identically.
        raise HTTPException(
            status_code=401,
            detail="token expired",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return TestClient(app)


def _legacy_body(body: dict) -> dict:
    """Drop the development-only stack_trace key (P2-2) if present."""
    return {k: v for k, v in body.items() if k != "stack_trace"}


def test_dict_detail_is_preserved_verbatim(client):
    """Dict detail survives intact; message comes from detail['error'].

    F2/F2b regression pin: the error-key path is unchanged by F2b.
    """
    response = client.get("/dict-error")
    assert response.status_code == 404
    body = response.json()
    assert _legacy_body(body) == {
        "error": "HTTP_404",
        "message": "project nope not found",
        "module": "Dict-error",
        "detail": DICT_DETAIL,
    }
    # The shape terraforge route tests assert against the default handler:
    assert body["detail"]["details"]["project_id"] == "nope"
    assert body["detail"]["error"] == "project nope not found"


def test_dict_detail_headers_are_passed_through(client):
    """Retry-After / WWW-Authenticate on the exception reach the response."""
    retry = client.get("/dict-error")
    assert retry.headers.get("retry-after") == "5"

    auth = client.get("/dict-auth")
    assert auth.status_code == 401
    assert auth.headers.get("www-authenticate") == "Bearer"
    body = auth.json()
    assert body["message"] == "unauthorized"
    assert body["detail"] == {
        "error": "unauthorized",
        "details": {"reason": "token expired"},
    }


def test_dict_detail_without_error_key_falls_back_to_str(client):
    """No 'error'/'message' key -> message=str(detail) (legacy fallback).

    F2b pin (unchanged behavior, documented deliberately): the decision
    routes' ``{"errors": [...]}`` shape has neither key, so the fallback
    chain error -> message -> str(detail) lands on str(detail) exactly
    as before F2b, with the dict detail preserved verbatim.
    """
    detail = {"errors": ["a", "b"]}
    response = client.get("/dict-no-error")
    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "HTTP_422"
    assert body["message"] == str(detail)
    assert body["detail"] == detail
    # Envelope top-level keys unchanged by F2b.
    assert set(_legacy_body(body)) == {"error", "message", "module", "detail"}


def test_dict_detail_message_key_is_extracted(client):
    """F2b: dict without 'error' but with 'message' -> message extracted.

    Intentional change from F2 (pin updated deliberately): before F2b
    this rendered ``message=str(detail)`` (a repr); now it extracts
    ``detail["message"]``. The dict detail is still preserved verbatim.
    """
    response = client.get("/dict-message")
    assert response.status_code == 400
    body = response.json()
    assert body["error"] == "HTTP_400"
    assert body["message"] == "lyrics rejected"
    assert body["detail"] == {"message": "lyrics rejected", "hint": "too long"}
    assert set(_legacy_body(body)) == {"error", "message", "module", "detail"}


def test_string_detail_keeps_legacy_shape_exactly(client):
    """Non-dict details are byte-identical to the pre-fix rendering.

    (No headers are set on this route, so F2b's header pass-through
    cannot change this pin — body unchanged.)
    """
    response = client.get("/plain")
    assert response.status_code == 404
    assert _legacy_body(response.json()) == {
        "error": "HTTP_404",
        "message": "plain",
        "module": "Plain",
        "detail": None,
    }


def test_string_detail_headers_pass_through_body_unchanged(client):
    """F2b: string-detail 401 header now reaches the response.

    Intentional change (pin added deliberately): before F2b the
    ``WWW-Authenticate`` header was silently dropped on the non-dict
    path. The body stays byte-identical legacy (message=str(detail),
    detail=None) — only the header may now appear.
    """
    response = client.get("/plain-auth")
    assert response.status_code == 401
    assert response.headers.get("www-authenticate") == "Bearer"
    assert _legacy_body(response.json()) == {
        "error": "HTTP_401",
        "message": "token expired",
        "module": "Plain-auth",
        "detail": None,
    }


def test_success_route_is_unaffected(client):
    response = client.get("/ok")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
