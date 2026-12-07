"""Posting streak (#88): consecutive ISO weeks with at least one published post."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from heardloop.domain.workflow import PostStatus
from heardloop.models import Post, Workspace

# Suggested formats rotate by publish count; keys are translated in the UI.
FORMAT_KEYS = ("lesson", "story", "checklist", "question", "tip", "opinion")


def _iso_week_key(dt: datetime) -> tuple[int, int]:
    y, w, _ = dt.isocalendar()
    return (y, w)


def _prev_week(y: int, w: int) -> tuple[int, int]:
    monday = date.fromisocalendar(y, w, 1) - timedelta(days=7)
    py, pw, _ = monday.isocalendar()
    return (py, pw)


def streak_from_weeks(weeks: set[tuple[int, int]], as_of: tuple[int, int]) -> int:
    """Count consecutive published weeks ending at as_of (or the previous week if as_of is empty)."""
    if not weeks:
        return 0
    cur = as_of
    if cur not in weeks:
        cur = _prev_week(*cur)
    n = 0
    while cur in weeks:
        n += 1
        cur = _prev_week(*cur)
    return n


def suggest_format(published_count: int) -> str:
    """Next format to try, rotating through FORMAT_KEYS."""
    return FORMAT_KEYS[published_count % len(FORMAT_KEYS)]


async def posting_streak(db: AsyncSession, ws: Workspace, now: datetime) -> dict[str, object]:
    """Return streak_weeks, recent active ISO week keys, and suggested_format."""
    tz = ZoneInfo(ws.time_zone)
    local_now = now.astimezone(tz)
    as_of = _iso_week_key(local_now)

    published_ats = list(
        (
            await db.execute(
                select(Post.published_at).where(
                    Post.workspace_id == ws.id,
                    Post.status == PostStatus.PUBLISHED,
                    Post.published_at.is_not(None),
                )
            )
        ).scalars()
    )

    weeks: set[tuple[int, int]] = set()
    for published_at in published_ats:
        if published_at is None:
            continue
        weeks.add(_iso_week_key(published_at.astimezone(tz)))

    streak = streak_from_weeks(weeks, as_of)
    active = sorted(f"{y}-W{w:02d}" for y, w in weeks)
    return {
        "streak_weeks": streak,
        "weeks": active[-26:],
        "suggested_format": suggest_format(len(published_ats)),
    }
