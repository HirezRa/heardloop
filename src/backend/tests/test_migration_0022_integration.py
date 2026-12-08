"""Migration 0022 (idea topic/format columns) up / check. Forward-only test. Needs TEST_DATABASE_URL."""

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


def _has_idea_columns() -> bool:
    rows = asyncio.run(
        _sql(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema='public' AND table_name='posts' "
            "AND column_name IN ('idea_topic','idea_format') ORDER BY 1"
        )
    )
    return rows == [("idea_format",), ("idea_topic",)]


def test_0022_upgrade_adds_idea_columns(world: World) -> None:  # noqa: F811
    assert URL
    asyncio.run(_wipe())
    cfg = _config()
    command.upgrade(cfg, "0021")
    assert not _has_idea_columns()
    command.upgrade(cfg, "0022")
    # Full-model check lives on head (0023); 0022 alone leaves account_id NOT NULL behind the models.
    assert _has_idea_columns()
    command.upgrade(cfg, "head")
    command.check(cfg)
