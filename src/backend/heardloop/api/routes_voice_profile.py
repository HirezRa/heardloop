"""Workspace voice/context profile (#81)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from heardloop import audit
from heardloop.ai_runtime import load_row
from heardloop.api.deps import Db, WorkspaceAccess, require_permission
from heardloop.api.schemas import VoiceProfileOut, VoiceProfileUpdate
from heardloop.auth.permissions import Permission, has_permission
from heardloop.timeutil import utcnow
from heardloop.voice_profile import (
    audit_field_names,
    get_or_create_profile,
    load_profile,
    view_from_row,
)

router = APIRouter(prefix="/api/v1/workspaces/{workspace_id}/voice-profile", tags=["voice-profile"])

ReadAccess = Annotated[WorkspaceAccess, Depends(require_permission(Permission.WORKSPACE_READ))]
WriteAccess = Annotated[WorkspaceAccess, Depends(require_permission(Permission.POSTS_WRITE))]

_CLOUD_PROVIDERS = frozenset({"openai", "openrouter", "anthropic"})


async def _ai_is_cloud(db: AsyncSession) -> bool:
    row = await load_row(db)
    if row is None:
        return False
    return (row.provider or "").strip().lower() in _CLOUD_PROVIDERS


def _out(view, *, can_edit: bool, ai_is_cloud: bool) -> VoiceProfileOut:
    return VoiceProfileOut(
        voice=view.voice,
        audience=view.audience,
        story_bank=view.story_bank,
        topics=view.topics,
        never_say=view.never_say,
        private_notes=view.private_notes,
        share_what_worked=view.share_what_worked,
        is_empty=view.is_empty,
        can_edit=can_edit,
        ai_is_cloud=ai_is_cloud,
        updated_at=view.updated_at,
    )


@router.get("")
async def get_voice_profile(access: ReadAccess, db: Db) -> VoiceProfileOut:
    row = await load_profile(db, access.workspace_id)
    view = view_from_row(row)
    return _out(
        view,
        can_edit=has_permission(access.role, Permission.POSTS_WRITE),
        ai_is_cloud=await _ai_is_cloud(db),
    )


@router.put("")
async def put_voice_profile(
    body: VoiceProfileUpdate, access: WriteAccess, request: Request, db: Db
) -> VoiceProfileOut:
    before_row = await load_profile(db, access.workspace_id)
    before = view_from_row(before_row)
    row = before_row or await get_or_create_profile(db, access.workspace_id)
    row.voice = body.voice
    row.audience = body.audience
    row.story_bank = body.story_bank
    row.topics = body.topics
    row.never_say = body.never_say
    row.private_notes = body.private_notes
    row.share_what_worked = body.share_what_worked
    row.updated_at = utcnow()
    after = view_from_row(row)
    changed = audit_field_names(before=before, after=after)
    if changed:
        audit.record(
            db,
            action="voice_profile.updated",
            entity="workspace_voice_profile",
            entity_id=access.workspace_id,
            actor_id=access.principal.user.id,
            workspace_id=access.workspace_id,
            ip_address=request.client.host if request.client else None,
            changes={"fields": sorted(changed.keys())},
            now=utcnow(),
        )
    await db.commit()
    await db.refresh(row)
    return _out(
        view_from_row(row),
        can_edit=True,
        ai_is_cloud=await _ai_is_cloud(db),
    )
