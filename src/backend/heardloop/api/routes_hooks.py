"""Hook library (#85): openings of published posts with their numbers, and AI "3 hooks" suggestions."""

from __future__ import annotations

import uuid
from collections import defaultdict
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select

from heardloop.ai_assist import AssistError
from heardloop.api.deps import Db, WorkspaceAccess, require_client_header, require_permission
from heardloop.api.routes_metrics import _engagement, _pick_measurement, _rate
from heardloop.api.routes_posts import _ASSIST_SLOTS, _ai_gate
from heardloop.api.schemas import (
    HookLibraryOut,
    HookOut,
    HookSuggestionOut,
    HookSuggestOut,
    HookSuggestRequest,
)
from heardloop.auth.permissions import Permission
from heardloop.domain.workflow import PostStatus
from heardloop.hooks import similarity, suggest_hooks, sync_hooks
from heardloop.models import Post, PostHook, PostMetric

router = APIRouter(
    prefix="/api/v1/workspaces/{workspace_id}/hooks",
    tags=["hooks"],
    dependencies=[Depends(require_client_header)],
)

ReadAccess = Annotated[WorkspaceAccess, Depends(require_permission(Permission.WORKSPACE_READ))]
WriteAccess = Annotated[WorkspaceAccess, Depends(require_permission(Permission.POSTS_WRITE))]

MAX_LIBRARY = 500  # newest published posts considered for ranking and matching


async def _library(db: Db, workspace_id: uuid.UUID) -> list[HookOut]:
    """Every non-empty stored opening, best measured first (engagement rate), then newest."""
    await sync_hooks(db, workspace_id)
    await db.commit()
    rows = (
        await db.execute(
            select(PostHook, Post.published_at)
            .join(Post, Post.id == PostHook.post_id)
            .where(
                PostHook.workspace_id == workspace_id,
                Post.status == PostStatus.PUBLISHED,
                PostHook.hook != "",
            )
            .order_by(Post.published_at.desc().nulls_last(), Post.id)
            .limit(MAX_LIBRARY)
        )
    ).all()
    ids = [hook.post_id for hook, _ in rows]
    metrics: dict[uuid.UUID, list[PostMetric]] = defaultdict(list)
    if ids:
        for m in (await db.execute(select(PostMetric).where(PostMetric.post_id.in_(ids)))).scalars():
            metrics[m.post_id].append(m)
    out: list[HookOut] = []
    for hook, published_at in rows:
        metric = _pick_measurement(metrics.get(hook.post_id, []), published_at, 0) if published_at else None
        out.append(
            HookOut(
                post_id=hook.post_id,
                hook=hook.hook,
                traits=hook.traits,
                published_at=published_at,
                impressions=metric.impressions if metric else None,
                engagement_rate=_rate(_engagement(metric), metric.impressions) if metric else None,
            )
        )
    measured = [h for h in out if h.engagement_rate is not None]
    measured.sort(key=lambda h: h.engagement_rate or 0.0, reverse=True)
    return measured + [h for h in out if h.engagement_rate is None]


@router.get("")
async def hook_library(
    access: ReadAccess, db: Db, limit: Annotated[int, Query(ge=1, le=100)] = 20
) -> HookLibraryOut:
    """Openings of published posts (text before "see more") with their latest numbers. No AI involved."""
    hooks = await _library(db, access.workspace_id)
    return HookLibraryOut(
        hooks=hooks[:limit],
        total=len(hooks),
        measured=sum(1 for h in hooks if h.engagement_rate is not None),
    )


def closest(text: str, library: list[HookOut]) -> HookOut | None:
    """The measured past opening most like `text`; ties go to the better engagement rate."""
    best: tuple[float, float] | None = None
    pick: HookOut | None = None
    for h in library:
        if h.engagement_rate is None:
            continue
        score = similarity(text, h.hook)
        if score <= 0:
            continue
        key = (score, h.engagement_rate)
        if best is None or key > best:
            best, pick = key, h
    return pick


@router.post("/suggest")
async def suggest(body: HookSuggestRequest, access: WriteAccess, request: Request, db: Db) -> HookSuggestOut:
    """Three AI openings for the editor's text, each next to the closest past opening and its result.

    Nothing is stored. 503 `ai_not_configured` when AI is off; the library itself still works without AI.
    """
    endpoint, profile_ctx = await _ai_gate(access, request, db)
    library = await _library(db, access.workspace_id)
    try:
        async with _ASSIST_SLOTS:
            found = await suggest_hooks(
                request.app.state.http, endpoint, body.text, profile_context=profile_ctx
            )
    except AssistError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, f"ai_failed:{exc.code}") from None
    return HookSuggestOut(
        suggestions=[
            HookSuggestionOut(
                text=s.text, foreign_words=list(s.foreign_words), similar=closest(s.text, library)
            )
            for s in found
        ]
    )
