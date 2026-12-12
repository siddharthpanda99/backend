"""
App Ecosystem — Forums & Discussions Routes (Batch 4 port)

Canonical mount mirrors the schema-stack relative paths under
/api/v1/ecosystem.
"""

import logging
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy.orm import Session

from common_lib.modules.data_storage.database.connection import get_session
from common_lib.modules.app_builder.ecosystem.schemas import (
    APIResponse,
    ThreadCreate,
    ThreadListResponse,
    ThreadReplyCreate,
    ThreadReplyResponse,
    ThreadReplyUpdate,
    ThreadResponse,
    ThreadUpdate,
    ThreadVoteRequest,
)
from common_lib.modules.app_builder.ecosystem.forums import EcosystemForumService
from common_lib.modules.exceptions import BadRequestError, NotFoundError
from app.modules.app_builder.ecosystem.routes.actor import (
    resolve_actor_user_id,
    resolve_app_key,
)

logger = logging.getLogger(__name__)
router = APIRouter(tags=["Ecosystem — Forums"])
service = EcosystemForumService()


@router.get("/apps/{app_id}/threads", response_model=ThreadListResponse)
async def list_threads(
    app_id: str,
    category: Optional[str] = None,
    sort: Optional[str] = Query(None, pattern=r"^(newest|oldest|popular|unanswered)$"),
    offset: int = Query(0, ge=0),
    limit: int = Query(20, ge=1, le=100),
    db: Session = Depends(get_session),
):
    items, total = service.list_threads_paginated(
        db,
        resolve_app_key(db, app_id),
        category=category,
        sort=sort,
        offset=offset,
        limit=limit,
    )
    return ThreadListResponse(
        items=[ThreadResponse.model_validate(i) for i in items], total=total
    )


@router.post("/apps/{app_id}/threads", response_model=ThreadResponse, status_code=201)
async def create_thread(
    app_id: str,
    data: ThreadCreate,
    request: Request,
    db: Session = Depends(get_session),
):
    record = service.create_thread_record(
        db, resolve_app_key(db, app_id), resolve_actor_user_id(request), data
    )
    return ThreadResponse.model_validate(record)


@router.get("/threads/{slug}", response_model=ThreadResponse)
async def get_thread(slug: str, db: Session = Depends(get_session)):
    try:
        thread = service.get_thread_by_slug(db, slug)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ThreadResponse.model_validate(thread)


@router.put("/threads/{thread_id}", response_model=ThreadResponse)
async def update_thread(
    thread_id: str, data: ThreadUpdate, db: Session = Depends(get_session)
):
    try:
        thread = service.update_thread_record(db, thread_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ThreadResponse.model_validate(thread)


@router.delete("/threads/{thread_id}", response_model=APIResponse)
async def delete_thread(thread_id: str, db: Session = Depends(get_session)):
    try:
        service.delete_thread_record(db, thread_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Thread deleted")


@router.post("/threads/{thread_id}/pin", response_model=ThreadResponse)
async def toggle_pin(thread_id: str, db: Session = Depends(get_session)):
    try:
        thread = service.toggle_thread_pin(db, thread_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ThreadResponse.model_validate(thread)


@router.post("/threads/{thread_id}/lock", response_model=ThreadResponse)
async def toggle_lock(thread_id: str, db: Session = Depends(get_session)):
    try:
        thread = service.toggle_thread_lock(db, thread_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ThreadResponse.model_validate(thread)


@router.get("/threads/{thread_id}/replies", response_model=list[ThreadReplyResponse])
async def list_replies(thread_id: str, db: Session = Depends(get_session)):
    items = service.list_thread_replies(db, thread_id)
    return [ThreadReplyResponse.model_validate(r) for r in items]


@router.post(
    "/threads/{thread_id}/replies", response_model=ThreadReplyResponse, status_code=201
)
async def create_reply(
    thread_id: str,
    data: ThreadReplyCreate,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        record = service.create_thread_reply(
            db, thread_id, resolve_actor_user_id(request), data
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    except BadRequestError as e:
        raise HTTPException(status_code=403, detail=str(e))
    return ThreadReplyResponse.model_validate(record)


@router.put("/thread-replies/{reply_id}", response_model=ThreadReplyResponse)
async def update_reply(
    reply_id: str, data: ThreadReplyUpdate, db: Session = Depends(get_session)
):
    try:
        reply = service.update_thread_reply_record(db, reply_id, data)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ThreadReplyResponse.model_validate(reply)


@router.delete("/thread-replies/{reply_id}", response_model=APIResponse)
async def delete_reply(reply_id: str, db: Session = Depends(get_session)):
    try:
        service.delete_thread_reply_record(db, reply_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return APIResponse(message="Reply deleted")


@router.post("/thread-replies/{reply_id}/accept", response_model=ThreadReplyResponse)
async def accept_answer(reply_id: str, db: Session = Depends(get_session)):
    try:
        reply = service.accept_thread_answer(db, reply_id)
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ThreadReplyResponse.model_validate(reply)


@router.post("/thread-replies/{reply_id}/vote", response_model=ThreadReplyResponse)
async def vote_reply(
    reply_id: str,
    data: ThreadVoteRequest,
    request: Request,
    db: Session = Depends(get_session),
):
    try:
        reply = service.vote_on_thread_reply(
            db, reply_id, resolve_actor_user_id(request), data.vote
        )
    except NotFoundError as e:
        raise HTTPException(status_code=404, detail=e.detail or str(e))
    return ThreadReplyResponse.model_validate(reply)
