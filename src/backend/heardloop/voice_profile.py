"""Workspace voice/context profile helpers (#81). Never put private notes in AI prompts or logs."""

from __future__ import annotations

import re
from dataclasses import dataclass

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from heardloop.models import WorkspaceVoiceProfile
from heardloop.timeutil import utcnow

MAX_VOICE_CHARS = 10_000
MAX_AUDIENCE_CHARS = 10_000
MAX_PRIVATE_NOTES_CHARS = 10_000
MAX_STORY_ITEMS = 50
MAX_STORY_ITEM_CHARS = 2_000
MAX_TOPICS = 40
MAX_TOPIC_CHARS = 80
MAX_NEVER_SAY = 100
MAX_NEVER_SAY_CHARS = 64

_NUMBER_TOKEN = re.compile(r"(?<![\w])(\d+(?:[.,]\d+)?)(?![\w])")


@dataclass(frozen=True)
class VoiceProfileView:
    voice: str
    audience: str
    story_bank: list[str]
    topics: list[str]
    never_say: list[str]
    private_notes: str
    share_what_worked: bool
    is_empty: bool
    updated_at: str | None


def empty_view() -> VoiceProfileView:
    return VoiceProfileView(
        voice="",
        audience="",
        story_bank=[],
        topics=[],
        never_say=[],
        private_notes="",
        share_what_worked=True,
        is_empty=True,
        updated_at=None,
    )


def is_profile_empty(
    *,
    voice: str,
    audience: str,
    story_bank: list[str],
    topics: list[str],
    never_say: list[str],
) -> bool:
    """AI-facing fields only; private notes alone do not count as a filled profile."""
    return not (
        voice.strip()
        or audience.strip()
        or any(s.strip() for s in story_bank)
        or any(t.strip() for t in topics)
        or any(w.strip() for w in never_say)
    )


def view_from_row(row: WorkspaceVoiceProfile | None) -> VoiceProfileView:
    if row is None:
        return empty_view()
    voice = row.voice or ""
    audience = row.audience or ""
    story = list(row.story_bank or [])
    topics = list(row.topics or [])
    never = list(row.never_say or [])
    return VoiceProfileView(
        voice=voice,
        audience=audience,
        story_bank=story,
        topics=topics,
        never_say=never,
        private_notes=row.private_notes or "",
        share_what_worked=bool(row.share_what_worked),
        is_empty=is_profile_empty(
            voice=voice, audience=audience, story_bank=story, topics=topics, never_say=never
        ),
        updated_at=row.updated_at.isoformat() if row.updated_at else None,
    )


async def load_profile(db: AsyncSession, workspace_id) -> WorkspaceVoiceProfile | None:
    return (
        await db.execute(
            select(WorkspaceVoiceProfile).where(WorkspaceVoiceProfile.workspace_id == workspace_id)
        )
    ).scalar_one_or_none()


async def get_or_create_profile(db: AsyncSession, workspace_id) -> WorkspaceVoiceProfile:
    row = await load_profile(db, workspace_id)
    if row is not None:
        return row
    row = WorkspaceVoiceProfile(workspace_id=workspace_id, updated_at=utcnow())
    db.add(row)
    await db.flush()
    return row


def story_bank_numbers(story_bank: list[str]) -> list[str]:
    """Distinct number tokens from story-bank items (for the pre-publish check)."""
    found: list[str] = []
    seen: set[str] = set()
    for item in story_bank:
        for m in _NUMBER_TOKEN.finditer(item):
            token = m.group(1)
            key = token.replace(",", ".")
            if key in seen:
                continue
            seen.add(key)
            found.append(token)
    return found


def format_ai_context(view: VoiceProfileView) -> str | None:
    """Context block for assist prompts. Omits private notes entirely."""
    parts: list[str] = []
    if view.voice.strip():
        parts.append(f"Voice:\n{view.voice.strip()}")
    if view.audience.strip():
        parts.append(f"Audience:\n{view.audience.strip()}")
    stories = [s.strip() for s in view.story_bank if s.strip()]
    if stories:
        parts.append("Story bank (true facts only):\n- " + "\n- ".join(stories))
    topics = [t.strip() for t in view.topics if t.strip()]
    if topics:
        parts.append("Topics: " + ", ".join(topics))
    never = [w.strip() for w in view.never_say if w.strip()]
    if never:
        parts.append("Never say: " + ", ".join(never))
    if not parts:
        return None
    return "Writer profile (follow this; do not invent facts outside the story bank):\n" + "\n\n".join(parts)


def audit_field_names(
    *,
    before: VoiceProfileView,
    after: VoiceProfileView,
) -> dict[str, bool]:
    """Field names that changed — never values (privacy)."""
    changed: dict[str, bool] = {}
    if before.voice != after.voice:
        changed["voice"] = True
    if before.audience != after.audience:
        changed["audience"] = True
    if before.story_bank != after.story_bank:
        changed["story_bank"] = True
    if before.topics != after.topics:
        changed["topics"] = True
    if before.never_say != after.never_say:
        changed["never_say"] = True
    if before.private_notes != after.private_notes:
        changed["private_notes"] = True
    if before.share_what_worked != after.share_what_worked:
        changed["share_what_worked"] = True
    return changed
