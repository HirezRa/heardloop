"""Restore from an encrypted backup file end to end. Needs TEST_DATABASE_URL and the PostgreSQL 17 client.

Replaces the contents of the throwaway test database (the ``world`` fixture drops it afterwards).
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import os
import time
import uuid
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock

import pytest
from alembic import command
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from heardloop import backup_bundle as bb
from heardloop import backup_restore as br
from heardloop.config import get_settings
from heardloop.delivery import webhook_secret_context
from heardloop.keycheck import META_KEY, TokenKeyMismatchError, ensure_token_key, fingerprint
from heardloop.models import (
    Hashtag,
    LinkedInAccount,
    LinkedInAccountType,
    MediaAsset,
    Post,
    PostTemplate,
    RecoveryCode,
    Workspace,
)
from heardloop.security.crypto import TokenDecryptionError, TokenProtector
from heardloop.timeutil import utcnow
from tests.test_auth_integration import (  # noqa: F401
    HDR,
    OWNER_TOTP_SECRET,
    PASSWORD,
    World,
    _last_step,
    _reset_and_seed,
    login,
    next_totp,
    world,
)
from tests.test_backup_export_integration import (  # noqa: F401
    BUNDLE_PASSWORD,
    _make_instance_owner,
    _wait_ready,
    client,
    pytestmark_pg,
    staging,
)
from tests.test_backup_restore import make_bundle

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")
OCTET = {"Content-Type": "application/octet-stream"}


# ---- database helpers ------------------------------------------------------------------------


def sql(statement: str, **params: Any) -> list[tuple[Any, ...]]:
    async def run() -> list[tuple[Any, ...]]:
        assert URL
        eng = create_async_engine(URL)
        try:
            async with eng.begin() as conn:
                result = await conn.execute(text(statement), params)
                return [tuple(r) for r in result.all()] if result.returns_rows else []
        finally:
            await eng.dispose()

    return asyncio.run(run())


def reset_totp_replay() -> None:
    """Forget the last used TOTP step so each call can use the current code (the window is only +-1 step).

    A restore swaps the whole database, and a test makes several step-up calls within one 30 s step.
    """
    sql("UPDATE users SET mfa_last_used_step = NULL")
    _last_step.clear()


def fresh_totp() -> str:
    reset_totp_replay()
    return next_totp("owner@example.com")


def owner_headers(http: TestClient) -> dict[str, str]:
    reset_totp_replay()
    return {**HDR, "X-CSRF-Token": login(http, "owner@example.com")}


def media_tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)).replace(os.sep, "/"): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def snapshot() -> dict[str, Any]:
    """Everything the tests compare before and after a restore."""
    return {
        "templates": sql("SELECT name, body FROM post_templates ORDER BY name"),
        "hashtags": sql("SELECT tag FROM hashtags ORDER BY tag"),
        "posts": sql("SELECT count(*) FROM posts")[0][0],
        "media_assets": sql("SELECT storage_key FROM media_assets ORDER BY storage_key"),
        "users": sql("SELECT email FROM users ORDER BY email"),
        "workspaces": sql("SELECT name FROM workspaces ORDER BY name"),
    }


def seed_extra(seed: World, key: str, media_root: Path) -> dict[str, str]:
    """Key-bound values (tokens, webhook secret), a template, a hashtag, a recovery code, an image."""

    async def run() -> dict[str, str]:
        assert URL
        eng = create_async_engine(URL)
        try:
            async with async_sessionmaker(eng, expire_on_commit=False)() as db:
                now = utcnow()
                owner_id = (
                    await db.execute(text("SELECT id FROM users WHERE email='owner@example.com'"))
                ).scalar_one()
                protector = TokenProtector(key)
                acc = LinkedInAccount(
                    workspace_id=seed.workspace_id,
                    type=LinkedInAccountType.PERSON,
                    urn="urn:li:person:seed",
                    display_name="Seed account",
                    access_token_encrypted="placeholder",  # noqa: S106
                    refresh_token_encrypted="placeholder",  # noqa: S106
                    access_token_expires_at=now + timedelta(days=30),
                    scopes=[],
                    connected_at=now,
                )
                db.add(acc)
                await db.flush()
                context = f"linkedin-account:{acc.id}"
                acc.access_token_encrypted = protector.protect("seed-access-token", context)
                acc.refresh_token_encrypted = protector.protect("seed-refresh-token", context)
                ws = await db.get(Workspace, seed.workspace_id)
                assert ws is not None
                ws.webhook_url = "https://hooks.example.com/seed"
                ws.webhook_secret_encrypted = protector.protect(
                    "seed-webhook-secret", webhook_secret_context(ws.id)
                )
                db.add(
                    PostTemplate(
                        workspace_id=seed.workspace_id,
                        name="Keep me",
                        body="seed body",
                        created_by=owner_id,
                        created_at=now,
                        updated_at=now,
                    )
                )
                db.add(Hashtag(workspace_id=seed.workspace_id, tag="Seed", tag_key="seed", created_at=now))
                db.add(RecoveryCode(user_id=owner_id, code_hash="a" * 64))
                data = b"\x89PNG-seed-image" * 20
                key_name = f"{seed.workspace_id}/seed.png"
                path = media_root / key_name
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
                db.add(
                    MediaAsset(
                        workspace_id=seed.workspace_id,
                        storage_key=key_name,
                        mime_type="image/png",
                        size_bytes=len(data),
                        sha256=hashlib.sha256(data).hexdigest(),
                        created_at=now,
                    )
                )
                await db.commit()
                return {"account_id": str(acc.id), "owner_id": str(owner_id)}
        finally:
            await eng.dispose()

    return asyncio.run(run())


def mutate(seed: World, account_id: str, media_root: Path) -> None:
    """Add a post, delete the template, upload another media file, drop the hashtag."""

    async def run() -> None:
        assert URL
        eng = create_async_engine(URL)
        try:
            async with async_sessionmaker(eng, expire_on_commit=False)() as db:
                now = utcnow()
                db.add(
                    Post(
                        workspace_id=seed.workspace_id,
                        account_id=uuid.UUID(account_id),
                        created_at=now,
                        updated_at=now,
                    )
                )
                await db.execute(text("DELETE FROM post_templates"))
                await db.execute(text("DELETE FROM hashtags"))
                data = b"GIF89a-extra" * 10
                name = f"{seed.workspace_id}/extra.gif"
                (media_root / name).write_bytes(data)
                db.add(
                    MediaAsset(
                        workspace_id=seed.workspace_id,
                        storage_key=name,
                        mime_type="image/gif",
                        size_bytes=len(data),
                        sha256=hashlib.sha256(data).hexdigest(),
                        created_at=now,
                    )
                )
                await db.commit()
        finally:
            await eng.dispose()

    asyncio.run(run())


def stamp_head() -> None:
    """The export reads ``alembic_version``; tests build tables from the models, so record the revision."""
    command.stamp(br.alembic_config(), "head")


# ---- API helpers -----------------------------------------------------------------------------


def export_bundle(http: TestClient, h: dict[str, str], password: str = BUNDLE_PASSWORD) -> bytes:
    body = {
        "password": password,
        "password_confirm": password,
        "mfa_code": fresh_totp(),
        "current_password": PASSWORD,
    }
    started = http.post("/api/v1/backup/exports", json=body, headers=h)
    assert started.status_code == 202, started.text
    export_id = started.json()["id"]
    assert _wait_ready(http, h, export_id)["status"] == "ready"
    dl = http.get(f"/api/v1/backup/exports/{export_id}/download", headers=h)
    assert dl.status_code == 200
    return dl.content


def upload(http: TestClient, h: dict[str, str], data: bytes) -> dict[str, Any]:
    res = http.post("/api/v1/backup/restores", content=data, headers={**h, **OCTET})
    assert res.status_code == 201, res.text
    return dict(res.json())


def inspect(http: TestClient, h: dict[str, str], rid: str, password: str = BUNDLE_PASSWORD) -> dict[str, Any]:
    res = http.post(f"/api/v1/backup/restores/{rid}/inspect", json={"password": password}, headers=h)
    assert res.status_code == 200, res.text
    return dict(res.json())


def start_body(password: str = BUNDLE_PASSWORD, **over: Any) -> dict[str, Any]:
    body = {
        "password": password,
        "current_password": PASSWORD,
        "mfa_code": fresh_totp(),
        "confirm": "RESTORE",
    }
    body.update(over)
    return body


def wait_finished(http: TestClient, rid: str, timeout: float = 180) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    body: dict[str, Any] = {}
    while time.monotonic() < deadline:
        res = http.get(f"/api/v1/backup/restores/{rid}/status")
        assert res.status_code == 200, res.text
        body = res.json()
        if body["status"] in ("done", "failed"):
            return body
        time.sleep(0.3)
    raise AssertionError(f"restore did not finish: {body}")


def restore(
    http: TestClient, h: dict[str, str], data: bytes, password: str = BUNDLE_PASSWORD
) -> dict[str, Any]:
    rid = upload(http, h, data)["id"]
    assert inspect(http, h, rid, password)["verdict"] == "ok"
    started = http.post(f"/api/v1/backup/restores/{rid}/start", json=start_body(password), headers=h)
    assert started.status_code == 202, started.text
    return wait_finished(http, rid)


@pytest.fixture
def media_root(staging: Path) -> Path:  # noqa: F811
    return Path(os.environ["MEDIA_ROOT"])


# ---- tests -----------------------------------------------------------------------------------


@pytestmark_pg
def test_round_trip_export_mutate_restore(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,
) -> None:
    _make_instance_owner(world)
    stamp_head()
    extra = seed_extra(world, world.token_key, media_root)
    h = owner_headers(client)
    seed_snapshot = snapshot()
    seed_media = media_tree(media_root)
    bundle = export_bundle(client, h)

    mutate(world, extra["account_id"], media_root)
    assert snapshot() != seed_snapshot and media_tree(media_root) != seed_media

    outcome = restore(client, h, bundle)
    assert outcome["status"] == "done" and outcome["error"] is None, outcome

    assert snapshot() == seed_snapshot
    assert media_tree(media_root) == seed_media
    assert sql("SELECT count(*) FROM sessions") == [(0,)]
    actions = {r[0] for r in sql("SELECT action FROM audit_log")}
    assert "backup.restored" in actions
    assert not (staging / "MAINTENANCE").exists()
    assert not list(media_root.glob(".incoming-*")) and not list(media_root.glob(".old-*"))
    assert list(staging.glob("before-restore-*.hlbackup")), "the safety copy stays on staging"
    assert not list(staging.glob("*.hlbackup.part"))
    # Signed out: the old session is gone, a fresh sign-in works and sees the restored data.
    assert client.get("/api/v1/auth/me", headers=h).status_code == 401
    client.cookies.clear()
    reset_totp_replay()
    login(client, "owner@example.com")


@pytestmark_pg
def test_restore_with_different_key_rekeys_everything(
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from heardloop.api.main import create_app

    # Instance A (key K0): seed, back up.
    _make_instance_owner(world)
    stamp_head()
    extra = seed_extra(world, world.token_key, media_root)
    with TestClient(create_app(), base_url="https://testserver") as a:
        bundle = export_bundle(a, owner_headers(a))
    key_a = world.token_key

    # Instance B: a different key, its own fresh database content and owner.
    key_b = base64.b64encode(os.urandom(32)).decode()
    monkeypatch.setenv("HEARDLOOP_TOKEN_KEY", key_b)
    get_settings.cache_clear()
    world_b = asyncio.run(_reset_and_seed(key_b))
    _make_instance_owner(world_b)
    stamp_head()
    with TestClient(create_app(), base_url="https://testserver") as b:
        h = owner_headers(b)
        rid = upload(b, h, bundle)["id"]
        verdict = inspect(b, h, rid)
        assert verdict["verdict"] == "ok" and verdict["key_differs"] is True
        assert br.maintenance_active(get_settings()) is False
        started = b.post(f"/api/v1/backup/restores/{rid}/start", json=start_body(), headers=h)
        assert started.status_code == 202, started.text
        outcome = wait_finished(b, rid)
        assert outcome["status"] == "done", outcome

    running = TokenProtector(key_b)
    account_id = extra["account_id"]
    rows = sql("SELECT access_token_encrypted, refresh_token_encrypted FROM linkedin_accounts")
    assert len(rows) == 1
    assert running.unprotect(rows[0][0], f"linkedin-account:{account_id}") == "seed-access-token"
    assert running.unprotect(rows[0][1], f"linkedin-account:{account_id}") == "seed-refresh-token"
    mfa = sql("SELECT id, mfa_secret_encrypted FROM users WHERE email='owner@example.com'")[0]
    assert running.unprotect(mfa[1], f"user-mfa:{mfa[0]}") == OWNER_TOTP_SECRET
    ws = sql(
        "SELECT id, webhook_secret_encrypted FROM workspaces WHERE webhook_secret_encrypted IS NOT NULL"
    )[0]
    assert running.unprotect(ws[1], webhook_secret_context(ws[0])) == "seed-webhook-secret"
    with pytest.raises(TokenDecryptionError):  # the old key no longer opens anything
        TokenProtector(key_a).unprotect(rows[0][0], f"linkedin-account:{account_id}")
    assert sql("SELECT count(*) FROM recovery_codes") == [(0,)]
    assert sql("SELECT value FROM app_meta WHERE key=:k", k=META_KEY) == [(fingerprint(key_b),)]
    notified = sql("SELECT count(*) FROM notifications WHERE kind='security.recovery_codes_reset'")
    assert notified[0][0] >= 1
    assert sql("SELECT count(*) FROM sessions") == [(0,)]

    async def fresh_start() -> None:
        assert URL
        eng = create_async_engine(URL)
        try:
            factory = async_sessionmaker(eng, expire_on_commit=False)
            await ensure_token_key(factory, key_b)  # what api and worker do on start
            with pytest.raises(TokenKeyMismatchError):
                await ensure_token_key(factory, key_a)
        finally:
            await eng.dispose()

    asyncio.run(fresh_start())
    # The re-keyed TOTP secret still works: sign in as the owner on instance B.
    with TestClient(create_app(), base_url="https://testserver") as b2:
        reset_totp_replay()
        login(b2, "owner@example.com")


@pytestmark_pg
def test_older_bundle_is_upgraded(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    media_root: Path,
) -> None:
    _make_instance_owner(world)
    stamp_head()
    seed_extra(world, world.token_key, media_root)
    h = owner_headers(client)
    cfg = br.alembic_config()
    command.downgrade(cfg, "0019")  # the previous revision: notifications.dismissed_at is gone
    try:
        bundle = export_bundle(client, h)
    finally:
        command.upgrade(cfg, "head")
    manifest_rev = bb.read_encrypted_tar(BUNDLE_PASSWORD, bundle)["manifest.json"]
    assert b'"alembic_revision":"0019"' in manifest_rev

    outcome = restore(client, h, bundle)
    assert outcome["status"] == "done", outcome
    head = ScriptDirectory.from_config(cfg).get_current_head()
    assert sql("SELECT version_num FROM alembic_version") == [(head,)]
    column = sql(
        "SELECT 1 FROM information_schema.columns"
        " WHERE table_name='notifications' AND column_name='dismissed_at'"
    )
    assert column == [(1,)]


def test_too_new_is_refused_before_anything_changes(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,
    tmp_path: Path,
) -> None:
    _make_instance_owner(world)
    h = owner_headers(client)
    before, tree = snapshot(), media_tree(media_root)
    path = make_bundle(tmp_path / "new.hlbackup", version="99.0.0", password=BUNDLE_PASSWORD)
    rid = upload(client, h, path.read_bytes())["id"]
    verdict = inspect(client, h, rid)
    assert verdict["verdict"] == "too_new" and verdict["required_version"] == "99.0.0"
    refused = client.post(f"/api/v1/backup/restores/{rid}/start", json=start_body(), headers=h)
    assert refused.status_code == 409 and refused.json()["detail"] == "not_inspected"
    unknown_rev = make_bundle(tmp_path / "rev.hlbackup", revision="9999", password=BUNDLE_PASSWORD)
    rid2 = upload(client, h, unknown_rev.read_bytes())["id"]
    assert inspect(client, h, rid2)["verdict"] == "too_new"
    assert snapshot() == before and media_tree(media_root) == tree
    assert not (staging / "MAINTENANCE").exists()


@pytestmark_pg
def test_inspect_verdicts_ok_wrong_password_and_damaged(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    media_root: Path,
    tmp_path: Path,
) -> None:
    _make_instance_owner(world)
    stamp_head()
    seed_extra(world, world.token_key, media_root)
    h = owner_headers(client)
    bundle = export_bundle(client, h)
    rid = upload(client, h, bundle)["id"]
    assert inspect(client, h, rid, "some-other-pass-1")["verdict"] == "bad_password"
    ok = inspect(client, h, rid)
    assert ok["verdict"] == "ok" and ok["key_differs"] is False
    assert ok["summary"]["counts"]["workspaces"] == 2 and ok["summary"]["counts"]["media_files"] == 1
    assert set(ok["summary"]) == {"created_at", "app_version", "counts", "db_bytes", "media_bytes"}
    # Damage found after the first chunk (small chunks here) is "damaged", never "wrong password".
    fake = make_bundle(tmp_path / "fake.hlbackup", password=BUNDLE_PASSWORD).read_bytes()
    flipped = bytearray(fake)
    flipped[len(flipped) * 3 // 4] ^= 0xFF
    for data in (fake, fake[:-40], bytes(flipped)):  # unreadable dump, cut short, bit flip
        rid2 = upload(client, h, data)["id"]
        assert inspect(client, h, rid2)["verdict"] == "damaged"


def test_upload_rules_and_access(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    # No session at all: 401 (the stack smoke test relies on this through nginx).
    anonymous = client.post("/api/v1/backup/restores", content=b"x", headers={**HDR, **OCTET})
    assert anonymous.status_code == 401
    # Not an instance owner: 403 on every restore route.
    h = owner_headers(client)
    res = client.post("/api/v1/backup/restores", content=b"HLBK\x01" + b"x" * 100, headers={**h, **OCTET})
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail == "instance_owner_required" or (
        isinstance(detail, dict) and detail.get("code") == "instance_owner_required"
    )

    _make_instance_owner(world)
    bad = client.post(
        "/api/v1/backup/restores", content=b"this is not a backup file at all" * 5, headers={**h, **OCTET}
    )
    assert bad.status_code == 422 and bad.json()["detail"] == "not_a_backup"
    assert not list(staging.glob("*.hlbackup*"))  # nothing left behind

    good = make_bundle(tmp_path / "g.hlbackup", password=BUNDLE_PASSWORD)
    rid = upload(client, h, good.read_bytes())["id"]
    path = staging / f"{rid}.hlbackup"
    assert path.is_file() and (os.name == "nt" or path.stat().st_mode & 0o777 == 0o600)
    # A second upload replaces the first pending one of the same user.
    rid2 = upload(client, h, good.read_bytes())["id"]
    assert not path.exists() and (staging / f"{rid2}.hlbackup").is_file()

    # Another user cannot see or touch it.
    client.cookies.clear()
    eh = {**HDR, "X-CSRF-Token": login(client, "editor@example.com")}
    assert (
        client.post(f"/api/v1/backup/restores/{rid2}/inspect", json={"password": "x"}, headers=eh).status_code
        == 403
    )
    client.cookies.clear()
    h = owner_headers(client)
    assert client.delete(f"/api/v1/backup/restores/{rid2}", headers=h).status_code == 204
    assert not (staging / f"{rid2}.hlbackup").exists()
    assert client.get(f"/api/v1/backup/restores/{rid2}/status").status_code == 404

    # Size cap.
    monkeypatch.setenv("BACKUP_UPLOAD_MAX_MB", "1")
    from heardloop.config import get_settings

    get_settings.cache_clear()
    big = client.post(
        "/api/v1/backup/restores", content=bb.MAGIC + b"x" * (2 * 1024 * 1024), headers={**h, **OCTET}
    )
    assert big.status_code == 413 and big.json()["detail"] == "file_too_large"
    assert not list(staging.glob("*.hlbackup*"))


@pytestmark_pg
def test_start_checks_step_up_confirmation_and_password(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,
) -> None:
    _make_instance_owner(world)
    stamp_head()
    seed_extra(world, world.token_key, media_root)
    h = owner_headers(client)
    bundle = export_bundle(client, h)
    before = snapshot()
    rid = upload(client, h, bundle)["id"]
    url = f"/api/v1/backup/restores/{rid}/start"
    refused = client.post(url, json=start_body(), headers=h)  # not inspected yet
    assert refused.status_code == 409 and refused.json()["detail"] == "not_inspected"
    assert inspect(client, h, rid)["verdict"] == "ok"
    wrong_word = client.post(url, json=start_body(confirm="nope"), headers=h)
    assert wrong_word.status_code == 422 and wrong_word.json()["detail"] == "confirmation_required"
    wrong_code = client.post(url, json=start_body(mfa_code="000000"), headers=h)
    assert wrong_code.status_code == 400 and wrong_code.json()["detail"] == "invalid_code"
    wrong_pw = client.post(url, json=start_body(current_password="wrong password"), headers=h)  # noqa: S106
    assert wrong_pw.status_code == 400 and wrong_pw.json()["detail"] == "invalid_password"
    assert not (staging / "MAINTENANCE").exists()
    assert snapshot() == before


def test_maintenance_gives_503_but_health_and_status_answer(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
) -> None:
    h = owner_headers(client)
    br.set_maintenance(get_settings(), uuid.uuid4())
    try:
        assert client.get("/api/v1/auth/me", headers=h).status_code == 503
        assert client.get("/api/v1/backup/capabilities", headers=h).json() == {"detail": "maintenance"}
        health = client.get("/api/v1/health")
        assert health.status_code == 200 and health.json()["status"] == "healthy"
        assert client.get(f"/api/v1/backup/restores/{uuid.uuid4()}/status").status_code == 404
    finally:
        (staging / "MAINTENANCE").unlink(missing_ok=True)
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200


def test_worker_does_nothing_while_the_flag_exists(
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from heardloop.worker import main as worker_main

    monkeypatch.setenv("WORKER_POLL_SECONDS", "0.2")
    monkeypatch.setenv("UPDATE_CHECK", "false")
    get_settings.cache_clear()
    run_once = AsyncMock(return_value=0)
    monkeypatch.setattr(worker_main, "run_once", run_once)
    for name in (
        "deliver_emails",
        "deliver_webhooks",
        "refresh_blocked_service_ips",
        "run_update_check",
        "remind_expiring_tokens",
        "prune_deliveries",
        "send_weekly_digests",
        "check_backup_alerts",
    ):
        monkeypatch.setattr(worker_main, name, AsyncMock(return_value=None))

    async def run_worker(seconds: float) -> None:
        task = asyncio.create_task(worker_main.main())
        await asyncio.sleep(seconds)
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task

    br.set_maintenance(get_settings(), uuid.uuid4())
    asyncio.run(run_worker(2.5))
    assert run_once.await_count == 0, "the worker published/processed while a restore held the instance"
    (staging / "MAINTENANCE").unlink()
    asyncio.run(run_worker(2.5))
    assert run_once.await_count > 0


@pytestmark_pg
@pytest.mark.parametrize("failure", ["media_swap", "rekey"])
def test_failure_after_database_restores_the_safety_copy(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,
    monkeypatch: pytest.MonkeyPatch,
    failure: str,
) -> None:
    _make_instance_owner(world)
    stamp_head()
    extra = seed_extra(world, world.token_key, media_root)
    h = owner_headers(client)
    bundle = export_bundle(client, h)
    mutate(world, extra["account_id"], media_root)
    before, tree = snapshot(), media_tree(media_root)

    fired = {"done": False}
    if failure == "media_swap":
        real_move = br._move

        def flaky_move(src: Path, dst: Path) -> None:
            if not fired["done"] and src.parent.name.startswith(".incoming-"):
                fired["done"] = True
                raise OSError("simulated media failure")
            real_move(src, dst)

        monkeypatch.setattr(br, "_move", flaky_move)
    else:
        real_rekey = br.rekey_database

        async def flaky_rekey(*args: Any, **kwargs: Any) -> bool:
            if not fired["done"]:
                fired["done"] = True
                raise br.RestoreError("rekey_failed")
            return await real_rekey(*args, **kwargs)

        monkeypatch.setattr(br, "rekey_database", flaky_rekey)

    rid = upload(client, h, bundle)["id"]
    assert inspect(client, h, rid)["verdict"] == "ok"
    started = client.post(f"/api/v1/backup/restores/{rid}/start", json=start_body(), headers=h)
    assert started.status_code == 202, started.text
    outcome = wait_finished(client, rid)

    assert fired["done"]
    assert outcome["status"] == "failed", outcome
    assert outcome["error"] == ("rekey_failed" if failure == "rekey" else "restore_failed")
    # The pre-restore state is back: the database and the media files.
    assert snapshot() == before
    assert media_tree(media_root) == tree
    assert not (staging / "MAINTENANCE").exists()
    assert not list(media_root.glob(".incoming-*")) and not list(media_root.glob(".old-*"))
    assert "backup.restore_failed" in {r[0] for r in sql("SELECT action FROM audit_log")}
    # Nothing was signed out (the safety copy included the live session).
    assert client.get("/api/v1/auth/me", headers=h).status_code == 200


@pytestmark_pg
def test_wrong_bundle_password_at_start_changes_nothing(
    client: TestClient,  # noqa: F811
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,
) -> None:
    _make_instance_owner(world)
    stamp_head()
    seed_extra(world, world.token_key, media_root)
    h = owner_headers(client)
    bundle = export_bundle(client, h)
    before = snapshot()
    rid = upload(client, h, bundle)["id"]
    assert inspect(client, h, rid)["verdict"] == "ok"
    res = client.post(
        f"/api/v1/backup/restores/{rid}/start", json=start_body("not the file password"), headers=h
    )
    assert res.status_code == 400 and res.json()["detail"] == "bad_password"
    assert snapshot() == before and not (staging / "MAINTENANCE").exists()
