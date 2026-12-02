"""Export and import workspace settings (UI/database only). No .env secrets."""

from __future__ import annotations

import json
import re
import secrets
import uuid
from typing import Annotated, Any
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError

from heardloop import audit
from heardloop.api.deps import Db, WorkspaceAccess, client_ip, require_client_header, require_permission
from heardloop.api.routes_audiences import MAX_AUDIENCES, _clear_default
from heardloop.api.routes_templates import MAX_TEMPLATES, _link_of
from heardloop.api.schemas import (
    LinkCard,
    SettingsExportAudience,
    SettingsExportPayload,
    SettingsExportTemplate,
    SettingsExportWebhook,
    SettingsExportWorkspace,
    SettingsImportFieldChange,
    SettingsImportOut,
    SettingsImportPreviewOut,
    SettingsImportRequest,
    UiPrefs,
)
from heardloop.auth.permissions import Permission
from heardloop.delivery import webhook_secret_context
from heardloop.models import Audience, Hashtag, PostTemplate, Workspace
from heardloop.security.crypto import TokenProtector
from heardloop.timeutil import utcnow
from heardloop.version import app_version

router = APIRouter(
    prefix="/api/v1/workspaces",
    tags=["settings-transfer"],
    dependencies=[Depends(require_client_header)],
)

ManageSettings = Annotated[WorkspaceAccess, Depends(require_permission(Permission.SETTINGS_MANAGE))]

_IMPORT_MAX_BYTES = 2 * 1024 * 1024
_SLUG = re.compile(r"[^a-z0-9]+")


def _slug(name: str) -> str:
    s = _SLUG.sub("-", name.casefold()).strip("-")
    return s[:48] or "workspace"


def _export_webhook(url: str, include_text: bool) -> SettingsExportWebhook:
    """Strip query/fragment so tokens in the URL never leave the machine in the export file."""
    parsed = urlparse(url)
    query_removed = bool(parsed.query or parsed.fragment)
    clean = parsed._replace(query="", fragment="").geturl()
    return SettingsExportWebhook(url=clean, include_text=include_text, query_removed=query_removed)


def _prefs_of(user_prefs: Any) -> UiPrefs:
    try:
        return UiPrefs.model_validate(user_prefs or {})
    except Exception:
        return UiPrefs()


def _record(db: Db, access: WorkspaceAccess, request: Request, action: str, **changes: Any) -> None:
    audit.record(
        db,
        action=action,
        entity="workspace",
        entity_id=access.workspace_id,
        actor_id=access.principal.user.id,
        workspace_id=access.workspace_id,
        ip_address=client_ip(request),
        changes=changes or None,
        now=utcnow(),
    )


async def _workspace(db: Db, access: WorkspaceAccess, *, lock: bool = False) -> Workspace:
    stmt = select(Workspace).where(Workspace.id == access.workspace_id)
    if lock:
        stmt = stmt.with_for_update()
    ws = (await db.execute(stmt)).scalar_one_or_none()
    if ws is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workspace_not_found")
    return ws


async def _build_export(db: Db, access: WorkspaceAccess, ws: Workspace) -> SettingsExportPayload:
    templates = list(
        (
            await db.execute(
                select(PostTemplate)
                .where(
                    PostTemplate.workspace_id == access.workspace_id,
                    PostTemplate.archived_at.is_(None),
                )
                .order_by(PostTemplate.name)
            )
        ).scalars()
    )
    hashtags = list(
        (
            await db.execute(
                select(Hashtag).where(Hashtag.workspace_id == access.workspace_id).order_by(Hashtag.tag_key)
            )
        ).scalars()
    )
    audiences = list(
        (
            await db.execute(
                select(Audience)
                .where(Audience.workspace_id == access.workspace_id)
                .order_by(Audience.position, Audience.created_at)
            )
        ).scalars()
    )
    webhook: SettingsExportWebhook | None = None
    if ws.webhook_url:
        webhook = _export_webhook(ws.webhook_url, ws.webhook_include_text)

    return SettingsExportPayload(
        format="heardloop-settings",
        version=1,
        app_version=app_version(),
        exported_at=utcnow(),
        workspace=SettingsExportWorkspace(
            name=ws.name,
            timezone=ws.time_zone,
            require_approval=ws.require_approval,
            weekly_digest=ws.weekly_digest,
        ),
        templates=[
            SettingsExportTemplate(
                name=t.name,
                body=t.body,
                link=_link_of(t),
                tags=list(t.tags or []),
            )
            for t in templates
        ],
        hashtags=[h.tag for h in hashtags],
        audiences=[
            SettingsExportAudience(
                name=a.name,
                code=a.code,
                time_zone=a.time_zone,
                weekend_days=list(a.weekend_days or []),
                is_default=a.is_default,
            )
            for a in audiences
        ],
        webhook=webhook,
        appearance=_prefs_of(access.principal.user.ui_prefs),
    )


def _template_signature(body: str, link: LinkCard | None, tags: list[str]) -> tuple[Any, ...]:
    link_t = None if link is None else (link.url, link.title, link.description)
    return (body, link_t, tuple(tags))


async def _preview(
    db: Db, access: WorkspaceAccess, ws: Workspace, payload: SettingsExportPayload
) -> SettingsImportPreviewOut:
    workspace_changes: list[SettingsImportFieldChange] = []
    mapping = (
        ("name", ws.name, payload.workspace.name),
        ("timezone", ws.time_zone, payload.workspace.timezone),
        ("require_approval", ws.require_approval, payload.workspace.require_approval),
        ("weekly_digest", ws.weekly_digest, payload.workspace.weekly_digest),
    )
    for field, old, new in mapping:
        if old != new:
            workspace_changes.append(SettingsImportFieldChange(field=field, from_value=old, to_value=new))

    existing_templates = {
        t.name.casefold(): t
        for t in (
            await db.execute(
                select(PostTemplate).where(
                    PostTemplate.workspace_id == access.workspace_id,
                    PostTemplate.archived_at.is_(None),
                )
            )
        ).scalars()
    }
    templates_add: list[str] = []
    templates_update: list[str] = []
    for item in payload.templates:
        key = item.name.casefold()
        current = existing_templates.get(key)
        if current is None:
            templates_add.append(item.name)
            continue
        old_sig = _template_signature(current.body, _link_of(current), list(current.tags or []))
        new_sig = _template_signature(item.body, item.link, list(item.tags))
        if old_sig != new_sig:
            templates_update.append(item.name)

    existing_tags = {
        h.tag_key
        for h in (
            await db.execute(select(Hashtag).where(Hashtag.workspace_id == access.workspace_id))
        ).scalars()
    }
    hashtags_add = [tag for tag in payload.hashtags if tag.casefold() not in existing_tags]

    existing_audiences = {
        a.code.lower(): a
        for a in (
            await db.execute(select(Audience).where(Audience.workspace_id == access.workspace_id))
        ).scalars()
    }
    audiences_add: list[str] = []
    audiences_update: list[str] = []
    for item in payload.audiences:
        current = existing_audiences.get(item.code.lower())
        if current is None:
            audiences_add.append(item.code)
            continue
        if (
            current.name,
            current.time_zone,
            list(current.weekend_days or []),
            current.is_default,
        ) != (item.name, item.time_zone, list(item.weekend_days), item.is_default):
            audiences_update.append(item.code)

    if payload.webhook is None:
        webhook_verdict: str = "none"
    elif ws.webhook_url:
        webhook_verdict = "already_configured"
    else:
        webhook_verdict = "will_be_set"
    webhook_query_removed = bool(payload.webhook and payload.webhook.query_removed)

    current_prefs = _prefs_of(access.principal.user.ui_prefs).model_dump()
    appearance_changes = current_prefs != payload.appearance.model_dump()

    return SettingsImportPreviewOut(
        workspace=workspace_changes,
        templates_add=templates_add,
        templates_update=templates_update,
        hashtags_add=hashtags_add,
        audiences_add=audiences_add,
        audiences_update=audiences_update,
        webhook=webhook_verdict,  # type: ignore[arg-type]
        webhook_query_removed=webhook_query_removed,
        appearance=appearance_changes,
    )


@router.get("/{workspace_id}/settings/export")
async def export_settings(access: ManageSettings, request: Request, db: Db) -> Response:
    ws = await _workspace(db, access)
    payload = await _build_export(db, access, ws)
    _record(db, access, request, "workspace.settings_exported")
    await db.commit()

    body = payload.model_dump(mode="json")
    # Never leak a secret even if a future field adds one by mistake.
    if body.get("webhook") and isinstance(body["webhook"], dict):
        body["webhook"].pop("secret", None)
    raw = json.dumps(body, ensure_ascii=False, indent=2).encode("utf-8")
    day = utcnow().strftime("%Y%m%d")
    filename = f"heardloop-settings-{_slug(ws.name)}-{day}.json"
    return Response(
        content=raw,
        media_type="application/json; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


async def _read_import_json(request: Request) -> dict[str, Any]:
    length = request.headers.get("content-length")
    if length is not None:
        try:
            if int(length) > _IMPORT_MAX_BYTES:
                raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "settings_import_too_large")
        except ValueError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_content_length") from None

    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > _IMPORT_MAX_BYTES:
            raise HTTPException(status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, "settings_import_too_large")
        chunks.append(chunk)
    raw = b"".join(chunks)
    if not raw:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "settings_import_empty")
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "settings_import_invalid_json") from exc
    if not isinstance(data, dict):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "settings_import_invalid_json")
    return data


def _parse_payload(data: dict[str, Any]) -> SettingsExportPayload:
    fmt = data.get("format")
    ver = data.get("version")
    if fmt != "heardloop-settings" or ver != 1:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "settings_import_unsupported")
    try:
        return SettingsExportPayload.model_validate(data)
    except Exception as exc:
        # Unknown fields from a newer app, or invalid values: refuse before writing.
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "settings_import_unsupported") from exc


@router.post("/{workspace_id}/settings/import/preview")
async def import_settings_preview(
    access: ManageSettings, request: Request, db: Db
) -> SettingsImportPreviewOut:
    data = await _read_import_json(request)
    payload = _parse_payload(data)
    ws = await _workspace(db, access)
    return await _preview(db, access, ws, payload)


@router.post("/{workspace_id}/settings/import")
async def import_settings(access: ManageSettings, request: Request, db: Db) -> SettingsImportOut:
    data = await _read_import_json(request)
    try:
        body = SettingsImportRequest.model_validate(data)
    except Exception as exc:
        fmt = data.get("format")
        ver = data.get("version")
        if fmt != "heardloop-settings" or ver != 1:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "settings_import_unsupported") from exc
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "settings_import_unsupported") from exc

    apply = body.apply
    payload = SettingsExportPayload.model_validate(body.model_dump(exclude={"apply"}))
    ws = await _workspace(db, access, lock=True)
    webhook_secret: str | None = None

    if apply.workspace:
        ws.name = payload.workspace.name
        ws.time_zone = payload.workspace.timezone
        ws.require_approval = payload.workspace.require_approval
        ws.weekly_digest = payload.workspace.weekly_digest

    if apply.templates:
        existing = {
            t.name.casefold(): t
            for t in (
                await db.execute(
                    select(PostTemplate)
                    .where(
                        PostTemplate.workspace_id == access.workspace_id,
                        PostTemplate.archived_at.is_(None),
                    )
                    .with_for_update()
                )
            ).scalars()
        }
        count = (
            await db.execute(
                select(func.count())
                .select_from(PostTemplate)
                .where(
                    PostTemplate.workspace_id == access.workspace_id,
                    PostTemplate.archived_at.is_(None),
                )
            )
        ).scalar_one()
        now = utcnow()
        for item in payload.templates:
            key = item.name.casefold()
            current = existing.get(key)
            link_url = item.link.url if item.link else None
            link_title = item.link.title if item.link else None
            link_description = item.link.description if item.link else None
            if current is None:
                if count >= MAX_TEMPLATES:
                    raise HTTPException(status.HTTP_409_CONFLICT, "too_many_templates")
                row = PostTemplate(
                    workspace_id=access.workspace_id,
                    name=item.name,
                    body=item.body,
                    link_url=link_url,
                    link_title=link_title,
                    link_description=link_description,
                    campaign_id=None,
                    tags=list(item.tags),
                    created_by=access.principal.user.id,
                    created_at=now,
                    updated_at=now,
                )
                db.add(row)
                existing[key] = row
                count += 1
            else:
                current.name = item.name
                current.body = item.body
                current.link_url = link_url
                current.link_title = link_title
                current.link_description = link_description
                current.tags = list(item.tags)
                current.updated_at = now

    if apply.hashtags:
        existing_count = (
            await db.execute(
                select(func.count()).select_from(Hashtag).where(Hashtag.workspace_id == access.workspace_id)
            )
        ).scalar_one()
        for tag in payload.hashtags:
            key = tag.casefold()
            exists = (
                await db.execute(
                    select(Hashtag.id).where(
                        Hashtag.workspace_id == access.workspace_id, Hashtag.tag_key == key
                    )
                )
            ).scalar_one_or_none()
            if exists is not None:
                continue
            if existing_count >= 200:
                raise HTTPException(status.HTTP_409_CONFLICT, "too_many_hashtags")
            await db.execute(
                pg_insert(Hashtag)
                .values(
                    id=uuid.uuid4(),
                    workspace_id=access.workspace_id,
                    tag=tag,
                    tag_key=key,
                    created_at=utcnow(),
                )
                .on_conflict_do_nothing(constraint="uq_hashtags_workspace_tag")
            )
            existing_count += 1

    if apply.audiences:
        existing = {
            a.code.lower(): a
            for a in (
                await db.execute(
                    select(Audience).where(Audience.workspace_id == access.workspace_id).with_for_update()
                )
            ).scalars()
        }
        count = len(existing)
        max_position = (
            await db.execute(
                select(func.coalesce(func.max(Audience.position), -1)).where(
                    Audience.workspace_id == access.workspace_id
                )
            )
        ).scalar_one()
        for item in payload.audiences:
            current = existing.get(item.code.lower())
            if current is None:
                if count >= MAX_AUDIENCES:
                    raise HTTPException(status.HTTP_409_CONFLICT, "too_many_audiences")
                if item.is_default:
                    await _clear_default(db, access.workspace_id, keep=None)
                row = Audience(
                    workspace_id=access.workspace_id,
                    code=item.code,
                    name=item.name,
                    time_zone=item.time_zone,
                    weekend_days=list(item.weekend_days),
                    is_default=item.is_default or count == 0,
                    position=max_position + 1,
                    created_at=utcnow(),
                )
                db.add(row)
                try:
                    await db.flush()
                except IntegrityError as exc:
                    await db.rollback()
                    raise HTTPException(status.HTTP_409_CONFLICT, "audience_code_taken") from exc
                existing[item.code.lower()] = row
                count += 1
                max_position += 1
            else:
                if item.is_default and not current.is_default:
                    await _clear_default(db, access.workspace_id, keep=current.id)
                current.name = item.name
                current.time_zone = item.time_zone
                current.weekend_days = list(item.weekend_days)
                current.is_default = item.is_default
                try:
                    await db.flush()
                except IntegrityError as exc:
                    await db.rollback()
                    raise HTTPException(status.HTTP_409_CONFLICT, "audience_code_taken") from exc

    if apply.webhook and payload.webhook is not None and not ws.webhook_url:
        protector: TokenProtector = request.app.state.token_protector
        webhook_secret = secrets.token_urlsafe(32)
        ws.webhook_secret_encrypted = protector.protect(webhook_secret, webhook_secret_context(ws.id))
        ws.webhook_url = payload.webhook.url
        ws.webhook_include_text = payload.webhook.include_text
        _record(
            db,
            access,
            request,
            "workspace.webhook_set",
            host=urlparse(payload.webhook.url).hostname,
            include_text=payload.webhook.include_text,
            via="settings_import",
        )

    if apply.appearance:
        access.principal.user.ui_prefs = payload.appearance.model_dump()

    _record(
        db,
        access,
        request,
        "workspace.settings_imported",
        groups={k: v for k, v in apply.model_dump().items() if v},
    )
    await db.commit()
    return SettingsImportOut(applied=apply, webhook_secret=webhook_secret)
