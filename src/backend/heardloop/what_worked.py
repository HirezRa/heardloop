"""'What worked' (#90): patterns in the workspace's own numbers, per audience. No AI, no outside data.

Every line is a hint to test, never a rule: with a handful of posts per audience, patterns are guesses. A
section needs MIN_MEASURED measured posts; a line compares at least MIN_GROUP posts with MIN_GROUP others.
"""

from __future__ import annotations

import uuid
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from heardloop.hooks import TRAITS

MIN_MEASURED = 5
MIN_GROUP = 2
TOP_POSTS = 3
MAX_TRAIT_LINES = 3
HOUR_BLOCK = 3  # local hours are grouped 0-2, 3-5, ... so a few posts can still form a group


@dataclass(frozen=True, slots=True)
class Measured:
    """One published post with a measured engagement rate."""

    post_id: uuid.UUID
    published_at: datetime
    snippet: str
    impressions: int
    engagement_rate: float
    media_kind: str
    local_hour: int
    traits: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class Line:
    kind: str  # trait | media | hour
    key: str  # a trait key, a media kind, or the first hour of the block
    posts: int
    avg_engagement_rate: float
    baseline_rate: float  # the other measured posts of the section


@dataclass(slots=True)
class Section:
    audience_id: uuid.UUID | None
    audience_code: str | None
    time_zone: str
    posts: int  # published in the period
    measured: list[Measured] = field(default_factory=list)
    lines: list[Line] = field(default_factory=list)

    @property
    def enough(self) -> bool:
        return len(self.measured) >= MIN_MEASURED

    @property
    def top(self) -> list[Measured]:
        if not self.enough:
            return []
        return sorted(self.measured, key=lambda m: (m.engagement_rate, m.impressions), reverse=True)[
            :TOP_POSTS
        ]


def _avg(values: Iterable[float]) -> float:
    items = list(values)
    return round(sum(items) / len(items), 4) if items else 0.0


def _compare(kind: str, key: str, group: Sequence[Measured], rest: Sequence[Measured]) -> Line | None:
    if len(group) < MIN_GROUP or len(rest) < MIN_GROUP:
        return None
    with_rate = _avg(m.engagement_rate for m in group)
    without = _avg(m.engagement_rate for m in rest)
    if with_rate <= without:
        return None
    return Line(kind=kind, key=key, posts=len(group), avg_engagement_rate=with_rate, baseline_rate=without)


def _best_group(kind: str, groups: dict[str, list[Measured]], everyone: Sequence[Measured]) -> Line | None:
    lines = []
    for key, group in groups.items():
        rest = [m for m in everyone if m not in group]
        line = _compare(kind, key, group, rest)
        if line is not None:
            lines.append(line)
    if not lines:
        return None
    return max(lines, key=lambda line: (line.avg_engagement_rate - line.baseline_rate, line.posts))


def summarize(section: Section) -> Section:
    """Fill `section.lines` from its measured posts. Nothing below MIN_MEASURED."""
    section.lines = []
    if not section.enough:
        return section
    measured = section.measured
    traits = []
    for trait in TRAITS:
        group = [m for m in measured if trait in m.traits]
        line = _compare("trait", trait, group, [m for m in measured if trait not in m.traits])
        if line is not None:
            traits.append(line)
    traits.sort(key=lambda line: (line.avg_engagement_rate - line.baseline_rate, line.posts), reverse=True)
    section.lines.extend(traits[:MAX_TRAIT_LINES])

    by_media: dict[str, list[Measured]] = defaultdict(list)
    by_hour: dict[str, list[Measured]] = defaultdict(list)
    for m in measured:
        by_media[m.media_kind].append(m)
        by_hour[str(m.local_hour - m.local_hour % HOUR_BLOCK)].append(m)
    for kind, groups in (("media", by_media), ("hour", by_hour)):
        line = _best_group(kind, groups, measured)
        if line is not None:
            section.lines.append(line)
    return section


def _percent(rate: float) -> str:
    return f"{rate * 100:.1f}%"


def _describe(line: Line) -> str:
    if line.kind == "trait":
        subject = {
            "question": "openings with a question",
            "number": "openings with a number",
            "first_person": "openings in the first person",
            "short": "short openings (80 characters or less)",
            "line_break": "openings with a line break",
            "emoji": "openings with an emoji",
        }.get(line.key, line.key)
    elif line.kind == "media":
        subject = {
            "none": "text-only posts",
            "image": "posts with an image",
            "video": "posts with a video",
        }.get(line.key, "posts with a link")
    else:
        start = int(line.key)
        subject = f"posts published {start:02d}:00-{start + HOUR_BLOCK - 1:02d}:59 local time"
    return (
        f"{subject}: {_percent(line.avg_engagement_rate)} average engagement over {line.posts} posts, "
        f"vs {_percent(line.baseline_rate)} for the rest"
    )


def format_for_ai(sections: Sequence[Section], days: int) -> str | None:
    """Evidence for the assistant: numbers and trait names only, never post text."""
    parts = []
    for s in sections:
        if not s.enough or not s.lines:
            continue
        name = f"Audience {s.audience_code}" if s.audience_code else "Posts without an audience"
        rows = "\n".join(f"  - {_describe(line)}" for line in s.lines)
        parts.append(f"- {name} ({len(s.measured)} measured posts):\n{rows}")
    if not parts:
        return None
    return (
        f"What worked for this writer in the last {days} days (worth testing, not rules; small samples). "
        "Use it only as a hint for structure; never quote these numbers in the post:\n" + "\n".join(parts)
    )
