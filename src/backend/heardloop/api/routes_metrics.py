"""Post metrics (FR-21, FR-22) and reports (FR-23).

LinkedIn does not grant this app read access to member post analytics, so numbers are entered by hand from
the LinkedIn post page, or read from the .xlsx export LinkedIn offers on each post (`/metrics/import`).
Each entry is a dated measurement. Reports compare posts at the same age (the measurement closest to
`window_days` after publishing, default 7; 0 = the latest one) and read each publish time in the post's
audience time zone (FR-28), so a post for one market is not averaged with a post for a market hours away.
If LinkedIn access is ever granted, a fetcher only has to insert rows with `source=api`.
"""

import csv
import dataclasses
import io
import re
import uuid
from collections import defaultdict
from collections.abc import Iterable
from datetime import UTC, date, datetime, time, timedelta
from typing import Annotated, Any, Literal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import StreamingResponse
from sqlalchemy import ColumnElement, func, or_, select
from sqlalchemy.exc import IntegrityError

from heardloop import analytics_import, audit, what_worked
from heardloop.api.deps import Db, WorkspaceAccess, client_ip, require_client_header, require_permission
from heardloop.api.schemas import (
    METRIC_FIELDS,
    POST_MAX_CHARS,
    BestTimeSlot,
    BestTimesOut,
    DemographicOut,
    ImportResultOut,
    MetricsIn,
    MetricsOut,
    ReportBucket,
    ReportOut,
    ReportPost,
    ReportTimeGroup,
    TopFieldsOut,
    WhatWorkedLine,
    WhatWorkedOut,
    WhatWorkedPost,
    WhatWorkedSection,
)
from heardloop.audiences import AudienceMap, weekend_for_zone
from heardloop.auth.permissions import Permission
from heardloop.domain.workflow import PostStatus
from heardloop.formdata import parse_multipart
from heardloop.hooks import extract_hook, hook_traits
from heardloop.linkedin.post_link import KINDS as POST_LINK_KINDS
from heardloop.linkedin.post_link import PostLink, PostLinkError, parse_post_link
from heardloop.models import (
    Campaign,
    LinkedInAccount,
    MediaAsset,
    MetricSource,
    Post,
    PostMetric,
    PostVersion,
    User,
    Workspace,
)
from heardloop.timeutil import utcnow

router = APIRouter(
    prefix="/api/v1/workspaces/{workspace_id}",
    tags=["metrics"],
    dependencies=[Depends(require_client_header)],
)

ReadAccess = Annotated[WorkspaceAccess, Depends(require_permission(Permission.WORKSPACE_READ))]
WriteAccess = Annotated[WorkspaceAccess, Depends(require_permission(Permission.POSTS_WRITE))]

MAX_REPORT_DAYS = 366
MAX_METRICS_PER_POST = 200
SNIPPET = 80


async def _published_post(db: Db, access: WorkspaceAccess, post_id: uuid.UUID) -> Post:
    post = await db.get(Post, post_id)
    if post is None or post.workspace_id != access.workspace_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "post_not_found")
    if post.status != PostStatus.PUBLISHED:
        raise HTTPException(status.HTTP_409_CONFLICT, "post_not_published")
    return post


def _out(m: PostMetric, name: str | None) -> MetricsOut:
    return MetricsOut(
        id=m.id,
        captured_at=m.captured_at,
        impressions=m.impressions,
        reactions=m.reactions,
        comments=m.comments,
        reposts=m.reposts,
        clicks=m.clicks,
        saves=m.saves,
        followers=m.followers,
        members_reached=m.members_reached,
        profile_viewers=m.profile_viewers,
        followers_gained=m.followers_gained,
        sends=m.sends,
        demographics=[DemographicOut(**d) for d in m.demographics] if m.demographics else None,
        top=TopFieldsOut(**m.top) if m.top else None,
        note=m.note,
        source=m.source.value,
        recorded_by_name=name,
    )


@router.get("/posts/{post_id}/metrics")
async def list_metrics(post_id: uuid.UUID, access: ReadAccess, db: Db) -> list[MetricsOut]:
    post = await db.get(Post, post_id)
    if post is None or post.workspace_id != access.workspace_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "post_not_found")
    rows = await db.execute(
        select(PostMetric, User.display_name)
        .outerjoin(User, User.id == PostMetric.recorded_by)
        .where(PostMetric.post_id == post.id)
        .order_by(PostMetric.captured_at.desc())
    )
    return [_out(m, name) for m, name in rows.all()]


@router.post("/posts/{post_id}/metrics", status_code=status.HTTP_201_CREATED)
async def add_metrics(
    post_id: uuid.UUID, body: MetricsIn, access: WriteAccess, request: Request, db: Db
) -> MetricsOut:
    post = await _published_post(db, access, post_id)
    values = {f: getattr(body, f) for f in METRIC_FIELDS}
    if all(v is None for v in values.values()):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no_values")
    now = utcnow()
    captured = body.captured_at or now
    if captured > now + timedelta(minutes=5):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "captured_in_future")
    if post.published_at and captured < post.published_at:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "captured_before_publish")
    count = (
        await db.execute(select(func.count()).select_from(PostMetric).where(PostMetric.post_id == post.id))
    ).scalar_one()
    if count >= MAX_METRICS_PER_POST:
        raise HTTPException(status.HTTP_409_CONFLICT, "too_many_measurements")
    metric = PostMetric(
        post_id=post.id,
        captured_at=captured,
        source=MetricSource.MANUAL,
        recorded_by=access.principal.user.id,
        note=" ".join(body.note.split()) if body.note else None,
        **values,
    )
    db.add(metric)
    await db.flush()
    audit.record(
        db,
        action="post.metrics_added",
        entity="post",
        entity_id=post.id,
        actor_id=access.principal.user.id,
        workspace_id=access.workspace_id,
        ip_address=client_ip(request),
        changes={k: v for k, v in values.items() if v is not None},
        now=now,
    )
    await db.commit()
    return _out(metric, access.principal.user.display_name)


@router.delete("/posts/{post_id}/metrics/{metric_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_metrics(
    post_id: uuid.UUID, metric_id: uuid.UUID, access: WriteAccess, request: Request, db: Db
) -> None:
    post = await db.get(Post, post_id)
    if post is None or post.workspace_id != access.workspace_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "post_not_found")
    metric = await db.get(PostMetric, metric_id)
    if metric is None or metric.post_id != post.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "metrics_not_found")
    audit.record(
        db,
        action="post.metrics_removed",
        entity="post",
        entity_id=post.id,
        actor_id=access.principal.user.id,
        workspace_id=access.workspace_id,
        ip_address=client_ip(request),
        changes={"captured_at": metric.captured_at.isoformat()},
        now=utcnow(),
    )
    await db.delete(metric)
    await db.commit()


# ---- import of LinkedIn "Post analytics" exports ----

IMPORT_FORM_FIELDS = {
    "file",
    "captured_at",
    "create_missing",
    "account_id",
    "text",
    "post_link",
    "file_activity_id",
}
IMPORT_BODY_CAP = analytics_import.MAX_FILE_BYTES + 64 * 1024  # file plus the small form fields
IMPORT_NOTE = "Imported from LinkedIn export"
IMPORT_PARSE_STATUS = {
    "not_xlsx": status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
    "too_large": status.HTTP_413_CONTENT_TOO_LARGE,
    "unrecognised_layout": status.HTTP_422_UNPROCESSABLE_CONTENT,
    "no_share_id": status.HTTP_422_UNPROCESSABLE_CONTENT,
}
_ACTIVITY_ID = re.compile(r"^\d{15,25}$")
_CLOCK_SKEW = timedelta(minutes=5)


async def _read_capped(request: Request) -> bytes:
    """The request body, read in chunks; aborts as soon as it is larger than an export can be."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > IMPORT_BODY_CAP:
        raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > IMPORT_BODY_CAP:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large")
    return bytes(body)


def _form_text(raw: bytes | None, code: str) -> str | None:
    if raw is None:
        return None
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, code) from None


def _form_flag(raw: bytes | None) -> bool:
    value = (_form_text(raw, "invalid_create_missing") or "").strip().lower()
    if value in ("", "false", "0"):
        return False
    if value in ("true", "1"):
        return True
    raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_create_missing")


def _form_datetime(raw: bytes | None) -> datetime | None:
    value = (_form_text(raw, "invalid_captured_at") or "").strip()
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_captured_at") from None
    if parsed.tzinfo is None or parsed.utcoffset() is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_captured_at")
    return parsed.astimezone(UTC)


def _form_post_text(raw: bytes | None) -> str | None:
    value = (_form_text(raw, "invalid_text") or "").replace("\r\n", "\n").strip()
    if not value:
        return None
    if len(value) > POST_MAX_CHARS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "text_too_long")
    if any((ord(ch) < 32 and ch != "\n") or 0x7F <= ord(ch) <= 0x9F for ch in value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_text")
    return value


def _form_uuid(raw: bytes | None) -> uuid.UUID | None:
    value = (_form_text(raw, "invalid_account_id") or "").strip()
    if not value:
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_account_id") from None


def _localised(naive: datetime | None, tz: ZoneInfo) -> datetime | None:
    """The export's publish time in UTC. Layout B gives a wall-clock time in the workspace's zone."""
    if naive is None:
        return None
    return (naive.replace(tzinfo=tz) if naive.tzinfo is None else naive).astimezone(UTC)


async def _post_by_urn(
    db: Db, workspace_id: uuid.UUID, urns: list[str], activity_urn: str | None = None
) -> Post | None:
    """The post with one of `urns` as its LinkedIn id, or with `activity_urn` from an earlier link import."""
    match: ColumnElement[bool] = Post.linkedin_post_urn.in_(urns)
    if activity_urn is not None:
        match = or_(match, Post.linkedin_activity_urn == activity_urn)
    return (
        (
            await db.execute(
                select(Post)
                .where(Post.workspace_id == workspace_id, match)
                .order_by(Post.created_at)
                .limit(1)
            )
        )
        .scalars()
        .first()
    )


async def _complete_ids(
    db: Db, post: Post, primary: str, urns: list[str], activity_urn: str | None
) -> dict[str, str]:
    """Fills in what an earlier import could not know, without touching ids LinkedIn's API returned.

    An imported post saved before v0.11 always got `urn:li:share:<id>`, also for ugcPost ids; the export says
    which it is. A link import adds the activity id. Nothing changes when another post already holds the id.
    """
    changed: dict[str, str] = {}
    if (
        post.external_source is not None
        and post.linkedin_post_urn in urns
        and post.linkedin_post_urn != primary
    ):
        taken = await db.execute(
            select(Post.id).where(Post.workspace_id == post.workspace_id, Post.linkedin_post_urn == primary)
        )
        if taken.first() is None:
            post.linkedin_post_urn = primary
            changed["linkedin_post_urn"] = primary
    if activity_urn is not None and post.linkedin_activity_urn is None:
        taken = await db.execute(
            select(Post.id).where(
                Post.workspace_id == post.workspace_id, Post.linkedin_activity_urn == activity_urn
            )
        )
        if taken.first() is None:
            post.linkedin_activity_urn = activity_urn
            changed["linkedin_activity_urn"] = activity_urn
    return changed


def _form_post_link(raw: bytes | None) -> PostLink | None:
    value = (_form_text(raw, "invalid_post_link") or "").strip()
    if not value:
        return None
    try:
        return parse_post_link(value)
    except PostLinkError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, exc.code) from None


def _form_activity_id(raw: bytes | None) -> str | None:
    """The activity id the browser read from the export's file name (the name itself is never sent)."""
    value = (_form_text(raw, "invalid_file_activity_id") or "").strip()
    if not value:
        return None
    if not _ACTIVITY_ID.match(value):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_file_activity_id")
    return value


@router.post("/metrics/import", status_code=status.HTTP_201_CREATED)
async def import_metrics(access: WriteAccess, request: Request, db: Db) -> ImportResultOut:
    """Reads one LinkedIn "Post analytics" .xlsx (multipart `file`) and stores it as a measurement.

    The file itself is never kept; only the numbers and aggregated audience fields are stored. A post that
    Heardloop did not publish can be created on the fly (`create_missing` with an `account_id`).

    With `post_link` (the post's address on linkedin.com, FR-29) the export must belong to that post: a share
    or ugcPost link must carry the export's own id; an activity link must equal `file_activity_id`, the id
    LinkedIn writes into the export's file name. Ownership is proven by the export itself, which LinkedIn
    offers only to the post's author; the link check catches a file picked for the wrong post.
    """
    raw_body = await _read_capped(request)
    try:
        fields = parse_multipart(request.headers.get("content-type", ""), raw_body)
    except ValueError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_form") from None
    if not set(fields) <= IMPORT_FORM_FIELDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_form")
    file_bytes = fields.get("file")
    if not file_bytes:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "file_required")
    captured_at = _form_datetime(fields.get("captured_at"))
    create_missing = _form_flag(fields.get("create_missing"))
    account_id = _form_uuid(fields.get("account_id"))
    text = _form_post_text(fields.get("text"))
    link = _form_post_link(fields.get("post_link"))
    file_activity_id = _form_activity_id(fields.get("file_activity_id"))
    if create_missing and account_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "account_required")

    try:
        parsed = await run_in_threadpool(analytics_import.parse_export, file_bytes)
    except analytics_import.ExportParseError as exc:
        raise HTTPException(IMPORT_PARSE_STATUS.get(exc.code, 422), exc.code) from None

    actor = access.principal.user
    ws = await db.get(Workspace, access.workspace_id)
    tz = ZoneInfo(ws.time_zone if ws else "UTC")
    now = utcnow()
    hint = _localised(parsed.published_at_hint, tz)

    if captured_at is not None:
        if captured_at > now + _CLOCK_SKEW:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "captured_in_future")
        captured = captured_at
    elif parsed.captured_on is not None:
        captured = min(datetime.combine(parsed.captured_on, time(12, 0), tzinfo=tz).astimezone(UTC), now)
    else:
        captured = now

    if link is not None:
        expected = file_activity_id if link.kind == "activity" else parsed.share_id
        if parsed.post_kind == "activity":
            expected = parsed.share_id  # the export itself names the activity
        if link.id != expected:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "export_not_for_link")
    # The id kind as LinkedIn wrote it (share or ugcPost), so "Open on LinkedIn" points at the real post.
    primary = f"urn:li:{parsed.post_kind}:{parsed.share_id}"
    urns = [primary, *(f"urn:li:{k}:{parsed.share_id}" for k in POST_LINK_KINDS if k != parsed.post_kind)]
    activity_urn = link.urn if link is not None and link.kind == "activity" else None
    if activity_urn is None and parsed.post_kind == "activity":
        activity_urn = primary
    post = await _post_by_urn(db, access.workspace_id, urns, activity_urn)
    created = False
    if post is None:
        if not create_missing:
            raise HTTPException(
                status.HTTP_404_NOT_FOUND,
                {
                    "code": "post_not_found",
                    "share_id": parsed.share_id,
                    "post_url": parsed.post_url,
                    "published_at_hint": hint.isoformat() if hint else None,
                },
            )
        assert account_id is not None
        account = await db.get(LinkedInAccount, account_id)
        if account is None or account.workspace_id != access.workspace_id:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "account_not_found")
        published_at = min(hint or captured, now)
        # Created as published in one step: the post was published on LinkedIn long before Heardloop saw it,
        # so no workflow transition applies (it never was a draft here). Same exception as the worker's claim.
        new_post = Post(
            workspace_id=access.workspace_id,
            account_id=account.id,
            status=PostStatus.PUBLISHED,
            published_at=published_at,
            linkedin_post_urn=primary,
            linkedin_activity_urn=activity_urn,
            external_source=MetricSource.LINKEDIN_EXPORT.value,
            created_at=now,
            updated_at=now,
        )
        try:
            # A savepoint: if a concurrent upload of the same post wins the unique index on
            # (workspace, URN), only this block is rolled back and the request carries on with that post.
            async with db.begin_nested():
                db.add(new_post)
                await db.flush()
                version = PostVersion(
                    post_id=new_post.id,
                    body=text or "",  # empty until the owner pastes the original text
                    media_ids=[],
                    author_id=actor.id,
                    created_at=now,
                )
                db.add(version)
                await db.flush()
                new_post.current_version_id = version.id
            post = new_post
            created = True
        except IntegrityError:
            raced = await _post_by_urn(db, access.workspace_id, urns, activity_urn)
            if raced is None:
                raise
            post = raced

    if post.published_at and captured < post.published_at:
        if captured_at is not None:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "captured_before_publish")
        captured = post.published_at  # a derived time (noon of the export day) can precede an afternoon post

    linked: dict[str, str] = {}
    if not created:
        linked = await _complete_ids(db, post, primary, urns, activity_urn)
        existing = (
            await db.execute(
                select(PostMetric.captured_at).where(
                    PostMetric.post_id == post.id, PostMetric.source == MetricSource.LINKEDIN_EXPORT
                )
            )
        ).scalars()
        if any(c.astimezone(tz).date() == captured.astimezone(tz).date() for c in existing):
            raise HTTPException(status.HTTP_409_CONFLICT, "already_imported")
        count = (
            await db.execute(
                select(func.count()).select_from(PostMetric).where(PostMetric.post_id == post.id)
            )
        ).scalar_one()
        if count >= MAX_METRICS_PER_POST:
            raise HTTPException(status.HTTP_409_CONFLICT, "too_many_measurements")

    values: dict[str, Any] = {
        "impressions": parsed.metrics["impressions"],
        "reactions": parsed.metrics["reactions"],
        "comments": parsed.metrics["comments"],
        "reposts": parsed.metrics["reposts"],
        "saves": parsed.metrics["saves"],
        "clicks": parsed.metrics["link_clicks"],
        "members_reached": parsed.metrics["members_reached"],
        "profile_viewers": parsed.metrics["profile_viewers"],
        "followers_gained": parsed.metrics["followers_gained"],
        "sends": parsed.metrics["sends"],
    }
    numbers = {k: v for k, v in values.items() if v is not None}
    if not numbers:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "no_values")
    metric = PostMetric(
        post_id=post.id,
        captured_at=captured,
        source=MetricSource.LINKEDIN_EXPORT,
        recorded_by=actor.id,
        note=IMPORT_NOTE,
        demographics=[dataclasses.asdict(d) for d in parsed.demographics] or None,
        top=dict(parsed.top) or None,
        **values,
    )
    db.add(metric)
    await db.flush()
    ip = client_ip(request)
    if created:
        audit.record(
            db,
            action="post.imported",
            entity="post",
            entity_id=post.id,
            actor_id=actor.id,
            workspace_id=access.workspace_id,
            ip_address=ip,
            changes={
                "share_id": parsed.share_id,
                "account_id": str(post.account_id),
                "layout": parsed.layout,
            },
            now=now,
        )
    audit.record(
        db,
        action="metrics.imported",
        entity="post",
        entity_id=post.id,
        actor_id=actor.id,
        workspace_id=access.workspace_id,
        ip_address=ip,
        changes={
            **numbers,
            "captured_at": captured.isoformat(),
            "layout": parsed.layout,
            "audience_rows": len(parsed.demographics),
            **({"via_link": link.kind} if link is not None else {}),
            **linked,
        },
        now=now,
    )
    await db.commit()
    return ImportResultOut(**_out(metric, actor.display_name).model_dump(), post_id=post.id, created=created)


# ---- reports ----

WINDOW_DEFAULT_DAYS = 7  # compare posts by the measurement taken about a week after publishing
MAX_WINDOW_DAYS = 90


def _snippet(body: str | None) -> str:
    line = " ".join((body or "").split())
    return line if len(line) <= SNIPPET else line[: SNIPPET - 1].rstrip() + "…"


def _engagement(m: PostMetric | None) -> int:
    if m is None:
        return 0
    return sum(v for v in (m.reactions, m.comments, m.reposts, m.saves) if v)


def _rate(engagement: int, impressions: int | None) -> float | None:
    return round(engagement / impressions, 4) if impressions else None


def _tolerance(window_days: int) -> int:
    """How far a measurement may sit from the window before it is flagged: half the window, at least a day."""
    return max(1, window_days // 2)


def _pick_measurement(
    metrics: list[PostMetric], published_at: datetime, window_days: int
) -> PostMetric | None:
    """The measurement that stands for the post in reports.

    `window_days` 0: the latest one (whatever its age). Otherwise the one captured closest to
    `published_at + window_days`, so every post is compared at about the same age; ties go to the later one.
    """
    if not metrics:
        return None
    if window_days <= 0:
        return max(metrics, key=lambda m: (m.captured_at, m.id.int))
    target = published_at + timedelta(days=window_days)
    return min(metrics, key=lambda m: (abs(m.captured_at - target), -m.captured_at.timestamp(), -m.id.int))


def _bucket(key: str, posts: Iterable[ReportPost], label: str | None = None) -> ReportBucket:
    items = list(posts)
    measured = [p for p in items if p.measured_at is not None]
    impressions = sum(p.impressions or 0 for p in measured)
    engagement = sum(p.engagement for p in measured)
    members_reached = sum(p.members_reached or 0 for p in measured)
    followers_gained = sum(p.followers_gained or 0 for p in measured)
    with_imp = [p for p in measured if p.impressions]
    rates = [p.engagement_rate for p in with_imp if p.engagement_rate is not None]
    return ReportBucket(
        key=key,
        label=label,
        posts=len(items),
        measured=len(measured),
        impressions=impressions,
        engagement=engagement,
        members_reached=members_reached,
        followers_gained=followers_gained,
        avg_impressions=round(impressions / len(with_imp), 1) if with_imp else None,
        avg_engagement_rate=round(sum(rates) / len(rates), 4) if rates else None,
    )


async def _report_posts(
    db: Db,
    workspace_id: uuid.UUID,
    lo: datetime,
    hi: datetime,
    audiences: AudienceMap,
    window_days: int,
) -> list[ReportPost]:
    """Published posts in [lo, hi), each with the measurement `window_days` picks, in its audience's zone."""
    rows = (
        await db.execute(
            select(
                Post,
                PostVersion.body,
                PostVersion.media_ids,
                PostVersion.link_url,
                Campaign.name,
                Campaign.audience_id,
            )
            .join(PostVersion, PostVersion.id == Post.current_version_id, isouter=True)
            .join(Campaign, Campaign.id == Post.campaign_id, isouter=True)
            .where(
                Post.workspace_id == workspace_id,
                Post.status == PostStatus.PUBLISHED,
                Post.published_at >= lo,
                Post.published_at < hi,
            )
            .order_by(Post.published_at, Post.id)
        )
    ).all()
    post_ids = [post.id for post, *_ in rows]
    metrics: dict[uuid.UUID, list[PostMetric]] = defaultdict(list)
    if post_ids:
        for m in (await db.execute(select(PostMetric).where(PostMetric.post_id.in_(post_ids)))).scalars():
            metrics[m.post_id].append(m)
    media_ids = {mid for _, _, mids, _, _, _ in rows for mid in (mids or [])}
    mimes: dict[uuid.UUID, str] = {}
    if media_ids:
        mimes = dict(
            (
                await db.execute(
                    select(MediaAsset.id, MediaAsset.mime_type).where(MediaAsset.id.in_(media_ids))
                )
            ).all()
        )
    tolerance = _tolerance(window_days)
    now = utcnow()
    out: list[ReportPost] = []
    for post, body, mids, link_url, campaign_name, campaign_audience_id in rows:
        if post.published_at is None:
            continue
        kind = "none"
        if mids:
            kind = "video" if mimes.get(mids[0], "").startswith("video/") else "image"
        elif link_url:
            kind = "link"
        metric = _pick_measurement(metrics.get(post.id, []), post.published_at, window_days)
        engagement = _engagement(metric)
        resolved = audiences.resolve(post.audience_id, campaign_audience_id)
        local = post.published_at.astimezone(resolved.tz)
        age = (metric.captured_at - post.published_at) / timedelta(days=1) if metric else None
        # Younger than the window: no measurement at that age can exist yet. Early, not an outlier.
        young = window_days > 0 and now - post.published_at < timedelta(days=window_days - tolerance)
        out.append(
            ReportPost(
                post_id=post.id,
                published_at=post.published_at,
                snippet=_snippet(body),
                campaign_id=post.campaign_id,
                campaign_name=campaign_name,
                audience_id=resolved.audience.id if resolved.audience else None,
                audience_code=resolved.audience.code if resolved.audience else None,
                time_zone=resolved.tz.key,
                local_weekday=local.weekday(),
                local_hour=local.hour,
                weekend=local.weekday() in resolved.weekend_days,
                media_kind=kind,
                impressions=metric.impressions if metric else None,
                reactions=metric.reactions if metric else None,
                comments=metric.comments if metric else None,
                reposts=metric.reposts if metric else None,
                clicks=metric.clicks if metric else None,
                saves=metric.saves if metric else None,
                members_reached=metric.members_reached if metric else None,
                followers_gained=metric.followers_gained if metric else None,
                engagement=engagement,
                engagement_rate=_rate(engagement, metric.impressions) if metric else None,
                measured_at=metric.captured_at if metric else None,
                measured_age_days=round(age, 1) if age is not None else None,
                preliminary=metric is not None and young,
                off_window=age is not None
                and window_days > 0
                and not young
                and abs(age - window_days) > tolerance,
            )
        )
    return out


def _range(start: date | None, end: date | None, tz: ZoneInfo) -> tuple[date, date, datetime, datetime]:
    today = datetime.now(tz).date()
    end = end or today
    start = start or (end - timedelta(days=89))
    if end < start or (end - start).days + 1 > MAX_REPORT_DAYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_range")
    lo = datetime.combine(start, time.min, tzinfo=tz)
    hi = datetime.combine(end + timedelta(days=1), time.min, tzinfo=tz)
    return start, end, lo, hi


async def _workspace_zone(db: Db, workspace_id: uuid.UUID) -> ZoneInfo:
    ws = await db.get(Workspace, workspace_id)
    return ZoneInfo(ws.time_zone if ws else "UTC")


def _weekend_shown(audiences: AudienceMap, audience_id: uuid.UUID | None) -> list[int]:
    """The weekend marked in the weekday chart: the filtered audience's, else the default's, else by zone."""
    chosen = audiences.by_id.get(audience_id) if audience_id else audiences.default
    if chosen is not None:
        return list(chosen.weekend_days)
    return weekend_for_zone(audiences.workspace_tz.key)


WindowDays = Annotated[int, Query(ge=0, le=MAX_WINDOW_DAYS)]


def _time_group(
    key: str, label: str | None, zone: str, weekend: list[int], slots: list[tuple[int, int, ReportPost]]
) -> ReportTimeGroup:
    by_weekday: dict[int, list[ReportPost]] = defaultdict(list)
    by_hour: dict[int, list[ReportPost]] = defaultdict(list)
    for weekday, hour, p in slots:
        by_weekday[weekday].append(p)
        by_hour[hour].append(p)
    weekdays = []
    for d in range(7):
        bucket = _bucket(str(d), by_weekday.get(d, []))
        bucket.weekend = d in weekend
        weekdays.append(bucket)
    return ReportTimeGroup(
        key=key,
        label=label,
        time_zone=zone,
        weekend_days=list(weekend),
        posts=len(slots),
        by_weekday=weekdays,
        by_hour=[_bucket(str(h), by_hour.get(h, [])) for h in range(24)],
    )


def _time_groups(
    posts: list[ReportPost], audiences: AudienceMap, clock: str, rank: dict[str, int]
) -> list[ReportTimeGroup]:
    """Weekday/hour buckets that never mix clocks: per audience in its zone, or all on the workspace clock."""
    if clock == "workspace":
        tz = audiences.workspace_tz
        default = audiences.default
        weekend = list(default.weekend_days) if default else weekend_for_zone(tz.key)
        slots = []
        for p in posts:
            local = p.published_at.astimezone(tz)
            slots.append((local.weekday(), local.hour, p))
        return [_time_group("workspace", None, tz.key, weekend, slots)] if posts else []
    grouped: dict[str, list[tuple[int, int, ReportPost]]] = defaultdict(list)
    for p in posts:
        grouped[str(p.audience_id) if p.audience_id else "none"].append((p.local_weekday, p.local_hour, p))
    out = []
    for key in sorted(grouped, key=lambda k: rank.get(k, len(rank))):
        audience = audiences.by_id.get(uuid.UUID(key)) if key != "none" else None
        if audience is not None:
            out.append(
                _time_group(
                    key,
                    audience.code,
                    audiences.zone(audience).key,
                    list(audience.weekend_days),
                    grouped[key],
                )
            )
        else:
            tz = audiences.workspace_tz
            out.append(_time_group(key, None, tz.key, weekend_for_zone(tz.key), grouped[key]))
    return out


@router.get("/reports")
async def report(
    access: ReadAccess,
    db: Db,
    start: Annotated[date | None, Query()] = None,
    end: Annotated[date | None, Query()] = None,
    campaign_id: Annotated[uuid.UUID | None, Query()] = None,
    audience_id: Annotated[uuid.UUID | None, Query()] = None,
    window_days: WindowDays = WINDOW_DEFAULT_DAYS,
    clock: Annotated[Literal["audience", "workspace"], Query()] = "audience",
) -> ReportOut:
    """Published posts in the range (default: last 90 days), grouped in several ways.

    Each post is measured at about `window_days` after publishing (0 = its latest measurement) and its
    publish time is read in its audience's time zone, so weekday and hour buckets compare like with like.
    `by_time` keeps one group per audience (clock=audience) or one group on the workspace clock
    (clock=workspace: "when did I press publish here"), so an hour bucket never mixes two clocks.
    """
    tz = await _workspace_zone(db, access.workspace_id)
    audiences = await AudienceMap.load(db, access.workspace_id, tz)
    if audience_id is not None and audience_id not in audiences.by_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "audience_not_found")
    start, end, lo, hi = _range(start, end, tz)
    posts = await _report_posts(db, access.workspace_id, lo, hi, audiences, window_days)
    if campaign_id is not None:
        posts = [p for p in posts if p.campaign_id == campaign_id]
    if audience_id is not None:
        posts = [p for p in posts if p.audience_id == audience_id]

    by_week: dict[str, list[ReportPost]] = defaultdict(list)
    by_campaign: dict[str, list[ReportPost]] = defaultdict(list)
    campaign_labels: dict[str, str | None] = {}
    by_audience: dict[str, list[ReportPost]] = defaultdict(list)
    audience_labels: dict[str, str | None] = {}
    by_weekday: dict[str, list[ReportPost]] = defaultdict(list)
    by_hour: dict[str, list[ReportPost]] = defaultdict(list)
    by_media: dict[str, list[ReportPost]] = defaultdict(list)
    for p in posts:
        iso_year, iso_week, _ = p.published_at.astimezone(tz).isocalendar()
        by_week[f"{iso_year}-W{iso_week:02d}"].append(p)
        ckey = str(p.campaign_id) if p.campaign_id else "none"
        by_campaign[ckey].append(p)
        campaign_labels[ckey] = p.campaign_name
        akey = str(p.audience_id) if p.audience_id else "none"
        by_audience[akey].append(p)
        audience_labels[akey] = p.audience_code
        by_weekday[str(p.local_weekday)].append(p)
        by_hour[str(p.local_hour)].append(p)
        by_media[p.media_kind].append(p)

    weekend_days = _weekend_shown(audiences, audience_id)
    audience_order = list(audiences.by_id)  # settings order; posts without an audience last
    audience_rank = {str(aid): i for i, aid in enumerate(audience_order)}
    by_time = _time_groups(posts, audiences, clock, audience_rank)
    measured = [p for p in posts if p.measured_at is not None]
    top = sorted(measured, key=lambda p: (p.engagement, p.impressions or 0), reverse=True)[:10]
    unmeasured = [p for p in posts if p.measured_at is None][-20:]
    weekday_buckets = []
    for d in range(7):
        bucket = _bucket(str(d), by_weekday.get(str(d), []))
        bucket.weekend = d in weekend_days
        weekday_buckets.append(bucket)
    return ReportOut(
        start=start,
        end=end,
        time_zone=tz.key,
        audience_id=audience_id,
        time_zones=sorted({p.time_zone for p in posts}),
        weekend_days=weekend_days,
        window_days=window_days,
        window_tolerance_days=_tolerance(window_days),
        off_window=sum(1 for p in measured if p.off_window),
        preliminary=sum(1 for p in measured if p.preliminary),
        totals=_bucket("total", posts),
        trend=[_bucket(k, by_week[k]) for k in sorted(by_week)],
        by_campaign=sorted(
            (_bucket(k, v, campaign_labels.get(k)) for k, v in by_campaign.items()),
            key=lambda b: (b.engagement, b.impressions),
            reverse=True,
        ),
        by_audience=[
            _bucket(k, by_audience[k], audience_labels.get(k))
            for k in sorted(by_audience, key=lambda k: audience_rank.get(k, len(audience_rank)))
        ],
        clock=clock,
        by_time=by_time,
        by_weekday=weekday_buckets,
        by_hour=[_bucket(str(h), by_hour.get(str(h), [])) for h in range(24)],
        by_media=[_bucket(k, by_media[k]) for k in ("none", "image", "video", "link") if k in by_media],
        top_posts=top,
        unmeasured=unmeasured,
    )


BEST_TIME_MIN_POSTS = 2  # per weekday+hour slot
BEST_TIME_MIN_MEASURED = 5  # in the whole window
BEST_TIME_SLOTS = 3


@router.get("/reports/best-times")
async def best_times(
    access: ReadAccess,
    db: Db,
    days: Annotated[int, Query(ge=30, le=MAX_REPORT_DAYS)] = 180,
    audience_id: Annotated[uuid.UUID | None, Query()] = None,
    window_days: WindowDays = WINDOW_DEFAULT_DAYS,
) -> BestTimesOut:
    """Weekday + hour slots with the best engagement rate, from your own metrics, for one audience.

    No AI and no outside data: published posts of the audience (posts without one when `audience_id` is
    omitted) with impressions in the last `days` days, measured at `window_days` after publishing, in the
    audience's time zone. A slot needs BEST_TIME_MIN_POSTS posts; nothing is suggested below
    BEST_TIME_MIN_MEASURED measured posts.
    """
    tz = await _workspace_zone(db, access.workspace_id)
    audiences = await AudienceMap.load(db, access.workspace_id, tz)
    if audience_id is not None:
        audience = audiences.by_id.get(audience_id)
        if audience is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "audience_not_found")
        tz = audiences.zone(audience)
    hi = datetime.now(tz) + timedelta(days=1)
    lo = hi - timedelta(days=days + 1)
    posts = [
        p
        for p in await _report_posts(db, access.workspace_id, lo, hi, audiences, window_days)
        if p.audience_id == audience_id
        and p.measured_at is not None
        and p.impressions
        and p.engagement_rate is not None
    ]
    slots: dict[tuple[int, int], list[float]] = defaultdict(list)
    for p in posts:
        assert p.engagement_rate is not None
        slots[(p.local_weekday, p.local_hour)].append(p.engagement_rate)
    ranked: list[BestTimeSlot] = []
    if len(posts) >= BEST_TIME_MIN_MEASURED:
        ranked = sorted(
            (
                BestTimeSlot(
                    weekday=weekday,
                    hour=hour,
                    posts=len(rates),
                    avg_engagement_rate=round(sum(rates) / len(rates), 4),
                )
                for (weekday, hour), rates in slots.items()
                if len(rates) >= BEST_TIME_MIN_POSTS
            ),
            key=lambda s: (s.avg_engagement_rate, s.posts),
            reverse=True,
        )[:BEST_TIME_SLOTS]
    return BestTimesOut(
        time_zone=tz.key,
        audience_id=audience_id,
        days=days,
        window_days=window_days,
        measured=len(posts),
        min_posts=BEST_TIME_MIN_POSTS,
        slots=ranked,
    )


WHAT_WORKED_DAYS = (30, 90)


async def what_worked_sections(
    db: Db, workspace_id: uuid.UUID, days: int, window_days: int = WINDOW_DEFAULT_DAYS
) -> list[what_worked.Section]:
    """Per-audience 'what worked' for posts published in the last `days` days (read-only, no AI)."""
    tz = await _workspace_zone(db, workspace_id)
    audiences = await AudienceMap.load(db, workspace_id, tz)
    end = datetime.now(tz).date()
    _, _, lo, hi = _range(end - timedelta(days=days - 1), end, tz)
    posts = await _report_posts(db, workspace_id, lo, hi, audiences, window_days)
    measured_ids = [p.post_id for p in posts if p.impressions and p.engagement_rate is not None]
    bodies: dict[uuid.UUID, str] = {}
    if measured_ids:
        bodies = dict(
            (
                await db.execute(
                    select(Post.id, PostVersion.body)
                    .join(PostVersion, PostVersion.id == Post.current_version_id)
                    .where(Post.id.in_(measured_ids))
                )
            ).all()
        )
    sections: dict[str, what_worked.Section] = {}
    for p in posts:
        key = str(p.audience_id) if p.audience_id else "none"
        section = sections.get(key)
        if section is None:
            section = sections[key] = what_worked.Section(
                audience_id=p.audience_id, audience_code=p.audience_code, time_zone=p.time_zone, posts=0
            )
        section.posts += 1
        if p.impressions and p.engagement_rate is not None:
            section.measured.append(
                what_worked.Measured(
                    post_id=p.post_id,
                    published_at=p.published_at,
                    snippet=p.snippet,
                    impressions=p.impressions,
                    engagement_rate=p.engagement_rate,
                    media_kind=p.media_kind,
                    local_hour=p.local_hour,
                    traits=tuple(hook_traits(extract_hook(bodies.get(p.post_id)))),
                )
            )
    rank = {str(aid): i for i, aid in enumerate(audiences.by_id)}
    ordered = sorted(sections, key=lambda k: rank.get(k, len(rank)))
    return [what_worked.summarize(sections[k]) for k in ordered]


@router.get("/reports/what-worked")
async def report_what_worked(
    access: ReadAccess,
    db: Db,
    days: Annotated[int, Query()] = 90,
    window_days: WindowDays = WINDOW_DEFAULT_DAYS,
) -> WhatWorkedOut:
    """Patterns worth testing per audience, from the workspace's own numbers (no AI, no outside data).

    `days` is 30 or 90. A section lists top posts and lines only with `min_measured` measured posts; a line
    compares at least two posts with a trait, media type or hour block against at least two without.
    """
    if days not in WHAT_WORKED_DAYS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_days")
    sections = await what_worked_sections(db, access.workspace_id, days, window_days)
    return WhatWorkedOut(
        days=days,
        window_days=window_days,
        min_measured=what_worked.MIN_MEASURED,
        hour_block=what_worked.HOUR_BLOCK,
        sections=[
            WhatWorkedSection(
                audience_id=s.audience_id,
                audience_code=s.audience_code,
                time_zone=s.time_zone,
                posts=s.posts,
                measured=len(s.measured),
                enough=s.enough,
                top_posts=[
                    WhatWorkedPost(
                        post_id=m.post_id,
                        published_at=m.published_at,
                        snippet=m.snippet,
                        impressions=m.impressions,
                        engagement_rate=m.engagement_rate,
                        media_kind=m.media_kind,
                    )
                    for m in s.top
                ],
                lines=[WhatWorkedLine(**dataclasses.asdict(line)) for line in s.lines],
            )
            for s in sections
        ],
    )


@router.get("/reports/export.csv")
async def export_csv(
    access: ReadAccess,
    db: Db,
    start: Annotated[date | None, Query()] = None,
    end: Annotated[date | None, Query()] = None,
    audience_id: Annotated[uuid.UUID | None, Query()] = None,
    window_days: WindowDays = WINDOW_DEFAULT_DAYS,
) -> StreamingResponse:
    """One row per published post with the measurement chosen by `window_days`. Values are plain; formulas
    cannot sneak in. `published_at` is in the workspace zone, `published_local` in the post's audience
    zone."""
    tz = await _workspace_zone(db, access.workspace_id)
    audiences = await AudienceMap.load(db, access.workspace_id, tz)
    if audience_id is not None and audience_id not in audiences.by_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "audience_not_found")
    start, end, lo, hi = _range(start, end, tz)
    posts = await _report_posts(db, access.workspace_id, lo, hi, audiences, window_days)
    if audience_id is not None:
        posts = [p for p in posts if p.audience_id == audience_id]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "published_at",
            "audience",
            "time_zone",
            "published_local",
            "weekend",
            "campaign",
            "media",
            "impressions",
            "reactions",
            "comments",
            "reposts",
            "clicks",
            "saves",
            "members_reached",
            "followers_gained",
            "engagement",
            "engagement_rate",
            "measured_at",
            "measured_age_days",
            "text",
            "post_id",
        ]
    )
    for p in posts:
        writer.writerow(
            [
                p.published_at.astimezone(tz).strftime("%Y-%m-%d %H:%M"),
                _csv_safe(p.audience_code or ""),
                p.time_zone,
                p.published_at.astimezone(ZoneInfo(p.time_zone)).strftime("%Y-%m-%d %H:%M"),
                "yes" if p.weekend else "no",
                _csv_safe(p.campaign_name or ""),
                p.media_kind,
                p.impressions if p.impressions is not None else "",
                p.reactions if p.reactions is not None else "",
                p.comments if p.comments is not None else "",
                p.reposts if p.reposts is not None else "",
                p.clicks if p.clicks is not None else "",
                p.saves if p.saves is not None else "",
                p.members_reached if p.members_reached is not None else "",
                p.followers_gained if p.followers_gained is not None else "",
                p.engagement if p.measured_at else "",
                p.engagement_rate if p.engagement_rate is not None else "",
                p.measured_at.astimezone(tz).strftime("%Y-%m-%d %H:%M") if p.measured_at else "",
                p.measured_age_days if p.measured_age_days is not None else "",
                _csv_safe(p.snippet),
                str(p.post_id),
            ]
        )
    data = ("﻿" + buf.getvalue()).encode("utf-8")  # BOM so spreadsheets open Hebrew correctly
    name = f"heardloop-posts-{start.isoformat()}-{end.isoformat()}.csv"
    return StreamingResponse(
        iter([data]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{name}"', "Cache-Control": "no-store"},
    )


def _csv_safe(value: str) -> str:
    """Neutralise spreadsheet formula injection (=, +, -, @, tab, CR at the start of a cell)."""
    return f"'{value}" if value[:1] in ("=", "+", "-", "@", "\t", "\r") else value
