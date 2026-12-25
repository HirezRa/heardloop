"""'What worked' summaries (#90). No database."""

import uuid
from datetime import UTC, datetime

from heardloop.what_worked import MIN_MEASURED, Measured, Section, format_for_ai, summarize


def _m(rate: float, *, traits: tuple[str, ...] = (), media: str = "none", hour: int = 9) -> Measured:
    return Measured(
        post_id=uuid.uuid4(),
        published_at=datetime.now(UTC),
        snippet="Secret post text",
        impressions=1000,
        engagement_rate=rate,
        media_kind=media,
        local_hour=hour,
        traits=traits,
    )


def _section(measured: list[Measured], code: str | None = "IL") -> Section:
    return summarize(
        Section(audience_id=None, audience_code=code, time_zone="UTC", posts=len(measured), measured=measured)
    )


def test_below_the_minimum_there_is_nothing_to_say() -> None:
    s = _section([_m(0.05, traits=("question",)) for _ in range(MIN_MEASURED - 1)])
    assert not s.enough and s.lines == [] and s.top == []
    assert format_for_ai([s], 90) is None


def test_traits_media_and_hour_lines() -> None:
    measured = [
        _m(0.06, traits=("question",), media="image", hour=9),
        _m(0.05, traits=("question",), media="image", hour=10),
        _m(0.02, media="none", hour=15),
        _m(0.01, media="none", hour=16),
        _m(0.02, media="none", hour=17),
    ]
    s = _section(measured)
    assert s.enough
    kinds = {(line.kind, line.key) for line in s.lines}
    assert ("trait", "question") in kinds
    assert ("media", "image") in kinds
    assert ("hour", "9") in kinds  # 09:00-11:59 block
    question = next(line for line in s.lines if line.key == "question")
    assert question.posts == 2 and question.avg_engagement_rate == 0.055
    assert question.baseline_rate == round((0.02 + 0.01 + 0.02) / 3, 4)
    assert [round(m.engagement_rate, 2) for m in s.top] == [0.06, 0.05, 0.02]


def test_a_pattern_that_did_worse_is_not_listed() -> None:
    measured = [_m(0.01, traits=("emoji",)), _m(0.01, traits=("emoji",))] + [_m(0.05) for _ in range(3)]
    s = _section(measured)
    assert all(line.key != "emoji" for line in s.lines)


def test_a_single_post_is_not_a_pattern() -> None:
    measured = [_m(0.09, traits=("number",), media="video")] + [_m(0.02) for _ in range(4)]
    s = _section(measured)
    assert all(line.key not in ("number", "video") for line in s.lines)


def test_ai_text_has_numbers_and_never_post_text() -> None:
    measured = [_m(0.06, traits=("question",)), _m(0.05, traits=("question",))] + [_m(0.01) for _ in range(3)]
    text = format_for_ai([_section(measured), _section(measured, code=None)], 30)
    assert text is not None
    assert "worth testing" in text and "last 30 days" in text
    assert "Audience IL (5 measured posts)" in text and "Posts without an audience" in text
    assert "openings with a question: 5.5% average engagement over 2 posts, vs 1.0% for the rest" in text
    assert "Secret post text" not in text
