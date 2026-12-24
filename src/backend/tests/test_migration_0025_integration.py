"""Migration 0025 (post_hooks) up / check. Forward-only. Needs TEST_DATABASE_URL."""

import asyncio
import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from heardloop.models import Base
from tests.test_auth_integration import World, world  # noqa: F401

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

BACKEND = Path(__file__).resolve().parents[1]


def _config() -> Config:
    cfg = Config(str(BACKEND / "alembic.ini"))
    cfg.set_main_option("script_location", str(BACKEND / "migrations"))
    return cfg


async def _sql(statement: str) -> list[tuple[object, ...]]:
    assert URL
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        result = await conn.execute(text(statement))
        rows = [tuple(r) for r in result.all()] if result.returns_rows else []
    await engine.dispose()
    return rows


async def _wipe() -> None:
    assert URL
    engine = create_async_engine(URL)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.execute(text("DROP TABLE IF EXISTS alembic_version"))
    await engine.dispose()


def _table_exists() -> bool:
    rows = asyncio.run(
        _sql(
            "SELECT 1 FROM information_schema.tables WHERE table_schema='public' AND table_name='post_hooks'"
        )
    )
    return bool(rows)


def test_0025_upgrade_creates_post_hooks_table(world: World) -> None:  # noqa: F811
    assert URL
    asyncio.run(_wipe())
    cfg = _config()
    command.upgrade(cfg, "0024")
    assert not _table_exists()
    command.upgrade(cfg, "0025")
    assert _table_exists()
    index = asyncio.run(_sql("SELECT 1 FROM pg_indexes WHERE indexname='ix_post_hooks_workspace'"))
    assert index
    command.upgrade(cfg, "head")
    command.check(cfg)
