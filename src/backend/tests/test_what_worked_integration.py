"""'What worked' in Reports and as assistant context (#90). Needs TEST_DATABASE_URL."""

import asyncio
import os

import pytest
from fastapi.testclient import TestClient

from heardloop.api import routes_posts
from tests.test_ai_assist_integration import ai_on  # noqa: F401
from tests.test_auth_integration import World, login, world  # noqa: F401
from tests.test_metrics_integration import _published
from tests.test_posts_integration import _add_account, _base, _h

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


def _url(world: World) -> str:  # noqa: F811
    return f"/api/v1/workspaces/{world.workspace_id}/reports/what-worked"


def _seed(c: TestClient, world: World, count: int, days_ago: float = 3) -> None:  # noqa: F811
    acc = asyncio.run(_add_account(world))
    for i in range(count):
        question = i < 2
        body = f"Why does pricing {i} fail?" if question else f"Pricing note {i}."
        pid = _published(c, world, acc, body, days_ago=days_ago + i * 0.1)
        reactions = 60 if question else 10
        res = c.post(
            f"{_base(world)}/{pid}/metrics",
            json={"impressions": 1000, "reactions": reactions},
            headers=_h(c),
        )
        assert res.status_code == 201, res.text


def test_not_enough_data_below_five_measured(ai_on: TestClient, world: World) -> None:  # noqa: F811
    login(ai_on, "editor@example.com")
    _seed(ai_on, world, 4)
    ai_on.cookies.clear()
    login(ai_on, "viewer@example.com")
    out = ai_on.get(_url(world)).json()
    assert out["days"] == 90 and out["min_measured"] == 5
    [section] = out["sections"]
    assert section["measured"] == 4 and section["enough"] is False
    assert section["lines"] == [] and section["top_posts"] == []
    assert ai_on.get(_url(world), params={"days": 60}).status_code == 422
    ai_on.cookies.clear()
    login(ai_on, "stranger@example.com")
    assert ai_on.get(_url(world)).status_code == 404


def test_sections_and_assistant_context(
    ai_on: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    login(ai_on, "editor@example.com")
    _seed(ai_on, world, 6)
    out = ai_on.get(_url(world), params={"days": 30}).json()
    [section] = out["sections"]
    assert section["enough"] is True and section["measured"] == 6
    question = next(
        line for line in section["lines"] if line["kind"] == "trait" and line["key"] == "question"
    )
    assert question["posts"] == 2 and question["avg_engagement_rate"] == 0.06
    assert question["baseline_rate"] == 0.01
    assert section["top_posts"][0]["engagement_rate"] == 0.06

    seen: list[str | None] = []

    async def fake(http, settings, idea, *, profile_context=None):  # type: ignore[no-untyped-def]
        seen.append(profile_context)
        return ["Which number?"]

    monkeypatch.setattr(routes_posts, "ask_questions", fake)
    ask = f"{_base(world)}/draft-questions"
    assert ai_on.post(ask, json={"idea": "An idea"}, headers=_h(ai_on)).status_code == 200
    assert seen[-1] is not None and "worth testing" in seen[-1]
    assert "openings with a question" in seen[-1]
    assert "pricing" not in seen[-1].lower()  # numbers and trait names only, never post text

    vp = f"/api/v1/workspaces/{world.workspace_id}/voice-profile"
    off = ai_on.put(vp, json={"voice": "Plain.", "share_what_worked": False}, headers=_h(ai_on))
    assert off.status_code == 200, off.text
    assert ai_on.post(ask, json={"idea": "An idea"}, headers=_h(ai_on)).status_code == 200
    assert seen[-1] is not None and "Plain." in seen[-1] and "worth testing" not in seen[-1]
