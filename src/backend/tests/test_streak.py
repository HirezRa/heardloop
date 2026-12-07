"""Posting streak (#88) helpers."""

from heardloop.streak import FORMAT_KEYS, streak_from_weeks, suggest_format


def test_streak_from_weeks_consecutive() -> None:
    weeks = {(2026, 10), (2026, 11), (2026, 12)}
    assert streak_from_weeks(weeks, (2026, 12)) == 3
    assert streak_from_weeks(weeks, (2026, 13)) == 3  # current week empty -> last week
    assert streak_from_weeks(weeks, (2026, 14)) == 0
    assert streak_from_weeks(set(), (2026, 12)) == 0


def test_suggest_format_rotates() -> None:
    assert suggest_format(0) == FORMAT_KEYS[0]
    assert suggest_format(1) == FORMAT_KEYS[1]
    assert suggest_format(len(FORMAT_KEYS)) == FORMAT_KEYS[0]
