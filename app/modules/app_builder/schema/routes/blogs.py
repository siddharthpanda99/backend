"""
App Ecosystem — Blogs & Articles Routes

/api/v1/blogs — CRUD, publish, comments, likes.

Thin transport layer (Rule 07): parse -> call one SchemaService method ->
shape. All queries/logic live in common_lib SchemaService.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.schema import (
    SchemaService,
    BlogPostCreate,
    BlogPostUpdate,
    BlogPostResponse,
    BlogPostListResponse,
    BlogCommentCreate,
    BlogCommentResponse,
    APIResponse,
)
from common_lib.modules.exceptions import NotFoundError
from app.modules.app_builder.schema.routes.ecosystem_utils import (
    resolve_actor_user_id,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["App Blogs"])
service = SchemaService()


# ─── Blog Posts CRUD ────────────────────────────────────────────


@router.get("/apps/{app_id}/blogs", response_model=BlogPostListResponse)
async def list_blogs(
    app_id: str,
    category: Optional[str] = None,
    status: Optional[str] = Query(None, pattern=r"^(draft|published)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_session),
):
    items, total = service.list_blog_posts_paginated(
        db, app_id, category=category, status=status, offset=offset, limit=limit
    )
    return BlogPostListResponse(
        items=[BlogPostResponse.model_validate(i) for i in items],
        total=total,
    )


@router.post("/apps/{app_id}/blogs", response_model=BlogPostResponse, status_code=201)
async def create_blog(
    app_id: str,
    data: BlogPostCreate,
    request: Request,
    db: Session = Depends(get_session),
):
    author_id = resolve_actor_user_id(request)
    record = service.create_blog_post(db, app_id, author_id, data)
    return BlogPostResponse.model_validate(record)


@router.get("/blogs/{slug}", response_model=BlogPostResponse)
async def get_blog(slug: str, db: Session = Depends(get_session)):
    try:
        post = service.get_blog_post_by_slug(db, slug)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return BlogPostResponse.model_validate(post)


@router.put("/blogs/{blog_id}", response_model=BlogPostResponse)
async def update_blog(
    blog_id: str, data: BlogPostUpdate, db: Session = Depends(get_session)
):
    try:
        post = service.update_blog_post(db, blog_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return BlogPostResponse.model_validate(post)


@router.delete("/blogs/{blog_id}", response_model=APIResponse)
async def delete_blog(blog_id: str, db: Session = Depends(get_session)):
    try:
        service.delete_blog_post(db, blog_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Blog post deleted")


@router.post("/blogs/{blog_id}/publish", response_model=BlogPostResponse)
async def publish_blog(blog_id: str, db: Session = Depends(get_session)):
    try:
        post = service.publish_blog_post(db, blog_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return BlogPostResponse.model_validate(post)


# ─── Blog Comments ──────────────────────────────────────────────


@router.get("/blogs/{blog_id}/comments", response_model=list[BlogCommentResponse])
async def list_comments(blog_id: str, db: Session = Depends(get_session)):
    items = service.list_blog_comments(db, blog_id)
    return [BlogCommentResponse.model_validate(c) for c in items]


@router.post(
    "/blogs/{blog_id}/comments", response_model=BlogCommentResponse, status_code=201
)
async def create_comment(
    blog_id: str,
    data: BlogCommentCreate,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        record = service.create_blog_comment(
            db, blog_id, resolve_actor_user_id(request), data
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return BlogCommentResponse.model_validate(record)


@router.delete("/blog-comments/{comment_id}", response_model=APIResponse)
async def delete_comment(comment_id: str, db: Session = Depends(get_session)):
    try:
        service.delete_blog_comment(db, comment_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Comment deleted")


@router.post("/blogs/{blog_id}/like")
async def toggle_like(
    blog_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        return service.toggle_blog_like(db, blog_id, resolve_actor_user_id(request))
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
