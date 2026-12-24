"""Ask before write (#83) endpoints against PostgreSQL. Needs TEST_DATABASE_URL."""

import os

import pytest
from fastapi.testclient import TestClient

from heardloop.ai_assist import AssistError, AssistResult
from heardloop.api import routes_posts
from tests.test_ai_assist_integration import ai_off, ai_on  # noqa: F401
from tests.test_auth_integration import World, login, world  # noqa: F401
from tests.test_posts_integration import _base, _h
from tests.test_voice_profile_integration import _audit_diffs

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


def _story_url(world: World) -> str:  # noqa: F811
    return f"/api/v1/workspaces/{world.workspace_id}/voice-profile/story-bank"


def test_draft_endpoints_are_off_without_ai(ai_off: TestClient, world: World) -> None:  # noqa: F811
    login(ai_off, "editor@example.com")
    q = ai_off.post(f"{_base(world)}/draft-questions", json={"idea": "Hi"}, headers=_h(ai_off))
    d = ai_off.post(f"{_base(world)}/draft-from-idea", json={"idea": "Hi"}, headers=_h(ai_off))
    assert q.status_code == d.status_code == 503
    assert q.json()["detail"] == d.json()["detail"] == "ai_not_configured"


def test_draft_questions_and_draft_from_idea(
    ai_on: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    seen: dict[str, object] = {}

    async def fake_questions(http, settings, idea, *, profile_context=None):  # type: ignore[no-untyped-def]
        if idea == "fail":
            raise AssistError("timeout")
        return ["What was the result?", "When?"]

    async def fake_draft(http, settings, idea, answers, tone, *, profile_context=None):  # type: ignore[no-untyped-def]
        seen["answers"] = answers
        seen["tone"] = tone
        return AssistResult(text=f"Draft: {idea}", hashtags=[])

    monkeypatch.setattr(routes_posts, "ask_questions", fake_questions)
    monkeypatch.setattr(routes_posts, "draft_from_idea", fake_draft)
    q_url = f"{_base(world)}/draft-questions"
    d_url = f"{_base(world)}/draft-from-idea"

    login(ai_on, "viewer@example.com")
    assert ai_on.post(q_url, json={"idea": "Hi"}, headers=_h(ai_on)).status_code == 403
    assert ai_on.post(d_url, json={"idea": "Hi"}, headers=_h(ai_on)).status_code == 403

    ai_on.cookies.clear()
    login(ai_on, "editor@example.com")
    res = ai_on.post(q_url, json={"idea": "Our launch"}, headers=_h(ai_on))
    assert res.status_code == 200 and res.json() == {"questions": ["What was the result?", "When?"]}
    failed = ai_on.post(q_url, json={"idea": "fail"}, headers=_h(ai_on))
    assert failed.status_code == 502 and failed.json()["detail"] == "ai_failed:timeout"

    body = {
        "idea": "Our launch",
        "answers": [{"question": "What was the result?", "answer": "40 signups"}, {"question": "When?"}],
        "tone": "friendly",
    }
    res = ai_on.post(d_url, json=body, headers=_h(ai_on))
    assert res.status_code == 200 and res.json()["text"] == "Draft: Our launch"
    assert seen["answers"] == [("What was the result?", "40 signups"), ("When?", "")]
    assert str(seen["tone"]) == "friendly"

    too_many = {**body, "answers": [{"question": "Q?"}] * 4}
    assert ai_on.post(d_url, json=too_many, headers=_h(ai_on)).status_code == 422
    assert ai_on.post(d_url, json={"idea": "x" * 3001}, headers=_h(ai_on)).status_code == 422
    assert ai_on.post(q_url, json={"idea": "a\x00b"}, headers=_h(ai_on)).status_code == 422


def test_story_bank_add_dedupes_caps_and_audits_field_names_only(
    ai_on: TestClient,  # noqa: F811
    world: World,  # noqa: F811
) -> None:
    url = _story_url(world)
    login(ai_on, "viewer@example.com")
    assert ai_on.post(url, json={"item": "x"}, headers=_h(ai_on)).status_code == 403

    ai_on.cookies.clear()
    login(ai_on, "editor@example.com")
    item = "What was the result?\n40 signups in the first week"
    res = ai_on.post(url, json={"item": item}, headers=_h(ai_on))
    assert res.status_code == 200 and res.json()["story_bank"] == [item]
    again = ai_on.post(url, json={"item": item.upper()}, headers=_h(ai_on))
    assert again.status_code == 200 and again.json()["story_bank"] == [item]
    assert ai_on.post(url, json={"item": "   "}, headers=_h(ai_on)).status_code == 422
    assert ai_on.post(url, json={"item": "y" * 2001}, headers=_h(ai_on)).status_code == 422

    for i in range(49):
        assert ai_on.post(url, json={"item": f"story {i}"}, headers=_h(ai_on)).status_code == 200
    full = ai_on.post(url, json={"item": "one more"}, headers=_h(ai_on))
    assert full.status_code == 422 and full.json()["detail"] == "story_bank_full"

    diffs = _audit_diffs("voice_profile.updated")
    assert len(diffs) == 50
    assert all(d == {"fields": ["story_bank"]} for d in diffs)
    assert "signups" not in repr(diffs)
