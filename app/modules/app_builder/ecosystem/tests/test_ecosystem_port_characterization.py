"""Batch 4 characterization tests for the schema->ecosystem route port.

Phase A (before port): mounts the CURRENT schema routers and exercises the
schema-eco endpoints, asserting status codes + response shape keys.
Phase B (after port): ``BASE`` switches to the canonical ecosystem mount
and the same endpoint flows are re-asserted (superset-tolerant shape
checks where the canonical envelope differs, documented per group).

Run with:  pytest app/modules/app_builder/ecosystem/tests/test_ecosystem_port_characterization.py
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.pool import StaticPool
from sqlmodel import Session, SQLModel, create_engine

from common_lib.modules.data_storage.database.connection import get_session

# Batch 4 Phase A: schema mount. Phase B switches this to /api/v1/ecosystem.
BASE = "/api/v1/ecosystem"

_engine = create_engine(
    "sqlite:///:memory:",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)


def _session_factory():
    with Session(_engine) as session:
        yield session


@pytest.fixture(scope="module")
def char_client():
    # Importing the ecosystem router registers all canonical + eco_* models.
    from app.modules.app_builder.ecosystem.routes import router as schema_router

    for table in SQLModel.metadata.tables.values():
        table.schema = None
    SQLModel.metadata.create_all(_engine)
    app = FastAPI()
    app.state.authz = SimpleNamespace(subject_id="characterizer-1")
    app.include_router(schema_router, prefix=BASE)
    app.dependency_overrides[get_session] = _session_factory
    with TestClient(app) as client:
        yield client


def _data(resp):
    """Unwrap canonical APIResponse envelope when present."""
    payload = resp.json()
    if isinstance(payload, dict) and "data" in payload and payload.get("data") is not None:
        return payload["data"]
    return payload


# ── Marketplace + categories ────────────────────────────────────────


def test_marketplace_flow(char_client):
    c = char_client
    r = c.post(
        f"{BASE}/marketplace/categories",
        json={"name": "Tools", "slug": "tools", "sort_order": 1},
    )
    assert r.status_code == 201, r.text
    cat = r.json()
    assert cat["slug"] == "tools" and cat["name"] == "Tools"
    cat_id = cat["id"]

    r = c.post(
        f"{BASE}/marketplace/categories", json={"name": "Tools", "slug": "tools"}
    )
    assert r.status_code == 409

    r = c.post(
        f"{BASE}/marketplace/apps",
        json={
            "app_id": "char-app-1",
            "name": "Char App",
            "slug": "char_app",
            "description": "characterization app",
            "short_description": "short",
            "developer_id": "dev-1",
            "category_id": cat_id,
            "platforms": ["web"],
            "tags": ["char"],
        },
    )
    assert r.status_code == 201, r.text
    listing = r.json()
    assert listing["slug"] == "char_app"
    assert listing["app_id"] == "char-app-1"
    listing_id = listing["id"]

    r = c.post(
        f"{BASE}/marketplace/apps",
        json={
            "app_id": "char-app-2",
            "name": "Dup",
            "slug": "char_app",
            "description": "d",
            "short_description": "s",
            "developer_id": "dev-1",
        },
    )
    assert r.status_code == 409

    r = c.get(f"{BASE}/marketplace/apps/char_app")
    assert r.status_code == 200, r.text
    assert r.json()["view_count"] >= 1  # slug read increments views

    r = c.post(f"{BASE}/marketplace/apps/{listing_id}/install")
    assert r.status_code == 200, r.text

    r = c.get(f"{BASE}/marketplace/apps/{listing_id}/stats")
    assert r.status_code == 200
    assert set(r.json()) >= {"installs_today", "installs_month", "trending_score"}

    r = c.put(
        f"{BASE}/marketplace/apps/{listing_id}",
        json={"status": "published", "featured": True},
    )
    assert r.status_code == 200 and r.json()["status"] == "published"

    r = c.get(f"{BASE}/marketplace/featured")
    assert r.status_code == 200 and any(i["slug"] == "char_app" for i in r.json())

    r = c.get(f"{BASE}/marketplace/categories")
    assert r.status_code == 200 and any(x["slug"] == "tools" for x in r.json())


# ── Reviews (schema shape) ──────────────────────────────────────────


def test_reviews_flow(char_client):
    c = char_client
    r = c.post(
        f"{BASE}/apps/char-app-1/reviews",
        json={"rating": 5, "title": "Great", "body": "love it"},
    )
    assert r.status_code == 201, r.text
    review = _data(r)
    review_id = review["id"]
    # schema shape: user_id/body/helpful_count; canonical superset tolerated post-port
    assert review.get("body", review.get("content")) == "love it"

    r = c.get(f"{BASE}/apps/char-app-1/reviews")
    assert r.status_code == 200, r.text
    items = r.json()["items"]
    assert any(i["id"] == review_id for i in items)

    r = c.post(f"{BASE}/reviews/{review_id}/vote", json={"vote": "helpful"})
    assert r.status_code == 200, r.text

    r = c.post(f"{BASE}/reviews/{review_id}/respond", json={"response": "thanks!"})
    assert r.status_code == 200, r.text
    assert r.json().get("developer_response") == "thanks!"

    r = c.get(f"{BASE}/apps/char-app-1/reviews/stats")
    assert r.status_code == 200, r.text
    stats = _data(r)
    assert stats.get("total_reviews", stats.get("total")) == 1

    r = c.put(f"{BASE}/reviews/{review_id}", json={"rating": 4})
    assert r.status_code == 200, r.text

    r = c.delete(f"{BASE}/reviews/{review_id}")
    assert r.status_code == 200

    r = c.get(f"{BASE}/apps/char-app-1/reviews/stats")
    _s = _data(r)
    assert _s.get("total_reviews", _s.get("total")) in (0, 1)


# ── Blogs (schema shape) ────────────────────────────────────────────


def test_blogs_flow(char_client):
    c = char_client
    r = c.post(
        f"{BASE}/apps/char-app-1/blogs",
        json={"title": "Char Post", "summary": "s", "author": "characterizer-1", "content": "# hi", "category": "news"},
    )
    assert r.status_code == 201, r.text
    post = _data(r)
    blog_id = post["id"]
    slug = post["slug"]
    assert slug

    r = c.get(f"{BASE}/blogs/{slug}")
    assert r.status_code == 200, r.text

    r = c.post(f"{BASE}/blogs/{blog_id}/publish")
    assert r.status_code == 200 and r.json()["status"] == "published"

    r = c.post(f"{BASE}/blogs/{blog_id}/comments", json={"body": "nice"})
    assert r.status_code == 201, r.text
    comment_id = r.json()["id"]

    r = c.get(f"{BASE}/blogs/{blog_id}/comments")
    assert r.status_code == 200 and len(r.json()) == 1

    r = c.post(f"{BASE}/blogs/{blog_id}/like")
    assert r.status_code == 200, r.text

    r = c.delete(f"{BASE}/blog-comments/{comment_id}")
    assert r.status_code == 200


# ── Guides ──────────────────────────────────────────────────────────


def test_guides_flow(char_client):
    c = char_client
    r = c.post(
        f"{BASE}/apps/char-app-1/guides",
        json={
            "title": "Char Guide",
            "description": "how to char",
            "steps": [
                {"step_number": 1, "title": "One", "body_markdown": "first"},
                {"step_number": 2, "title": "Two", "body_markdown": "second"},
            ],
        },
    )
    assert r.status_code == 201, r.text
    guide = r.json()
    guide_id, slug = guide["id"], guide["slug"]

    r = c.get(f"{BASE}/guides/{slug}")
    assert r.status_code == 200 and len(r.json()["steps"]) == 2, r.text

    r = c.post(
        f"{BASE}/guides/{guide_id}/steps",
        json={"step_number": 3, "title": "Three", "body_markdown": "third"},
    )
    assert r.status_code == 201, r.text
    step_id = r.json()["id"]

    r = c.put(f"{BASE}/guide-steps/{step_id}", json={"title": "Three!"})
    assert r.status_code == 200 and r.json()["title"] == "Three!"

    r = c.post(
        f"{BASE}/guides/{guide_id}/complete", json={"completed_steps": [1, 2, 3]}
    )
    assert r.status_code == 200 and r.json()["is_complete"] is True, r.text

    r = c.post(f"{BASE}/guides/{guide_id}/publish")
    assert r.status_code == 200 and r.json()["status"] == "published"

    r = c.delete(f"{BASE}/guide-steps/{step_id}")
    assert r.status_code == 200


# ── Forums ──────────────────────────────────────────────────────────


def test_forums_flow(char_client):
    c = char_client
    r = c.post(
        f"{BASE}/apps/char-app-1/threads",
        json={
            "title": "Char Thread",
            "body_markdown": "question?",
            "category": "question",
        },
    )
    assert r.status_code == 201, r.text
    thread = r.json()
    thread_id, slug = thread["id"], thread["slug"]

    r = c.get(f"{BASE}/threads/{slug}")
    assert r.status_code == 200, r.text

    r = c.post(f"{BASE}/threads/{thread_id}/replies", json={"body_markdown": "answer!"})
    assert r.status_code == 201, r.text
    reply_id = r.json()["id"]

    r = c.post(f"{BASE}/thread-replies/{reply_id}/accept")
    assert r.status_code == 200 and r.json()["is_accepted_answer"] is True

    r = c.post(f"{BASE}/thread-replies/{reply_id}/vote", json={"vote": "up"})
    assert r.status_code == 200

    r = c.post(f"{BASE}/threads/{thread_id}/pin")
    assert r.status_code == 200 and r.json()["is_pinned"] is True

    r = c.post(f"{BASE}/threads/{thread_id}/lock")
    assert r.status_code == 200 and r.json()["is_locked"] is True

    r = c.post(
        f"{BASE}/threads/{thread_id}/replies", json={"body_markdown": "too late"}
    )
    assert r.status_code == 403, r.text

    r = c.delete(f"{BASE}/thread-replies/{reply_id}")
    assert r.status_code == 200


# ── Fan pages ───────────────────────────────────────────────────────


def test_fan_pages_flow(char_client):
    c = char_client
    r = c.post(f"{BASE}/apps/char-app-1/follow")
    assert r.status_code == 200, r.text

    r = c.get(f"{BASE}/apps/char-app-1/followers")
    assert r.status_code == 200 and len(r.json()) == 1

    r = c.get(f"{BASE}/apps/char-app-1/fan-page")
    assert r.status_code == 200, r.text
    data = r.json()
    assert data["follower_count"] == 1
    assert set(data) >= {"listing", "stats", "recent_reviews", "activity"}

    r = c.get(f"{BASE}/apps/char-app-1/activity")
    assert r.status_code == 200

    r = c.delete(f"{BASE}/apps/char-app-1/follow")
    assert r.status_code == 200
