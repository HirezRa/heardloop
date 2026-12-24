"""Onboarding wizard (#84) endpoint and UI prefs against PostgreSQL. Needs TEST_DATABASE_URL."""

import os

import pytest
from fastapi.testclient import TestClient

from heardloop import voice_wizard
from heardloop.ai_assist import AssistError
from tests.test_ai_assist_integration import ai_off, ai_on  # noqa: F401
from tests.test_auth_integration import World, login, world  # noqa: F401
from tests.test_posts_integration import _h
from tests.test_voice_profile_integration import _audit_diffs

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

BODY = {
    "answers": {
        "audience": "Founders",
        "tone": "Plain",
        "topics": "pricing, hiring",
        "story": "12% less churn",
    },
    "samples": ["A post I wrote myself."],
}


def _url(world: World) -> str:  # noqa: F811
    return f"/api/v1/workspaces/{world.workspace_id}/voice-profile/wizard/draft"


def test_wizard_without_ai_returns_the_answers(ai_off: TestClient, world: World) -> None:  # noqa: F811
    login(ai_off, "viewer@example.com")
    assert ai_off.post(_url(world), json=BODY, headers=_h(ai_off)).status_code == 403

    ai_off.cookies.clear()
    login(ai_off, "editor@example.com")
    res = ai_off.post(_url(world), json=BODY, headers=_h(ai_off))
    assert res.status_code == 200
    out = res.json()
    assert out["source"] == "answers" and out["voice"] == "Plain" and out["audience"] == "Founders"
    assert out["topics"] == ["pricing", "hiring"] and out["story_bank"] == ["12% less churn"]
    # Nothing was stored or audited.
    profile = ai_off.get(f"/api/v1/workspaces/{world.workspace_id}/voice-profile").json()
    assert profile["is_empty"] is True
    assert _audit_diffs("voice_profile.updated") == []

    assert (
        ai_off.post(_url(world), json={**BODY, "samples": ["x"] * 4}, headers=_h(ai_off)).status_code == 422
    )
    bad = {"answers": {"tone": "x" * 1001}}
    assert ai_off.post(_url(world), json=bad, headers=_h(ai_off)).status_code == 422
    assert ai_off.post(_url(world), json={"answers": {"other": "x"}}, headers=_h(ai_off)).status_code == 422


def test_wizard_with_ai(ai_on: TestClient, world: World, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    seen: dict[str, object] = {}

    async def fake(http, settings, answers, samples):  # type: ignore[no-untyped-def]
        seen["answers"], seen["samples"] = answers, samples
        if samples == ["fail"]:
            raise AssistError("timeout")
        return voice_wizard.from_reply("## Voice\nCalm.\n## Topics\n- Sales", answers, samples)

    monkeypatch.setattr(voice_wizard, "draft_with_ai", fake)
    login(ai_on, "editor@example.com")
    res = ai_on.post(_url(world), json=BODY, headers=_h(ai_on))
    assert res.status_code == 200
    out = res.json()
    assert out["source"] == "ai" and out["voice"] == "Calm." and "Sales" in out["topics"]
    assert seen["samples"] == ["A post I wrote myself."]

    no_ai = ai_on.post(_url(world), json={**BODY, "use_ai": False}, headers=_h(ai_on))
    assert no_ai.json()["source"] == "answers"

    failed = ai_on.post(_url(world), json={**BODY, "samples": ["fail"]}, headers=_h(ai_on))
    assert failed.status_code == 502 and failed.json()["detail"] == "ai_failed:timeout"


def test_ui_prefs_remember_where_the_wizard_was_shown(ai_off: TestClient, world: World) -> None:  # noqa: F811
    login(ai_off, "editor@example.com")
    prefs = ai_off.get("/api/v1/auth/me/preferences").json()
    assert prefs["voice_wizard_seen"] == []
    body = {**prefs, "voice_wizard_seen": [str(world.workspace_id)]}
    saved = ai_off.put("/api/v1/auth/me/preferences", json=body, headers=_h(ai_off))
    assert saved.status_code == 200 and saved.json()["voice_wizard_seen"] == [str(world.workspace_id)]
    bad = {**prefs, "voice_wizard_seen": ["not-a-uuid"]}
    assert ai_off.put("/api/v1/auth/me/preferences", json=bad, headers=_h(ai_off)).status_code == 422
