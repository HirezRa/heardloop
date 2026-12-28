"""Post list search, filters, keyset paging and counts. Needs TEST_DATABASE_URL."""

import asyncio
import os
import uuid
from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heardloop.domain.workflow import PostStatus
from heardloop.models import Post, PostVersion, User
from tests.test_auth_integration import World, client, login, world  # noqa: F401
from tests.test_posts_integration import _add_account, _base, _create, _h

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

START = datetime(2026, 1, 1, tzinfo=UTC)


async def _seed(
    world: World,  # noqa: F811
    rows: list[tuple[PostStatus, str, datetime]],
    account_id: uuid.UUID | None = None,
) -> list[str]:
    assert URL
    engine = create_async_engine(URL)
    ids: list[str] = []
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        author = (await db.execute(select(User.id).where(User.email == "editor@example.com"))).scalar_one()
        posts = [
            Post(
                workspace_id=world.workspace_id,
                account_id=None if st is PostStatus.IDEA else account_id,
                status=st,
                created_at=when,
                updated_at=when,
            )
            for st, _, when in rows
        ]
        db.add_all(posts)
        await db.flush()
        versions = [
            PostVersion(post_id=p.id, body=body, author_id=author, created_at=when)
            for p, (_, body, when) in zip(posts, rows, strict=True)
        ]
        db.add_all(versions)
        await db.flush()
        for p, v in zip(posts, versions, strict=True):
            p.current_version_id = v.id
            ids.append(str(p.id))
        await db.commit()
    await engine.dispose()
    return ids


def test_older_draft_is_found_behind_many_ideas(client: TestClient, world: World) -> None:  # noqa: F811
    acc = asyncio.run(_add_account(world))
    rows = [(PostStatus.DRAFT, "Quarterly Pricing review", START)]
    rows += [(PostStatus.IDEA, f"Idea {i}", START + timedelta(minutes=i + 1)) for i in range(120)]
    draft = asyncio.run(_seed(world, rows, acc))[0]
    login(client, "viewer@example.com")
    url = _base(world)

    tab = client.get(url, params={"exclude_ideas": "true", "limit": 100}).json()
    assert [p["id"] for p in tab] == [draft]
    found = client.get(url, params={"q": "  pricing ", "limit": 100}).json()
    assert [p["id"] for p in found] == [draft]
    both = client.get(url, params={"q": "PRICING", "exclude_ideas": "true", "status": "draft"}).json()
    assert [p["id"] for p in both] == [draft]

    counts = client.get(f"{url}/counts").json()
    assert counts["total"] == 121
    assert counts["counts"]["draft"] == 1 and counts["counts"]["idea"] == 120
    assert counts["counts"]["published"] == 0
    searched = client.get(f"{url}/counts", params={"q": "pricing"}).json()
    assert searched["total"] == 1 and searched["counts"]["draft"] == 1
    no_ideas = client.get(f"{url}/counts", params={"exclude_ideas": "true"}).json()
    assert no_ideas["total"] == 1 and no_ideas["counts"]["idea"] == 0

    client.cookies.clear()
    login(client, "stranger@example.com")
    assert client.get(f"{url}/counts").status_code == 404


def test_search_matches_wildcards_literally(client: TestClient, world: World) -> None:  # noqa: F811
    bodies = [
        "Growth 100% this year",
        "Growth 1000 this year",
        "Use a_b here",
        "Use axb here",
        "C:\\temp",
        "C:temp",
    ]
    asyncio.run(_seed(world, [(PostStatus.IDEA, b, START) for b in bodies]))
    login(client, "editor@example.com")

    def search(q: str) -> list[str]:
        res = client.get(_base(world), params={"q": q})
        assert res.status_code == 200, res.text
        return [p["body"] for p in res.json()]

    assert search("100%") == ["Growth 100% this year"]
    assert search("a_b") == ["Use a_b here"]
    assert search("C:\\t") == ["C:\\temp"]
    assert client.get(f"{_base(world)}/counts", params={"q": "100%"}).json()["total"] == 1
    assert client.get(_base(world), params={"q": "x" * 201}).status_code == 422
    assert client.get(_base(world), params={"q": "a\x00b"}).status_code == 422


def test_search_reads_only_the_current_version(client: TestClient, world: World) -> None:  # noqa: F811
    acc = asyncio.run(_add_account(world))
    login(client, "editor@example.com")
    post = _create(client, world, acc, body="Original wording")
    client.patch(f"{_base(world)}/{post['id']}", json={"body": "Rewritten"}, headers=_h(client))
    assert client.get(_base(world), params={"q": "original"}).json() == []
    assert [p["id"] for p in client.get(_base(world), params={"q": "rewritten"}).json()] == [post["id"]]


@pytest.mark.parametrize("order", ["newest", "oldest"])
def test_paging_has_no_duplicates_or_gaps(client: TestClient, world: World, order: str) -> None:  # noqa: F811
    rows = [(PostStatus.IDEA, f"Idea {i}", START + timedelta(minutes=i // 3)) for i in range(11)]
    seeded = asyncio.run(_seed(world, rows))
    login(client, "editor@example.com")
    url = _base(world)
    full = client.get(url, params={"order": order, "limit": 100})
    assert "X-Next-Cursor" not in full.headers
    expected = [p["id"] for p in full.json()]
    assert sorted(expected) == sorted(seeded)

    seen: list[str] = []
    params: dict[str, str | int] = {"order": order, "limit": 2}
    for _ in range(10):
        res = client.get(url, params=params)
        assert res.status_code == 200, res.text
        seen += [p["id"] for p in res.json()]
        nxt = res.headers.get("X-Next-Cursor")
        if nxt is None:
            break
        params["cursor"] = nxt
    assert seen == expected

    assert client.get(url, params={"cursor": "not-a-cursor"}).status_code == 422
    assert client.get(url, params={"limit": 101}).status_code == 422
