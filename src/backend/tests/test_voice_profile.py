"""Voice profile helpers (#81) — no DB."""

from heardloop.voice_profile import (
    format_ai_context,
    is_profile_empty,
    story_bank_numbers,
    view_from_row,
)


def test_empty_and_format_omits_private_notes() -> None:
    assert is_profile_empty(voice="", audience="", story_bank=[], topics=[], never_say=[])
    assert not is_profile_empty(voice="calm", audience="", story_bank=[], topics=[], never_say=[])
    view = view_from_row(None)
    assert view.is_empty
    assert format_ai_context(view) is None


def test_ai_context_includes_fields_not_private() -> None:
    from datetime import UTC, datetime
    from types import SimpleNamespace

    row = SimpleNamespace(
        voice="direct",
        audience="founders",
        story_bank=["Closed 12 deals"],
        topics=["sales"],
        never_say=["synergy"],
        private_notes="SECRET never send",
        share_what_worked=True,
        updated_at=datetime(2026, 12, 8, tzinfo=UTC),
    )
    view = view_from_row(row)  # type: ignore[arg-type]
    ctx = format_ai_context(view)
    assert ctx is not None
    assert "direct" in ctx
    assert "founders" in ctx
    assert "12 deals" in ctx
    assert "sales" in ctx
    assert "synergy" in ctx
    assert "SECRET" not in ctx


def test_story_bank_numbers() -> None:
    assert story_bank_numbers(["Closed 12 deals in 2024", "margin 3.5%"]) == ["12", "2024", "3.5"]
