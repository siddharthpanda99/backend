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

    @app.get("/plain")
    def plain():
        raise HTTPException(status_code=404, detail="plain")

    return TestClient(app)


def _legacy_body(body: dict) -> dict:
    """Drop the development-only stack_trace key (P2-2) if present."""
    return {k: v for k, v in body.items() if k != "stack_trace"}


def test_dict_detail_is_preserved_verbatim(client):
    """Dict detail survives intact; message comes from detail['error']."""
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
    """No 'error' key -> message=str(detail) (legacy fallback), detail kept."""
    detail = {"errors": ["a", "b"]}
    response = client.get("/dict-no-error")
    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "HTTP_422"
    assert body["message"] == str(detail)
    assert body["detail"] == detail


def test_string_detail_keeps_legacy_shape_exactly(client):
    """Non-dict details are byte-identical to the pre-fix rendering."""
    response = client.get("/plain")
    assert response.status_code == 404
    assert _legacy_body(response.json()) == {
        "error": "HTTP_404",
        "message": "plain",
        "module": "Plain",
        "detail": None,
    }


def test_success_route_is_unaffected(client):
    response = client.get("/ok")
    assert response.status_code == 200
    assert response.json() == {"ok": True}
