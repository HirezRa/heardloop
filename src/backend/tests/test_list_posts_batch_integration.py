"""The post list loads its related rows in a fixed number of queries. Needs TEST_DATABASE_URL."""

import asyncio
import os
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import event, select
from sqlalchemy.engine import Engine
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heardloop.domain.workflow import PostStatus
from heardloop.models import (
    Approval,
    ApprovalDecision,
    Audience,
    Campaign,
    MediaAsset,
    Post,
    PostVersion,
    User,
)
from tests.test_auth_integration import World, client, login, world  # noqa: F401
from tests.test_posts_integration import _add_account, _base

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

BASE_TIME = datetime(2026, 1, 1, tzinfo=UTC)


@contextmanager
def _count_statements() -> Iterator[list[str]]:
    seen: list[str] = []

    def record(_conn: Any, _cursor: Any, statement: str, *_args: Any) -> None:
        seen.append(statement)

    event.listen(Engine, "before_cursor_execute", record)
    try:
        yield seen
    finally:
        event.remove(Engine, "before_cursor_execute", record)


async def _seed(world: World, account_id: uuid.UUID, start: int, stop: int) -> None:  # noqa: F811
    """Posts `start`..`stop`, each with its own campaign, media, two versions and two rejections."""
    assert URL
    engine = create_async_engine(URL)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        author = (await db.execute(select(User.id).where(User.email == "editor@example.com"))).scalar_one()
        audience = (
            await db.execute(select(Audience).where(Audience.workspace_id == world.workspace_id))
        ).scalar_one_or_none()
        if audience is None:
            audience = Audience(
                workspace_id=world.workspace_id,
                code="IL",
                name="Israel",
                time_zone="Asia/Jerusalem",
                weekend_days=[4, 5],
                created_at=BASE_TIME,
            )
            db.add(audience)
            await db.flush()
        for i in range(start, stop):
            when = BASE_TIME + timedelta(minutes=i)
            campaign = Campaign(
                workspace_id=world.workspace_id, name=f"C{i}", audience_id=audience.id, created_at=when
            )
            asset = MediaAsset(
                workspace_id=world.workspace_id,
                storage_key=f"k{i}",
                mime_type="image/png",
                size_bytes=1,
                sha256="0" * 64,
                created_at=when,
            )
            db.add_all([campaign, asset])
            await db.flush()
            post = Post(
                workspace_id=world.workspace_id,
                account_id=account_id,
                campaign_id=campaign.id,
                created_at=when,
                updated_at=when,
            )
            db.add(post)
            await db.flush()
            first = PostVersion(post_id=post.id, body=f"old {i}", author_id=author, created_at=when)
            second = PostVersion(
                post_id=post.id,
                body=f"post {i}",
                media_ids=[asset.id],
                author_id=author,
                created_at=when + timedelta(seconds=1),
            )
            db.add_all([first, second])
            await db.flush()
            post.current_version_id = second.id
            for version, comment, offset in ((second, f"latest {i}", 2), (first, f"earlier {i}", 1)):
                db.add(
                    Approval(
                        post_id=post.id,
                        version_id=version.id,
                        reviewer_id=author,
                        decision=ApprovalDecision.REJECTED,
                        comment=comment,
                        decided_at=when + timedelta(seconds=offset),
                    )
                )
        await db.commit()
    await engine.dispose()


async def _seed_bare(world: World) -> uuid.UUID:  # noqa: F811
    """An idea with no account, campaign or version: every optional value is empty."""
    assert URL
    engine = create_async_engine(URL)
    async with async_sessionmaker(engine, expire_on_commit=False)() as db:
        post = Post(
            workspace_id=world.workspace_id,
            status=PostStatus.IDEA,
            created_at=BASE_TIME - timedelta(days=1),
            updated_at=BASE_TIME - timedelta(days=1),
        )
        db.add(post)
        await db.commit()
        post_id = post.id
    await engine.dispose()
    return post_id


def test_list_query_count_does_not_grow_with_posts(client: TestClient, world: World) -> None:  # noqa: F811
    acc = asyncio.run(_add_account(world))
    login(client, "editor@example.com")
    assert client.get(_base(world)).json() == []  # warm up

    counts: dict[int, int] = {}
    seeded = 0
    for total in (1, 10, 50):
        asyncio.run(_seed(world, acc, seeded, total))
        seeded = total
        with _count_statements() as seen:
            res = client.get(_base(world), params={"limit": 100})
        assert res.status_code == 200 and len(res.json()) == total
        counts[total] = len(seen)
    assert counts[1] > 0
    assert counts[1] == counts[10] == counts[50], counts


def test_batched_list_matches_single_posts(client: TestClient, world: World) -> None:  # noqa: F811
    acc = asyncio.run(_add_account(world))
    asyncio.run(_seed(world, acc, 0, 3))
    bare = asyncio.run(_seed_bare(world))
    login(client, "editor@example.com")

    listed = client.get(_base(world)).json()
    assert [p["body"] for p in listed] == ["post 2", "post 1", "post 0", ""]
    oldest = client.get(_base(world), params={"order": "oldest"}).json()
    assert [p["id"] for p in oldest] == [p["id"] for p in reversed(listed)]

    for i, item in zip((2, 1, 0), listed[:3], strict=True):
        assert item["version_count"] == 2
        assert item["last_review_comment"] == f"latest {i}"
        assert item["account_name"] == "Example Member"
        assert item["audience_id"] is None and item["effective_audience_id"] is not None
        assert [m["mime_type"] for m in item["media"]] == ["image/png"]

    empty = listed[3]
    assert empty["id"] == str(bare)
    assert empty["account_id"] is None and empty["account_name"] == ""
    assert empty["account_needs_reconnect_reason"] is None
    assert empty["campaign_id"] is None and empty["effective_audience_id"] is None
    assert empty["version_count"] == 0 and empty["media"] == [] and empty["last_review_comment"] is None

    for item in listed:
        assert client.get(f"{_base(world)}/{item['id']}").json() == item
