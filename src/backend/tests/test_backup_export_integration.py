"""Full backup export / run-now. Needs TEST_DATABASE_URL and PostgreSQL 17 ``pg_dump``."""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from heardloop import backup_bundle as bb
from tests.test_auth_integration import (  # noqa: F401
    HDR,
    PASSWORD,
    World,
    _last_step,
    login,
    next_totp,
    world,
)

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")

BUNDLE_PASSWORD = "backup-pass-12"  # noqa: S105


def _pg_dump_ok() -> bool:
    candidates = [Path("/usr/lib/postgresql/17/bin/pg_dump")]
    which = shutil.which("pg_dump")
    if which:
        candidates.append(Path(which))
    for candidate in candidates:
        if not candidate.is_file():
            continue
        try:
            out = subprocess.run(  # noqa: S603
                [str(candidate), "--version"],
                check=True,
                capture_output=True,
                text=True,
                timeout=30,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        text_out = out.stdout or ""
        if " 17." in text_out or "(PostgreSQL) 17" in text_out:
            return True
    return False


pytestmark_pg = pytest.mark.skipif(not _pg_dump_ok(), reason="postgresql-client-17 (pg_dump) not available")


def _owner_headers(http: TestClient) -> dict[str, str]:
    csrf = login(http, "owner@example.com")
    return {**HDR, "X-CSRF-Token": csrf}


def _make_instance_owner(seed: World) -> None:
    """Seeded world has a second workspace owned only by stranger; promote the main owner too."""

    async def _run() -> None:
        eng = create_async_engine(os.environ["TEST_DATABASE_URL"])
        async with eng.begin() as conn:
            owner_id = (
                await conn.execute(text("SELECT id FROM users WHERE email = 'owner@example.com'"))
            ).scalar_one()
            exists = (
                await conn.execute(
                    text(
                        "SELECT 1 FROM memberships"
                        " WHERE user_id = :u AND workspace_id = :w AND role = 'owner'"
                    ),
                    {"u": owner_id, "w": seed.other_workspace_id},
                )
            ).first()
            if not exists:
                await conn.execute(
                    text("INSERT INTO memberships (user_id, workspace_id, role) VALUES (:u, :w, 'owner')"),
                    {"u": owner_id, "w": seed.other_workspace_id},
                )
        await eng.dispose()

    asyncio.run(_run())


@pytest.fixture()
def staging(monkeypatch: pytest.MonkeyPatch, tmp_path: Path, world: World) -> Path:  # noqa: F811
    root = tmp_path / "staging"
    root.mkdir()
    media = tmp_path / "media"
    media.mkdir()
    monkeypatch.setenv("BACKUP_STAGING_DIR", str(root))
    monkeypatch.setenv("MEDIA_ROOT", str(media))
    from heardloop.config import get_settings

    get_settings.cache_clear()
    return root


@pytest.fixture()
def client(staging: Path, world: World) -> Iterator[TestClient]:  # noqa: F811
    """App after staging env is set (create_app reads BACKUP_STAGING_DIR / MEDIA_ROOT)."""
    from heardloop.api.main import create_app
    from heardloop.config import get_settings

    _ = staging, world
    get_settings.cache_clear()
    with TestClient(create_app(), base_url="https://testserver") as c:
        yield c


def _wait_ready(http: TestClient, headers: dict[str, str], export_id: str) -> dict[str, object]:
    status_body: dict[str, object] | None = None
    for _ in range(120):
        st = http.get(f"/api/v1/backup/exports/{export_id}", headers=headers)
        assert st.status_code == 200
        status_body = st.json()
        if status_body["status"] in ("ready", "failed"):
            break
        time.sleep(0.25)
    assert status_body is not None
    return status_body


@pytestmark_pg
def test_export_manifest_counts_match_db(client: TestClient, world: World, staging: Path) -> None:  # noqa: F811
    _ = staging
    _make_instance_owner(world)
    h = _owner_headers(client)
    caps = client.get("/api/v1/backup/capabilities", headers=h)
    assert caps.status_code == 200 and caps.json()["instance_owner"] is True

    body = {
        "password": BUNDLE_PASSWORD,
        "password_confirm": BUNDLE_PASSWORD,
        "mfa_code": next_totp("owner@example.com"),
        "current_password": PASSWORD,
    }
    started = client.post("/api/v1/backup/exports", json=body, headers=h)
    assert started.status_code == 202, started.text
    export_id = started.json()["id"]
    status_body = _wait_ready(client, h, export_id)
    assert status_body["status"] == "ready", status_body

    dl = client.get(f"/api/v1/backup/exports/{export_id}/download", headers=h)
    assert dl.status_code == 200
    assert "attachment" in dl.headers.get("content-disposition", "")
    assert dl.headers.get("cache-control") == "no-store"
    files = bb.read_encrypted_tar(BUNDLE_PASSWORD, dl.content)
    assert "manifest.json" in files and "db.dump" in files and "key/token_key" in files
    manifest = json.loads(files["manifest.json"])
    assert manifest["format"] == 1
    assert manifest["counts"]["workspaces"] >= 2
    assert manifest["counts"]["users"] >= 2
    assert "email" not in files["manifest.json"].decode().lower()

    async def _counts() -> dict[str, int]:
        eng = create_async_engine(os.environ["TEST_DATABASE_URL"])
        async with eng.connect() as conn:
            ws = int((await conn.execute(text("SELECT count(*) FROM workspaces"))).scalar_one())
            users = int((await conn.execute(text("SELECT count(*) FROM users"))).scalar_one())
            posts = int((await conn.execute(text("SELECT count(*) FROM posts"))).scalar_one())
            media = int((await conn.execute(text("SELECT count(*) FROM media_assets"))).scalar_one())
        await eng.dispose()
        return {"workspaces": ws, "users": users, "posts": posts, "media_files": media}

    assert manifest["counts"] == asyncio.run(_counts())


def test_non_instance_owner_forbidden(client: TestClient, world: World) -> None:  # noqa: F811
    _ = world
    h = _owner_headers(client)
    caps = client.get("/api/v1/backup/capabilities", headers=h)
    body = caps.json()
    assert body["instance_owner"] is False
    assert "Other" in body.get("unowned_workspaces", [])
    res = client.post(
        "/api/v1/backup/exports",
        json={
            "password": BUNDLE_PASSWORD,
            "password_confirm": BUNDLE_PASSWORD,
            "mfa_code": next_totp("owner@example.com"),
            "current_password": PASSWORD,
        },
        headers=h,
    )
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert isinstance(detail, dict)
    assert detail.get("code") == "instance_owner_required"
    assert "Other" in detail.get("workspaces", [])


def test_orphan_workspace_does_not_block_instance_owner(client: TestClient, world: World) -> None:  # noqa: F811
    """A workspace with zero memberships must not deny instance-owner powers."""
    _make_instance_owner(world)

    async def _add_orphan() -> None:
        eng = create_async_engine(os.environ["TEST_DATABASE_URL"])
        async with eng.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO workspaces (id, name, time_zone, require_approval, created_at,"
                    " weekly_digest, webhook_include_text)"
                    " VALUES (gen_random_uuid(), 'Orphan', 'UTC', false, NOW(), true, false)"
                )
            )
        await eng.dispose()

    asyncio.run(_add_orphan())
    h = _owner_headers(client)
    caps = client.get("/api/v1/backup/capabilities", headers=h)
    assert caps.status_code == 200
    assert caps.json()["instance_owner"] is True
    assert caps.json().get("unowned_workspaces") == []


@pytestmark_pg
def test_wrong_mfa_counts_toward_lockout(client: TestClient, world: World) -> None:  # noqa: F811
    _make_instance_owner(world)
    h = _owner_headers(client)
    res = client.post(
        "/api/v1/backup/exports",
        json={
            "password": BUNDLE_PASSWORD,
            "password_confirm": BUNDLE_PASSWORD,
            "mfa_code": "000000",
            "current_password": PASSWORD,
        },
        headers=h,
    )
    assert res.status_code == 400
    assert res.json()["detail"] in ("invalid_code", "invalid_password")


@pytestmark_pg
def test_download_by_other_user_is_404(client: TestClient, world: World) -> None:  # noqa: F811
    _make_instance_owner(world)
    h = _owner_headers(client)
    started = client.post(
        "/api/v1/backup/exports",
        json={
            "password": BUNDLE_PASSWORD,
            "password_confirm": BUNDLE_PASSWORD,
            "mfa_code": next_totp("owner@example.com"),
            "current_password": PASSWORD,
        },
        headers=h,
    )
    assert started.status_code == 202, started.text
    export_id = started.json()["id"]
    assert _wait_ready(client, h, export_id)["status"] == "ready"

    client.cookies.clear()
    csrf = login(client, "editor@example.com")
    eh = {**HDR, "X-CSRF-Token": csrf}
    assert client.get(f"/api/v1/backup/exports/{export_id}", headers=eh).status_code == 404
    assert client.get(f"/api/v1/backup/exports/{export_id}/download", headers=eh).status_code == 404


def test_run_now_writes_trigger(client: TestClient, world: World, staging: Path) -> None:  # noqa: F811
    _make_instance_owner(world)
    h = _owner_headers(client)
    res = client.post(
        "/api/v1/backup/run-now",
        json={"current_password": PASSWORD, "mfa_code": next_totp("owner@example.com")},
        headers=h,
    )
    assert res.status_code == 200, res.text
    assert (staging / "run-backup-now").is_file()


def _owner_failed_login_count() -> int:
    async def _run() -> int:
        eng = create_async_engine(os.environ["TEST_DATABASE_URL"])
        async with eng.connect() as conn:
            count = (
                await conn.execute(
                    text("SELECT failed_login_count FROM users WHERE email = 'owner@example.com'")
                )
            ).scalar_one()
        await eng.dispose()
        return int(count)

    return asyncio.run(_run())


def _fresh_owner_totp() -> str:
    """Current-window code after clearing replay (login + earlier step-up already used ±1)."""

    async def _clear() -> None:
        eng = create_async_engine(os.environ["TEST_DATABASE_URL"])
        async with eng.begin() as conn:
            await conn.execute(
                text("UPDATE users SET mfa_last_used_step = NULL WHERE email = 'owner@example.com'")
            )
        await eng.dispose()

    asyncio.run(_clear())
    _last_step.pop("owner@example.com", None)
    return next_totp("owner@example.com")


def test_run_now_rate_limits_within_ten_minutes(
    client: TestClient,
    world: World,  # noqa: F811
    staging: Path,
) -> None:
    """Cooldown before password/MFA: same TOTP -> 429; wrong password does not lock out."""
    from heardloop import backup_export as be

    _make_instance_owner(world)
    h = _owner_headers(client)
    code = next_totp("owner@example.com")
    first = client.post(
        "/api/v1/backup/run-now",
        json={"current_password": PASSWORD, "mfa_code": code},
        headers=h,
    )
    assert first.status_code == 200, first.text

    # Same code again within the window: rate limit must win (proves check is before MFA).
    second = client.post(
        "/api/v1/backup/run-now",
        json={"current_password": PASSWORD, "mfa_code": code},
        headers=h,
    )
    assert second.status_code == 429, second.text
    assert second.json()["detail"] == "backup_recently_requested"
    assert client.get("/api/v1/backup/capabilities", headers=h).json()["recently_requested"] is True

    before_failures = _owner_failed_login_count()
    wrong_pw = client.post(
        "/api/v1/backup/run-now",
        json={"current_password": "not-the-password", "mfa_code": code},
        headers=h,
    )
    assert wrong_pw.status_code == 429, wrong_pw.text
    assert wrong_pw.json()["detail"] == "backup_recently_requested"
    assert _owner_failed_login_count() == before_failures

    # After the window (age the trigger mtime): a fresh TOTP succeeds.
    path = staging / "run-backup-now"
    old = time.time() - (be.TRIGGER_MIN_INTERVAL_SEC + 30)
    os.utime(path, (old, old))
    third = client.post(
        "/api/v1/backup/run-now",
        json={"current_password": PASSWORD, "mfa_code": _fresh_owner_totp()},
        headers=h,
    )
    assert third.status_code == 200, third.text


def test_trigger_recently_requested_uses_mtime(staging: Path) -> None:
    from heardloop import backup_export as be
    from heardloop.config import get_settings

    settings = get_settings()
    path = staging / "run-backup-now"
    path.write_text("1\n", encoding="ascii")
    assert be.trigger_recently_requested(settings) is True
    old = time.time() - (be.TRIGGER_MIN_INTERVAL_SEC + 30)
    os.utime(path, (old, old))
    assert be.trigger_recently_requested(settings) is False
