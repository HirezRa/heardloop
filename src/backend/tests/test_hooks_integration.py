"""Hook library and "3 hooks" (#85) against PostgreSQL. Needs TEST_DATABASE_URL."""

import asyncio
import os
import uuid
from datetime import UTC, datetime

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import create_async_engine

from heardloop.ai_assist import AssistError
from heardloop.api import routes_hooks
from heardloop.hooks import Suggestion
from heardloop.models import Post, PostHook, PostVersion
from tests.test_ai_assist_integration import ai_off, ai_on  # noqa: F401
from tests.test_auth_integration import World, login, world  # noqa: F401
from tests.test_metrics_integration import _published
from tests.test_posts_integration import _add_account, _base, _h

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

LONG = "Pricing lessons I learned the hard way. " + "and then " * 30


def _hooks(world: World) -> str:  # noqa: F811
    return f"/api/v1/workspaces/{world.workspace_id}/hooks"


def _metric(c: TestClient, world: World, pid: str, impressions: int, reactions: int) -> None:  # noqa: F811
    res = c.post(
        f"{_base(world)}/{pid}/metrics",
        json={"impressions": impressions, "reactions": reactions},
        headers=_h(c),
    )
    assert res.status_code == 201, res.text


async def _new_version(post_id: str, body: str) -> None:
    assert URL
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        author = (
            await conn.execute(
                select(PostVersion.author_id).where(PostVersion.post_id == uuid.UUID(post_id)).limit(1)
            )
        ).scalar_one()
        vid = uuid.uuid4()
        await conn.execute(
            PostVersion.__table__.insert().values(
                id=vid,
                post_id=uuid.UUID(post_id),
                body=body,
                media_ids=[],
                author_id=author,
                created_at=datetime.now(UTC),
            )
        )
        await conn.execute(update(Post).where(Post.id == uuid.UUID(post_id)).values(current_version_id=vid))
    await engine.dispose()


async def _stored(post_id: str) -> tuple[str, list[str]]:
    assert URL
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                select(PostHook.hook, PostHook.traits).where(PostHook.post_id == uuid.UUID(post_id))
            )
        ).one()
    await engine.dispose()
    return row[0], list(row[1])


def test_library_ranks_published_openings(ai_off: TestClient, world: World) -> None:  # noqa: F811
    acc = asyncio.run(_add_account(world))
    login(ai_off, "editor@example.com")
    good = _published(ai_off, world, acc, LONG, days_ago=5)
    weak = _published(ai_off, world, acc, "Why do 3 hires fail?", days_ago=4)
    _published(ai_off, world, acc, "Not measured yet", days_ago=1)
    _metric(ai_off, world, good, 1000, 80)
    _metric(ai_off, world, weak, 1000, 10)

    ai_off.cookies.clear()
    login(ai_off, "viewer@example.com")
    res = ai_off.get(_hooks(world))
    assert res.status_code == 200, res.text
    out = res.json()
    assert out["total"] == 3 and out["measured"] == 2
    assert [h["hook"] for h in out["hooks"]] == [
        "Pricing lessons I learned the hard way.",
        "Why do 3 hires fail?",
        "Not measured yet",
    ]
    assert out["hooks"][0]["traits"] == ["short"]
    assert out["hooks"][0]["engagement_rate"] == 0.08 and out["hooks"][0]["impressions"] == 1000
    assert out["hooks"][1]["traits"] == ["question", "number", "short"]
    assert out["hooks"][2]["engagement_rate"] is None
    assert len(ai_off.get(_hooks(world), params={"limit": 1}).json()["hooks"]) == 1
    assert ai_off.get(_hooks(world), params={"limit": 0}).status_code == 422

    # A new current version is extracted again.
    asyncio.run(_new_version(weak, "I changed the opening.\nAnd the rest."))
    ai_off.get(_hooks(world))
    assert asyncio.run(_stored(weak)) == (
        "I changed the opening.\nAnd the rest.",
        ["first_person", "short", "line_break"],
    )

    ai_off.cookies.clear()
    login(ai_off, "stranger@example.com")
    assert ai_off.get(_hooks(world)).status_code == 404


def test_suggest_needs_ai_and_write_access(ai_off: TestClient, world: World) -> None:  # noqa: F811
    login(ai_off, "editor@example.com")
    res = ai_off.post(f"{_hooks(world)}/suggest", json={"text": "A post"}, headers=_h(ai_off))
    assert res.status_code == 503 and res.json()["detail"] == "ai_not_configured"
    ai_off.cookies.clear()
    login(ai_off, "viewer@example.com")
    assert ai_off.post(f"{_hooks(world)}/suggest", json={"text": "A"}, headers=_h(ai_off)).status_code == 403


def test_suggest_shows_a_similar_past_hook(
    ai_on: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    acc = asyncio.run(_add_account(world))
    login(ai_on, "editor@example.com")
    past = _published(ai_on, world, acc, "Three pricing lessons from last year.", days_ago=6)
    _metric(ai_on, world, past, 500, 25)
    seen: dict[str, object] = {}

    async def fake(http, settings, text, *, profile_context=None):  # type: ignore[no-untyped-def]
        seen["text"] = text
        if text == "fail":
            raise AssistError("timeout")
        return [Suggestion("My pricing lessons", ()), Suggestion("Nothing in common", ())]

    monkeypatch.setattr(routes_hooks, "suggest_hooks", fake)
    url = f"{_hooks(world)}/suggest"
    res = ai_on.post(url, json={"text": "Draft about pricing"}, headers=_h(ai_on))
    assert res.status_code == 200, res.text
    first, second = res.json()["suggestions"]
    assert first["text"] == "My pricing lessons" and first["similar"]["post_id"] == past
    assert first["similar"]["engagement_rate"] == 0.05
    assert second["similar"] is None
    assert seen["text"] == "Draft about pricing"

    failed = ai_on.post(url, json={"text": "fail"}, headers=_h(ai_on))
    assert failed.status_code == 502 and failed.json()["detail"] == "ai_failed:timeout"
    assert ai_on.post(url, json={"text": "x" * 3001}, headers=_h(ai_on)).status_code == 422
    assert ai_on.post(url, json={"text": "a\x00b"}, headers=_h(ai_on)).status_code == 422
