"""
App Ecosystem — Blog Article CRUD Routes

/api/v1/ecosystem/apps/{app_id}/blogs — list, create, update, delete, feature
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.ecosystem.schemas import (
    BlogArticleCreate,
    BlogArticleUpdate,
    BlogCommentCreate,
    BlogCommentResponse,
    BlogPostResponse,
    BlogPostUpdate,
    PaginatedResponse,
    APIResponse,
)
from common_lib.modules.app_builder.ecosystem.models import BlogArticleRecord
from common_lib.modules.app_builder.ecosystem.blogs import EcosystemBlogService
from common_lib.modules.app_builder.ecosystem.service import EcosystemService
from common_lib.modules.exceptions import NotFoundError
from app.modules.app_builder.ecosystem.routes.actor import (
    resolve_actor_user_id,
)

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/apps/{app_id}/blogs", tags=["Ecosystem — Blog Articles"])
service = EcosystemService()


@router.get("/", response_model=PaginatedResponse)
async def list_articles(
    app_id: str,
    category: Optional[str] = Query(None),
    featured_only: bool = Query(False),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_session),
):
    """List blog articles for an app with optional filters."""
    try:
        records, total = service.list_blog_articles(
            db,
            app_id,
            category=category,
            featured_only=featured_only,
            page=page,
            page_size=page_size,
        )
        return PaginatedResponse(
            items=records,
            total=total,
            page=page,
            page_size=page_size,
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.post("/", response_model=APIResponse, status_code=201)
async def create_article(
    app_id: str, data: BlogArticleCreate, db: Session = Depends(get_session)
):
    """Create a new blog article for an app."""
    try:
        record = service.create_blog_article(db, app_id, data)
        return APIResponse(
            status="success",
            message="Article created",
            data=record.model_dump(),
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.patch("/{article_id}", response_model=APIResponse)
async def update_article(
    app_id: str,
    article_id: str,
    data: BlogArticleUpdate,
    db: Session = Depends(get_session),
):
    """Update a blog article."""
    try:
        record = service.update_blog_article(db, app_id, article_id, data)
        if not record:
            raise HTTPException(status_code=404, detail="Article not found")
        return APIResponse(
            status="success", message="Article updated", data=record.model_dump()
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.delete("/{article_id}", response_model=APIResponse)
async def delete_article(
    app_id: str, article_id: str, db: Session = Depends(get_session)
):
    """Delete a blog article."""
    try:
        success = service.delete_blog_article(db, app_id, article_id)
        if not success:
            raise HTTPException(status_code=404, detail="Article not found")
        return APIResponse(status="success", message="Article deleted")
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


# ── Batch 4: schema-stack blog ops (by slug/id, publish, comments, likes) ──
blog_by_id_router = APIRouter(tags=["Ecosystem — Blogs (ported)"])
blog_service = EcosystemBlogService()


def blog_post_response(record: BlogArticleRecord) -> BlogPostResponse:
    """BlogPostResponse DTO with canonical-default fallbacks."""
    return BlogPostResponse(
        id=record.id,
        app_id=record.app_id,
        author_id=record.author_id or record.author,
        title=record.title,
        slug=record.slug or "",
        body_markdown=record.content or "",
        body_html=record.body_html,
        cover_image=record.cover_image,
        tags=record.tags or [],
        category=record.category or "announcement",
        status=record.status or "draft",
        view_count=record.view_count or 0,
        like_count=record.like_count or record.likes or 0,
        comment_count=record.comment_count or 0,
        created_at=getattr(record, "published_at", None),
        published_at=record.published_at,
        updated_at=getattr(record, "updated_at", None),
    )


@blog_by_id_router.get("/blogs/{slug}", response_model=BlogPostResponse)
async def get_blog(slug: str, db: Session = Depends(get_session)):
    try:
        post = blog_service.get_blog_post_by_slug(db, slug)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return blog_post_response(post)


@blog_by_id_router.put("/blogs/{blog_id}", response_model=BlogPostResponse)
async def update_blog(
    blog_id: str, data: BlogPostUpdate, db: Session = Depends(get_session)
):
    try:
        post = blog_service.update_blog_post(db, blog_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return blog_post_response(post)


@blog_by_id_router.delete("/blogs/{blog_id}", response_model=APIResponse)
async def delete_blog(blog_id: str, db: Session = Depends(get_session)):
    try:
        blog_service.delete_blog_post(db, blog_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Blog post deleted")


@blog_by_id_router.post("/blogs/{blog_id}/publish", response_model=BlogPostResponse)
async def publish_blog(blog_id: str, db: Session = Depends(get_session)):
    try:
        post = blog_service.publish_blog_post(db, blog_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return blog_post_response(post)


@blog_by_id_router.get(
    "/blogs/{blog_id}/comments", response_model=list[BlogCommentResponse]
)
async def list_comments(blog_id: str, db: Session = Depends(get_session)):
    items = blog_service.list_blog_comments(db, blog_id)
    return [BlogCommentResponse.model_validate(c) for c in items]


@blog_by_id_router.post(
    "/blogs/{blog_id}/comments",
    response_model=BlogCommentResponse,
    status_code=201,
)
async def create_comment(
    blog_id: str,
    data: BlogCommentCreate,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        record = blog_service.create_blog_comment(
            db, blog_id, resolve_actor_user_id(request), data
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return BlogCommentResponse.model_validate(record)


@blog_by_id_router.delete("/blog-comments/{comment_id}", response_model=APIResponse)
async def delete_comment(comment_id: str, db: Session = Depends(get_session)):
    try:
        blog_service.delete_blog_comment(db, comment_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Comment deleted")


@blog_by_id_router.post("/blogs/{blog_id}/like")
async def toggle_like(
    blog_id: str,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        return blog_service.toggle_blog_like(
            db, blog_id, resolve_actor_user_id(request)
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
