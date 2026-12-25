"""The context passed to the writing assistant: the voice profile plus, if allowed, 'what worked' (#90)."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from heardloop.api.routes_metrics import what_worked_sections
from heardloop.voice_profile import format_ai_context, load_profile, view_from_row
from heardloop.what_worked import format_for_ai

WHAT_WORKED_DAYS = 90


async def assistant_context(db: AsyncSession, workspace_id: uuid.UUID) -> str | None:
    """Private notes are never included; 'what worked' only when the profile's toggle allows it."""
    view = view_from_row(await load_profile(db, workspace_id))
    parts = [format_ai_context(view)]
    if view.share_what_worked:
        sections = await what_worked_sections(db, workspace_id, WHAT_WORKED_DAYS)
        parts.append(format_for_ai(sections, WHAT_WORKED_DAYS))
    joined = "\n\n".join(p for p in parts if p)
    return joined or None
