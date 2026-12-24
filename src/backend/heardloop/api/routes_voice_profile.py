"""Workspace voice/context profile (#81)."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession

from heardloop import audit
from heardloop import voice_profile_zip as vzip
from heardloop.ai_runtime import load_row
from heardloop.api.deps import Db, WorkspaceAccess, require_client_header, require_permission
from heardloop.api.schemas import (
    StoryBankAdd,
    VoiceProfileImportPreviewOut,
    VoiceProfileOut,
    VoiceProfileUpdate,
)
from heardloop.auth.permissions import Permission, has_permission
from heardloop.timeutil import utcnow
from heardloop.voice_profile import (
    audit_field_names,
    get_or_create_profile,
    load_profile,
    view_from_row,
)

router = APIRouter(
    prefix="/api/v1/workspaces/{workspace_id}/voice-profile",
    tags=["voice-profile"],
    dependencies=[Depends(require_client_header)],
)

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


STORY_BANK_MAX = 50


@router.post("/story-bank")
async def add_story_bank_item(
    body: StoryBankAdd, access: WriteAccess, request: Request, db: Db
) -> VoiceProfileOut:
    """Append one item (e.g. an answer from Ask before write, #83); a duplicate is a no-op."""
    row = await load_profile(db, access.workspace_id)
    current = list(row.story_bank or []) if row is not None else []
    if body.item.casefold() not in {s.casefold() for s in current}:
        if len(current) >= STORY_BANK_MAX:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "story_bank_full")
        row = row or await get_or_create_profile(db, access.workspace_id)
        row.story_bank = [*current, body.item]
        row.updated_at = utcnow()
        audit.record(
            db,
            action="voice_profile.updated",
            entity="workspace_voice_profile",
            entity_id=access.workspace_id,
            actor_id=access.principal.user.id,
            workspace_id=access.workspace_id,
            ip_address=request.client.host if request.client else None,
            changes={"fields": ["story_bank"]},
            now=utcnow(),
        )
        await db.commit()
        await db.refresh(row)
    return _out(view_from_row(row), can_edit=True, ai_is_cloud=await _ai_is_cloud(db))


ImportMode = Annotated[Literal["skip", "merge", "replace"], Query()]


async def _read_zip_body(request: Request) -> dict[str, str]:
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > vzip.MAX_ZIP_BYTES:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "profile_zip_too_large")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > vzip.MAX_ZIP_BYTES:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "profile_zip_too_large")
    try:
        return vzip.read_zip(bytes(body))
    except vzip.ZipRejectedError as exc:
        code = (
            status.HTTP_413_CONTENT_TOO_LARGE
            if exc.code == "profile_zip_too_large"
            else status.HTTP_422_UNPROCESSABLE_CONTENT
        )
        raise HTTPException(code, exc.code) from None


@router.get("/export")
async def export_voice_profile(access: ReadAccess, request: Request, db: Db) -> Response:
    view = view_from_row(await load_profile(db, access.workspace_id))
    now = utcnow()
    raw = vzip.build_zip(view, now)
    audit.record(
        db,
        action="voice_profile.exported",
        entity="workspace_voice_profile",
        entity_id=access.workspace_id,
        actor_id=access.principal.user.id,
        workspace_id=access.workspace_id,
        ip_address=request.client.host if request.client else None,
        changes={},
        now=now,
    )
    await db.commit()
    filename = f"heardloop-profile-{now.strftime('%Y%m%d')}.zip"
    return Response(
        content=raw,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "no-store"},
    )


@router.post("/import/preview")
async def preview_voice_profile_import(
    access: WriteAccess, request: Request, db: Db
) -> VoiceProfileImportPreviewOut:
    files = await _read_zip_body(request)
    view = view_from_row(await load_profile(db, access.workspace_id))
    return VoiceProfileImportPreviewOut.model_validate({"files": vzip.preview(view, files)})


@router.post("/import")
async def import_voice_profile(
    access: WriteAccess,
    request: Request,
    db: Db,
    voice: ImportMode = "skip",
    audience: ImportMode = "skip",
    story_bank: ImportMode = "skip",
    rules: ImportMode = "skip",
) -> VoiceProfileOut:
    files = await _read_zip_body(request)
    modes: dict[str, vzip.Mode] = {
        "voice": voice,
        "audience": audience,
        "story_bank": story_bank,
        "rules": rules,
    }
    row = await load_profile(db, access.workspace_id)
    before = view_from_row(row)
    merged = vzip.apply_import(before, vzip.parse_files(files), modes)
    try:
        checked = VoiceProfileUpdate.model_validate(
            {
                "voice": merged.voice,
                "audience": merged.audience,
                "story_bank": merged.story_bank,
                "topics": merged.topics,
                "never_say": merged.never_say,
                "private_notes": before.private_notes,
                "share_what_worked": before.share_what_worked,
            }
        )
    except ValidationError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "profile_import_too_long") from None
    row = row or await get_or_create_profile(db, access.workspace_id)
    row.voice = checked.voice
    row.audience = checked.audience
    row.story_bank = checked.story_bank
    row.topics = checked.topics
    row.never_say = checked.never_say
    after = view_from_row(row)
    changed = audit_field_names(before=before, after=after)
    if changed:
        row.updated_at = utcnow()
        audit.record(
            db,
            action="voice_profile.imported",
            entity="workspace_voice_profile",
            entity_id=access.workspace_id,
            actor_id=access.principal.user.id,
            workspace_id=access.workspace_id,
            ip_address=request.client.host if request.client else None,
            changes={
                "fields": sorted(changed.keys()),
                "modes": {k: v for k, v in modes.items() if v != "skip"},
            },
            now=utcnow(),
        )
    await db.commit()
    await db.refresh(row)
    return _out(view_from_row(row), can_edit=True, ai_is_cloud=await _ai_is_cloud(db))
