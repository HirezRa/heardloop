"""Hook extraction, traits, similarity and suggestion parsing (#85). No database."""

import uuid
from datetime import UTC, datetime

from heardloop.api.routes_hooks import closest
from heardloop.api.schemas import HookOut
from heardloop.hooks import SEE_MORE_AT, extract_hook, hook_traits, parse_suggestions, similarity

HEBREW_I = "\u05d0\u05e0\u05d9"


def test_short_post_is_its_own_hook() -> None:
    assert extract_hook("  One line post.  ") == "One line post."
    assert extract_hook(None) == ""
    assert extract_hook("A\r\n\r\n\r\nB") == "A\nB"


def test_long_post_cuts_at_the_last_break_in_the_preview() -> None:
    body = "First sentence here. Second one!" + " word" * 60
    assert extract_hook(body) == "First sentence here. Second one!"
    lines = "Line one\nLine two" + " more" * 60
    assert extract_hook(lines) == "Line one"


def test_long_post_without_a_break_is_cut_at_a_word() -> None:
    body = "word " * 100
    hook = extract_hook(body)
    assert hook.endswith("\u2026") and len(hook) <= SEE_MORE_AT + 1
    assert not hook[:-1].endswith(" ")
    assert extract_hook("x" * 300) == "x" * SEE_MORE_AT + "\u2026"


def test_hebrew_sof_pasuq_and_ellipsis_count_as_sentence_ends() -> None:
    learned = "\u05dc\u05de\u05d3\u05ea\u05d9"
    body = f"{HEBREW_I} {learned}\u05c3" + f" {learned}" * 60
    assert extract_hook(body) == f"{HEBREW_I} {learned}\u05c3"
    assert extract_hook("Wait\u2026" + " more" * 60) == "Wait\u2026"


def test_traits_are_fixed_keys_in_order() -> None:
    assert hook_traits("") == []
    assert hook_traits("I lost 3 clients in a week?") == ["question", "number", "first_person", "short"]
    assert hook_traits(f"{HEBREW_I} \u05dc\u05de\u05d3\u05ea\u05d9") == ["first_person", "short"]
    assert hook_traits("Big news \U0001f680\nRead on") == ["short", "line_break", "emoji"]
    assert "short" not in hook_traits("a" * 81)
    assert "first_person" not in hook_traits("Ideas matter")


def test_similarity_prefers_shared_words() -> None:
    assert similarity("pricing mistakes", "three pricing mistakes") > similarity("pricing mistakes", "hiring")
    assert similarity("pricing", "hiring") == 0
    assert similarity("Why?", "How?") == 0  # a shared trait alone is not enough
    assert similarity("Why pricing?", "Pricing why?") > similarity("Why pricing", "Pricing why?")


def _hook(text: str, rate: float | None) -> HookOut:
    return HookOut(
        post_id=uuid.uuid4(),
        hook=text,
        traits=[],
        published_at=datetime.now(UTC),
        impressions=100 if rate is not None else None,
        engagement_rate=rate,
    )


def test_closest_needs_a_measured_and_similar_hook() -> None:
    library = [
        _hook("Pricing is hard", None),
        _hook("Pricing lessons", 0.02),
        _hook("Pricing lessons learned", 0.05),
        _hook("Hiring tips", 0.09),
    ]
    pick = closest("Three pricing lessons", library)
    assert pick is not None and pick.hook == "Pricing lessons"
    assert closest("Nothing alike", [_hook("Pricing", 0.1)]) is None
    assert closest("Pricing", [_hook("Pricing", None)]) is None


def test_parse_suggestions_cleans_and_caps() -> None:
    raw = '<think>x</think>\n1. "First hook"\n- Second hook\n\n* Third hook\nFourth hook'
    out = parse_suggestions(raw, "A post about hooks")
    assert [s.text for s in out] == ["First hook", "Second hook", "Third hook"]
    long = parse_suggestions("y" * 500, "post")
    assert len(long[0].text) <= SEE_MORE_AT
    assert parse_suggestions("```\n```", "post") == []
