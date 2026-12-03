"""Nightly restore from disk end to end (#147). Needs TEST_DATABASE_URL and PostgreSQL 17 client."""

from __future__ import annotations

import hashlib
import json
import os
import subprocess
import tarfile
import time
from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from heardloop import backup_nightly as bn
from heardloop.backup_export import libpq_url, pg_tool
from heardloop.config import get_settings
from tests.test_auth_integration import (  # noqa: F401
    PASSWORD,
    World,
    world,
)
from tests.test_backup_export_integration import (  # noqa: F401
    _make_instance_owner,
    pytestmark_pg,
    staging,
)
from tests.test_backup_restore_integration import (  # noqa: F401
    fresh_totp,
    media_root,
    media_tree,
    mutate,
    owner_headers,
    seed_extra,
    snapshot,
    sql,
    stamp_head,
    wait_finished,
)

PASSPHRASE = "nightly-folder-pass"  # noqa: S105


@pytest.fixture()
def backups_and_client(
    monkeypatch: pytest.MonkeyPatch,
    staging: Path,  # noqa: F811
    world: World,  # noqa: F811
    tmp_path: Path,
) -> Iterator[tuple[Path, TestClient]]:
    """Create the app only after BACKUP_MANIFEST_PATH points at a throwaway backups dir."""
    root = tmp_path / "backups"
    root.mkdir()
    monkeypatch.setenv("BACKUP_MANIFEST_PATH", str(root / "latest.json"))
    get_settings.cache_clear()
    from heardloop.api.main import create_app

    _ = staging, world
    with TestClient(create_app(), base_url="https://testserver") as http:
        yield root, http


def _write_nightly_set(
    backups: Path,
    *,
    set_name: str,
    media_dir: Path,
    encrypted: bool,
    passphrase: str | None = None,
) -> None:
    settings = get_settings()
    dump_plain = backups / f"{set_name}.dump"
    media_plain = backups / f"{set_name}-media.tar.gz"
    dsn = libpq_url(settings.database_url.get_secret_value())
    exe = pg_tool("pg_dump", settings=settings)
    proc = subprocess.run(  # noqa: S603
        [
            exe,
            "--format=custom",
            "--compress=6",
            "--no-owner",
            "--no-privileges",
            "--file",
            str(dump_plain),
            dsn,
        ],
        check=False,
        capture_output=True,
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr.decode("utf-8", "replace")

    with tarfile.open(media_plain, "w:gz") as tar:
        if media_dir.is_dir():
            for path in sorted(media_dir.rglob("*")):
                if path.is_file():
                    tar.add(path, arcname=str(path.relative_to(media_dir)).replace("\\", "/"))

    if encrypted:
        assert passphrase
        dump_enc = backups / f"{set_name}.dump.enc"
        media_enc = backups / f"{set_name}-media.tar.gz.enc"
        bn.openssl_encrypt_file(dump_plain, dump_enc, passphrase)
        bn.openssl_encrypt_file(media_plain, media_enc, passphrase)
        dump_plain.unlink()
        media_plain.unlink()
        data_files = [dump_enc, media_enc]
    else:
        data_files = [dump_plain, media_plain]

    lines = []
    for path in data_files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.name}")
    (backups / f"{set_name}.sha256").write_text("\n".join(lines) + "\n", encoding="ascii")

    finished = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    db_bytes = data_files[0].stat().st_size
    media_bytes = data_files[1].stat().st_size
    payload = {
        "set": set_name,
        "started_at": finished,
        "finished_at": finished,
        "status": "ok",
        "error": None,
        "files": [
            {"name": data_files[0].name, "bytes": db_bytes, "sha256": lines[0].split()[0]},
            {"name": data_files[1].name, "bytes": media_bytes, "sha256": lines[1].split()[0]},
        ],
        "db_bytes": db_bytes,
        "media_bytes": media_bytes,
        "encrypted": encrypted,
        "pg_dump_version": "17.0",
    }
    (backups / f"{set_name}.json").write_text(json.dumps(payload), encoding="ascii")
    (backups / "latest.json").write_text(json.dumps(payload), encoding="ascii")


@pytestmark_pg
def test_list_and_restore_plain_nightly(
    backups_and_client: tuple[Path, TestClient],
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,  # noqa: F811
) -> None:
    backups, http = backups_and_client
    _ = staging
    _make_instance_owner(world)
    stamp_head()
    extra = seed_extra(world, world.token_key, media_root)
    h = owner_headers(http)
    before = snapshot()
    before_media = media_tree(media_root)

    set_name = "heardloop-20261203T050000Z"
    _write_nightly_set(backups, set_name=set_name, media_dir=media_root, encrypted=False)

    listed = http.get("/api/v1/backup/nightly-sets", headers=h)
    assert listed.status_code == 200, listed.text
    names = [row["set_name"] for row in listed.json()["sets"]]
    assert set_name in names

    mutate(world, extra["account_id"], media_root)
    assert snapshot() != before

    started = http.post(
        f"/api/v1/backup/nightly-sets/{set_name}/restore",
        json={
            "current_password": PASSWORD,
            "mfa_code": fresh_totp(),
            "confirm": "RESTORE",
        },
        headers=h,
    )
    assert started.status_code == 202, started.text
    outcome = wait_finished(http, started.json()["id"])
    assert outcome["status"] == "done", outcome
    assert snapshot() == before
    assert media_tree(media_root) == before_media
    assert "backup.restored" in {r[0] for r in sql("SELECT action FROM audit_log")}


@pytestmark_pg
def test_encrypted_nightly_wrong_passphrase_refused(
    backups_and_client: tuple[Path, TestClient],
    world: World,  # noqa: F811
    staging: Path,  # noqa: F811
    media_root: Path,  # noqa: F811
) -> None:
    backups, http = backups_and_client
    _ = staging
    _make_instance_owner(world)
    stamp_head()
    seed_extra(world, world.token_key, media_root)
    h = owner_headers(http)
    before = snapshot()

    set_name = "heardloop-20261204T060000Z"
    _write_nightly_set(
        backups, set_name=set_name, media_dir=media_root, encrypted=True, passphrase=PASSPHRASE
    )

    bad = http.post(
        f"/api/v1/backup/nightly-sets/{set_name}/restore",
        json={
            "current_password": PASSWORD,
            "mfa_code": fresh_totp(),
            "confirm": "RESTORE",
            "passphrase": "not-the-passphrase",
        },
        headers=h,
    )
    assert bad.status_code == 400, bad.text
    assert bad.json()["detail"] == "bad_passphrase"
    assert snapshot() == before
    assert not list(Path(os.environ["BACKUP_STAGING_DIR"]).glob("*.hlbackup"))
    assert not list(Path(os.environ["BACKUP_STAGING_DIR"]).glob("MAINTENANCE"))

    good = http.post(
        f"/api/v1/backup/nightly-sets/{set_name}/restore",
        json={
            "current_password": PASSWORD,
            "mfa_code": fresh_totp(),
            "confirm": "RESTORE",
            "passphrase": PASSPHRASE,
        },
        headers=h,
    )
    assert good.status_code == 202, good.text
    deadline = time.monotonic() + 180
    while time.monotonic() < deadline:
        st = http.get(f"/api/v1/backup/restores/{good.json()['id']}/status")
        if st.json()["status"] in ("done", "failed"):
            assert st.json()["status"] == "done", st.text
            break
        time.sleep(0.3)
    else:
        raise AssertionError("encrypted nightly restore did not finish")
