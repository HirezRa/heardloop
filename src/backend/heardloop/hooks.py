"""Hook library (#85): the opening of published posts, extracted without AI, plus "3 hooks" suggestions.

The cut is the editor's pre-publish rule (#80): LinkedIn folds a post at about 210 characters, and the hook
is the preview up to its last line break or sentence end.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass

import httpx
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from heardloop import ai_assist
from heardloop.ai_assist import AiSettingsLike, AssistError
from heardloop.domain.workflow import PostStatus
from heardloop.models import Post, PostHook, PostVersion
from heardloop.timeutil import utcnow

SEE_MORE_AT = 210
MAX_HOOK_CHARS = 400
SUGGESTIONS = 3
TRAITS = ("question", "number", "first_person", "short", "line_break", "emoji")
SHORT_HOOK = 80

# Line break or sentence end: . ! ? ellipsis, Hebrew sof pasuq, ideographic full stop.
_BREAK = re.compile(r"[\n.!?\u2026\u05c3\u3002]")
_BLANK_LINES = re.compile(r"\n\s*\n+")
_SPACES = re.compile(r"[ \t\u00a0]+")
_NUMBER = re.compile(r"\d")
_EMOJI = re.compile(r"[\U0001f300-\U0001faff\u2600-\u27bf]")
# "I", "I'm", "I've", "My", "We"; Hebrew "ani" / "anachnu" (I / we).
_FIRST_PERSON = re.compile(
    r"^(?:i\b|i['\u2019](?:m|ve|d|ll)\b|my\b|we\b|\u05d0\u05e0\u05d9|\u05d0\u05e0\u05d7\u05e0\u05d5)",
    re.IGNORECASE,
)
_WORD = re.compile(r"[^\W_]{2,}", re.UNICODE)

_TASK = (
    "Write three different openings (hooks) for the LinkedIn post. Each opening is one or two short "
    "sentences that make a reader click 'see more'; each must stay under 200 characters. Use only facts "
    "from the post and keep its language. Do not add hashtags, emojis or quotation marks. Reply with the "
    "three openings only, one per line, with no numbering and no other text."
)


def extract_hook(body: str | None) -> str:
    """The text before "see more": the whole post when it is short, else the preview up to its last break."""
    text = (body or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    chars = list(text)
    if len(chars) > SEE_MORE_AT:
        preview = "".join(chars[:SEE_MORE_AT])
        ends = [m.start() for m in _BREAK.finditer(preview)]
        if ends:
            at = ends[-1]
            text = preview[:at] if preview[at] == "\n" else preview[: at + 1]
        else:
            space = preview.rfind(" ")
            text = (preview[:space] if space > 0 else preview).rstrip() + "\u2026"
    text = _BLANK_LINES.sub("\n", text)
    text = "\n".join(_SPACES.sub(" ", line).strip() for line in text.split("\n"))
    return text.strip()[:MAX_HOOK_CHARS]


def hook_traits(hook: str) -> list[str]:
    """Fixed trait keys, in TRAITS order, so the UI can label them and reports can count them."""
    if not hook:
        return []
    found = {
        "question": "?" in hook,
        "number": bool(_NUMBER.search(hook)),
        "first_person": bool(_FIRST_PERSON.match(hook)),
        "short": len(hook) <= SHORT_HOOK,
        "line_break": "\n" in hook,
        "emoji": bool(_EMOJI.search(hook)),
    }
    return [t for t in TRAITS if found[t]]


async def sync_hooks(db: AsyncSession, workspace_id: uuid.UUID) -> None:
    """Extract hooks for published posts that have none yet or whose text changed. Caller commits."""
    rows = (
        await db.execute(
            select(Post.id, Post.current_version_id, PostVersion.body)
            .join(PostVersion, PostVersion.id == Post.current_version_id, isouter=True)
            .join(PostHook, PostHook.post_id == Post.id, isouter=True)
            .where(
                Post.workspace_id == workspace_id,
                Post.status == PostStatus.PUBLISHED,
                PostHook.version_id.is_distinct_from(Post.current_version_id),
            )
        )
    ).all()
    now = utcnow()
    for post_id, version_id, body in rows:
        hook = extract_hook(body)
        values = {"version_id": version_id, "hook": hook, "traits": hook_traits(hook), "updated_at": now}
        await db.execute(
            pg_insert(PostHook)
            .values(post_id=post_id, workspace_id=workspace_id, **values)
            .on_conflict_do_update(index_elements=[PostHook.post_id], set_=values)
        )


def _words(text: str) -> set[str]:
    return {w.casefold() for w in _WORD.findall(text)}


def similarity(a: str, b: str) -> float:
    """Word overlap (Jaccard) plus a small bonus per shared trait. 0 without a shared word."""
    wa, wb = _words(a), _words(b)
    shared = wa & wb
    if not shared:
        return 0.0
    traits = set(hook_traits(a)) & set(hook_traits(b))
    return round(len(shared) / len(wa | wb) + 0.05 * len(traits), 4)


@dataclass(frozen=True, slots=True)
class Suggestion:
    text: str
    foreign_words: tuple[str, ...]


def build_messages(text: str, profile_context: str | None) -> list[dict[str, str]]:
    return ai_assist._fenced_messages(
        ai_assist._system(_TASK, None, profile_context), "Post", text[: ai_assist.MAX_INPUT_CHARS]
    )


def parse_suggestions(raw: str, text: str) -> list[Suggestion]:
    out: list[Suggestion] = []
    for line in ai_assist.parse_lines(raw, limit=SUGGESTIONS, max_chars=SEE_MORE_AT):
        cleaned = ai_assist.clean_output(line, text)
        value = (cleaned.text or "").strip()
        if value:
            out.append(Suggestion(text=value, foreign_words=cleaned.foreign_words))
    return out


async def suggest_hooks(
    http: httpx.AsyncClient,
    settings: AiSettingsLike,
    text: str,
    *,
    profile_context: str | None = None,
) -> list[Suggestion]:
    if not settings.ai_configured:
        raise AssistError("not_configured")
    raw = await ai_assist._run(
        "hooks",
        ai_assist._complete(http, settings, build_messages(text, profile_context), temperature=0.4),
        settings,
    )
    found = parse_suggestions(raw, text)
    if not found:
        raise AssistError("empty")
    return found
