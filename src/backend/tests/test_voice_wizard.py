"""Onboarding wizard (#84): answers and model replies -> profile draft, without a model or database."""

import asyncio
from types import SimpleNamespace
from typing import Any

import pytest

from heardloop import ai_assist, voice_wizard
from heardloop.ai_assist import AssistError

ANSWERS = {
    "audience": "Founders of small B2B teams",
    "goal": "Readers try one idea the same week",
    "tone": "Plain, short sentences",
    "topics": "pricing, hiring; Pricing\nonboarding",
    "avoid": "synergy, game changer",
    "story": "We cut churn by 12% in 2025",
}


def test_from_answers_keeps_answers_as_they_are() -> None:
    d = voice_wizard.from_answers(ANSWERS)
    assert d.source == "answers"
    assert d.voice == "Plain, short sentences\nReaders try one idea the same week"
    assert d.audience == "Founders of small B2B teams"
    assert d.topics == ["pricing", "hiring", "onboarding"]
    assert d.never_say == ["synergy", "game changer"]
    assert d.story_bank == ["We cut churn by 12% in 2025"]


def test_from_answers_empty() -> None:
    d = voice_wizard.from_answers({})
    assert (d.voice, d.audience, d.topics, d.never_say, d.story_bank) == ("", "", [], [], [])


def test_split_list_caps_and_drops_long_items() -> None:
    items = ",".join(f"t{i}" for i in range(60)) + "," + "x" * 81
    out = voice_wizard.split_list(items, cap=40, max_len=80)
    assert len(out) == 40 and "x" * 81 not in out


def test_parse_sections_ignores_text_outside_headings() -> None:
    raw = (
        "<think>x</think>Sure!\n## Voice\nShort lines.\n**Direct.**\n"
        "## Audience:\nFounders\n### Topics\n- a\n- b\n## Never say\n"
    )
    parts = voice_wizard.parse_sections(raw)
    assert parts == {
        "voice": "Short lines.\n**Direct.**",
        "audience": "Founders",
        "topics": "- a\n- b",
        "never say": "",
    }


def test_from_reply_merges_lists_and_never_invents_stories() -> None:
    raw = (
        "## Voice\n**Calm**, short.\n## Audience\nFounders.\n"
        "## Topics\n- Pricing\n- Culture\n## Never say\n- leverage"
    )
    d = voice_wizard.from_reply(raw, ANSWERS, ["My own post."])
    assert d.source == "ai" and d.voice == "Calm, short." and d.audience == "Founders."
    assert d.topics == ["pricing", "hiring", "onboarding", "Culture"]
    assert d.never_say == ["synergy", "game changer", "leverage"]
    assert d.story_bank == ["We cut churn by 12% in 2025"]


def test_from_reply_falls_back_to_answers_for_missing_sections() -> None:
    d = voice_wizard.from_reply("## Topics\n- Sales", ANSWERS, [])
    assert d.voice == voice_wizard.from_answers(ANSWERS).voice
    assert "Sales" in d.topics


def test_build_messages_fences_data_and_caps_samples() -> None:
    msgs = voice_wizard.build_messages(ANSWERS, ["one", "two", "three", "four", "  "])
    system, user = msgs
    assert "## Voice" in system["content"]
    assert "Text 3:\nthree" in user["content"] and "four" not in user["content"]
    assert "audience: Founders of small B2B teams" in user["content"]


def _settings() -> SimpleNamespace:
    return SimpleNamespace(ai_configured=True, ai_timeout_seconds=5)


def test_draft_with_ai_uses_low_temperature(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[Any] = []

    async def fake(http, settings, messages, *, timeout_seconds=None, temperature=None):  # type: ignore[no-untyped-def]
        seen.append(temperature)
        return "## Voice\nShort."

    monkeypatch.setattr(ai_assist, "_complete", fake)
    d = asyncio.run(voice_wizard.draft_with_ai(None, _settings(), ANSWERS, []))  # type: ignore[arg-type]
    assert d.voice == "Short." and seen == [0.2]


def test_draft_with_ai_without_sections_is_empty(monkeypatch: pytest.MonkeyPatch) -> None:
    async def fake(http, settings, messages, *, timeout_seconds=None, temperature=None):  # type: ignore[no-untyped-def]
        return "I cannot help with that."

    monkeypatch.setattr(ai_assist, "_complete", fake)
    with pytest.raises(AssistError) as exc:
        asyncio.run(voice_wizard.draft_with_ai(None, _settings(), ANSWERS, []))  # type: ignore[arg-type]
    assert exc.value.code == "empty"
