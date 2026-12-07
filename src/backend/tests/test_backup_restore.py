"""Restore building blocks that need no database or PostgreSQL client (fake ``pg_restore``)."""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import tarfile
import uuid
from pathlib import Path
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient

from heardloop import backup_bundle as bb
from heardloop import backup_restore as br
from heardloop.config import Settings, get_settings
from heardloop.version import app_version

PASSWORD = "restore-pass-12"  # noqa: S105  # test-only value
KEY = base64.b64encode(os.urandom(32)).decode()
OTHER_KEY = base64.b64encode(os.urandom(32)).decode()


class FakePg:
    """Stands in for a ``pg_restore`` process: records what was piped in."""

    instances: ClassVar[list[FakePg]] = []

    def __init__(self, argv: list[str], env: dict[str, str], *, code: int = 0) -> None:
        self.argv = argv
        self.data = bytearray()
        self.code = code
        self.killed = False
        FakePg.instances.append(self)

    def write(self, data: bytes) -> None:
        self.data.extend(data)

    def finish(self) -> int:
        return self.code

    def kill(self) -> None:
        self.killed = True

    @property
    def error_line(self) -> str:
        return "pg_restore: error: simulated"


@pytest.fixture
def settings(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Settings:
    staging = tmp_path / "staging"
    media = tmp_path / "media"
    staging.mkdir()
    media.mkdir()
    monkeypatch.setenv("BACKUP_STAGING_DIR", str(staging))
    monkeypatch.setenv("MEDIA_ROOT", str(media))
    monkeypatch.setenv("HEARDLOOP_TOKEN_KEY", KEY)
    get_settings.cache_clear()
    FakePg.instances.clear()
    monkeypatch.setattr(br, "_spawn_pg", lambda argv, env: FakePg(argv, env))
    monkeypatch.setattr(br, "pg_tool", lambda name, settings=None: f"/fake/{name}")
    return get_settings()


def _add(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(data)
    tar.addfile(info, io.BytesIO(data))


def make_bundle(
    path: Path,
    *,
    password: str = PASSWORD,
    db: bytes = b"PGDMP-fake-dump" * 100,
    media: dict[str, bytes] | None = None,
    key: str = KEY,
    revision: str = "0022",
    version: str | None = None,
    order: tuple[str, ...] = ("manifest", "db", "media", "key"),
    manifest_overrides: dict[str, Any] | None = None,
) -> Path:
    media = {"ws1/a.png": b"A" * 300, "ws1/b.mp4": b"B" * 70} if media is None else media
    manifest: dict[str, Any] = {
        "format": 1,
        "app_version": version or app_version(),
        "alembic_revision": revision,
        "created_at": "2026-12-01T10:00:00Z",
        "pg_dump_version": "17.2",
        "counts": {"workspaces": 2, "users": 3, "posts": 4, "media_files": len(media)},
        "db_bytes": len(db),
        "media_bytes": sum(len(v) for v in media.values()),
        "sha256": hashlib.sha256(db).hexdigest(),
    }
    manifest.update(manifest_overrides or {})

    def add_members(tar: tarfile.TarFile) -> None:
        for part in order:
            if part == "manifest":
                _add(tar, "manifest.json", json.dumps(manifest).encode())
            elif part == "db":
                _add(tar, "db.dump", db)
            elif part == "media":
                for name, data in media.items():
                    _add(tar, f"media/{name}", data)
            elif part == "key":
                _add(tar, "key/token_key", key.encode())

    with path.open("wb") as out:
        bb.write_encrypted_tar_streaming(out, password, add_members, chunk_size=256, n=2**10)
    return path


# ---- maintenance flag and state --------------------------------------------------------------


def test_maintenance_flag_round_trip(settings: Settings) -> None:
    assert not br.maintenance_active(settings)
    rid = uuid.uuid4()
    br.set_maintenance(settings, rid)
    assert br.maintenance_active(settings)
    assert br.maintenance_restore_id(settings) == rid
    br.clear_maintenance(settings)
    assert not br.maintenance_active(settings)


def test_recover_interrupted_marks_failed_and_keeps_flag(settings: Settings) -> None:
    rid = uuid.uuid4()
    job = br.RestoreJob(id=rid, user_id=uuid.uuid4(), path=br.upload_path(settings, rid), size=1)
    job.step = "database"
    br.persist_state(settings, job)
    br.set_maintenance(settings, rid)
    reg = br.RestoreRegistry()
    assert br.recover_interrupted(reg, settings) == rid
    assert br.maintenance_active(settings)
    state = br.load_state(settings, rid)
    assert state == {"step": "database", "status": "failed", "error": "interrupted"}
    assert reg.get(rid) is not None and reg.get(rid).public()["error"] == "interrupted"  # type: ignore[union-attr]


def test_recover_interrupted_is_quiet_without_flag(settings: Settings) -> None:
    assert br.recover_interrupted(br.RestoreRegistry(), settings) is None


def test_state_file_has_no_secrets(settings: Settings) -> None:
    rid = uuid.uuid4()
    job = br.RestoreJob(id=rid, user_id=uuid.uuid4(), path=br.upload_path(settings, rid), size=1)
    br.persist_state(settings, job)
    raw = br.state_path(settings, rid).read_text()
    assert set(json.loads(raw)) == {"id", "step", "status", "error", "updated_at"}


def test_sweep_uploads_removes_stale_only(settings: Settings) -> None:
    staging = br.staging_dir(settings)
    stale = staging / f"{uuid.uuid4()}.hlbackup"
    fresh = staging / f"{uuid.uuid4()}.hlbackup"
    safety = staging / "before-restore-20261201-100000.hlbackup"
    for p in (stale, fresh, safety):
        p.write_bytes(b"x")
    old = fresh.stat().st_mtime - br.UPLOAD_TTL_SECONDS - 10
    os.utime(stale, (old, old))
    os.utime(safety, (old, old))
    br.sweep_uploads(br.RestoreRegistry(), settings)
    assert not stale.exists() and fresh.exists() and safety.exists()


def test_upload_writer_checks_magic(settings: Settings) -> None:
    dest = br.upload_path(settings, uuid.uuid4())
    good = br.UploadWriter(dest)
    good.write(bb.MAGIC[:2])
    good.write(bb.MAGIC[2:] + b"rest")
    assert good.has_magic()
    good.finish()
    assert dest.is_file() and not dest.with_name(dest.name + ".part").exists()
    bad = br.UploadWriter(br.upload_path(settings, uuid.uuid4()))
    bad.write(b"not a backup")
    assert not bad.has_magic()
    bad.abort()
    assert not bad.part.exists()


# ---- member names ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    "name", ["media/../x", "media//x", "media/./x", "media/", "media/.incoming-1/x", "media/a\\b"]
)
def test_unsafe_media_names_rejected(name: str) -> None:
    with pytest.raises(bb.BundleError):
        br.safe_media_rel(name)


def test_safe_media_name_ok() -> None:
    assert br.safe_media_rel("media/ws/file.png") == "ws/file.png"


# ---- inspect ---------------------------------------------------------------------------------


def test_inspect_ok_summary_and_key_flag(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "ok.hlbackup")
    res = br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY)
    assert res.verdict == "ok" and res.key_differs is False
    assert res.summary is not None
    assert res.summary["counts"] == {"workspaces": 2, "users": 3, "posts": 4, "media_files": 2}
    assert set(res.summary) == {"created_at", "app_version", "counts", "db_bytes", "media_bytes"}
    assert FakePg.instances[0].argv[-1] == "--list"
    assert bytes(FakePg.instances[0].data).startswith(b"PGDMP")
    other = br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=OTHER_KEY)
    assert other.verdict == "ok" and other.key_differs is True


def test_inspect_wrong_password(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "pw.hlbackup")
    res = br.inspect_bundle(path, "wrong-password-1", settings=settings, running_key_b64=KEY)
    assert res.verdict == "bad_password" and res.summary is None


def test_inspect_too_new_by_version_and_revision(settings: Settings, tmp_path: Path) -> None:
    newer = make_bundle(tmp_path / "v.hlbackup", version="99.0.0")
    res = br.inspect_bundle(newer, PASSWORD, settings=settings, running_key_b64=KEY)
    assert res.verdict == "too_new" and res.summary is not None and res.summary["app_version"] == "99.0.0"
    unknown = make_bundle(tmp_path / "r.hlbackup", revision="9999")
    assert br.inspect_bundle(unknown, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "too_new"


def test_inspect_old_revision_is_ok(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "old.hlbackup", revision="0019")
    assert br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "ok"


@pytest.mark.parametrize("damage", ["flip", "truncate", "trailing"])
def test_inspect_damaged_file(settings: Settings, tmp_path: Path, damage: str) -> None:
    path = make_bundle(tmp_path / "d.hlbackup")
    raw = bytearray(path.read_bytes())
    if damage == "flip":
        raw[len(raw) // 2] ^= 0xFF
    elif damage == "truncate":
        raw = raw[:-40]
    else:
        raw += b"junk"
    path.write_bytes(bytes(raw))
    assert br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "damaged"


def test_inspect_dump_checksum_mismatch(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "s.hlbackup", manifest_overrides={"sha256": "0" * 64})
    assert br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "damaged"


def test_inspect_media_size_mismatch(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "m.hlbackup", manifest_overrides={"media_bytes": 5})
    assert br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "damaged"


def test_inspect_member_order_enforced(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "o.hlbackup", order=("manifest", "media", "db", "key"))
    assert br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "damaged"
    no_key = make_bundle(tmp_path / "k.hlbackup", order=("manifest", "db", "media"))
    assert br.inspect_bundle(no_key, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "damaged"


def test_inspect_bad_key_member(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "bk.hlbackup", key="not-a-key")
    assert br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "damaged"


def test_inspect_empty_media_is_fine(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "e.hlbackup", media={})
    assert br.inspect_bundle(path, PASSWORD, settings=settings, running_key_b64=KEY).verdict == "ok"


def test_verify_password_fails_fast(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "v.hlbackup")
    br.verify_password(path, PASSWORD)
    with pytest.raises(bb.WrongPasswordError):
        br.verify_password(path, "wrong-password-1")


# ---- apply -----------------------------------------------------------------------------------


def test_apply_bundle_pipes_dump_and_unpacks_media(settings: Settings, tmp_path: Path) -> None:
    db = b"PGDMP" + os.urandom(2000)
    path = make_bundle(tmp_path / "a.hlbackup", db=db, key=OTHER_KEY)
    steps: list[str] = []
    key = br.apply_bundle(
        path,
        PASSWORD,
        settings=settings,
        database_url="postgresql+asyncpg://u:secret-pw@dbhost:5432/appdb",
        tag="t1",
        on_step=steps.append,
    )
    assert key == OTHER_KEY
    assert steps == ["database", "media"]
    fake = FakePg.instances[0]
    assert bytes(fake.data) == db
    assert "--single-transaction" in fake.argv and "--clean" in fake.argv and "--if-exists" in fake.argv
    assert "secret-pw" not in " ".join(fake.argv)  # the password goes through the environment only
    assert fake.argv[-2:] == ["--dbname", "appdb"]
    incoming = br.incoming_dir(Path(settings.media_root), "t1")
    assert (incoming / "ws1" / "a.png").read_bytes() == b"A" * 300
    assert (incoming / "ws1" / "b.mp4").read_bytes() == b"B" * 70


def test_apply_bundle_pg_failure_is_a_restore_error(
    settings: Settings, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(br, "_spawn_pg", lambda argv, env: FakePg(argv, env, code=1))
    path = make_bundle(tmp_path / "f.hlbackup")
    with pytest.raises(br.RestoreError) as exc:
        br.apply_bundle(path, PASSWORD, settings=settings, database_url="postgresql://u@h/d", tag="t2")
    assert exc.value.code == "database_restore_failed"


def test_apply_bundle_refuses_too_new(settings: Settings, tmp_path: Path) -> None:
    path = make_bundle(tmp_path / "n.hlbackup", version="99.0.0")
    with pytest.raises(br.RestoreError) as exc:
        br.apply_bundle(path, PASSWORD, settings=settings, database_url="postgresql://u@h/d", tag="t3")
    assert exc.value.code == "too_new"
    assert not FakePg.instances  # nothing was piped to the database


def test_pg_connection_keeps_password_out_of_argv() -> None:
    args, env = br.pg_connection("postgresql+asyncpg://me:p%40ss@db:5433/main?sslmode=require")
    assert args == ["--host", "db", "--port", "5433", "--username", "me", "--dbname", "main"]
    assert env["PGPASSWORD"] == "p@ss" and env["PGSSLMODE"] == "require"


# ---- media swap ------------------------------------------------------------------------------


def _tree(root: Path) -> dict[str, bytes]:
    return {
        str(p.relative_to(root)).replace(os.sep, "/"): p.read_bytes()
        for p in sorted(root.rglob("*"))
        if p.is_file()
    }


def test_swap_media_replaces_everything(tmp_path: Path) -> None:
    root = tmp_path / "media"
    (root / "old").mkdir(parents=True)
    (root / "old" / "x.png").write_bytes(b"old")
    (root / "top.png").write_bytes(b"old-top")
    incoming = br.incoming_dir(root, "s1")
    (incoming / "new").mkdir(parents=True)
    (incoming / "new" / "y.png").write_bytes(b"new")
    br.swap_media(root, "s1")
    assert _tree(root) == {"new/y.png": b"new"}
    assert sorted(p.name for p in root.iterdir()) == ["new"]  # no .incoming / .old left behind


def test_swap_media_failure_keeps_old_files(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "media"
    (root / "old").mkdir(parents=True)
    (root / "old" / "x.png").write_bytes(b"old")
    (root / "top.png").write_bytes(b"old-top")
    before = _tree(root)
    incoming = br.incoming_dir(root, "s2")
    (incoming / "a").mkdir(parents=True)
    (incoming / "a" / "1.png").write_bytes(b"1")
    (incoming / "b.png").write_bytes(b"2")
    real = br._move
    calls = {"n": 0}

    def flaky(src: Path, dst: Path) -> None:
        calls["n"] += 1
        if src.parent == incoming and src.name == "b.png":  # fail on the second new entry
            raise OSError("simulated failure")
        real(src, dst)

    monkeypatch.setattr(br, "_move", flaky)
    with pytest.raises(OSError, match="simulated"):
        br.swap_media(root, "s2")
    assert _tree(root) == before
    assert sorted(p.name for p in root.iterdir()) == ["old", "top.png"]


def test_swap_media_without_incoming_fails_cleanly(tmp_path: Path) -> None:
    root = tmp_path / "media"
    root.mkdir()
    (root / "keep.png").write_bytes(b"k")
    with pytest.raises(br.RestoreError):
        br.swap_media(root, "none")
    assert (root / "keep.png").read_bytes() == b"k"


# ---- API gate --------------------------------------------------------------------------------


def test_maintenance_returns_503_except_health_and_status(settings: Settings) -> None:
    from heardloop.api.main import create_app

    br.set_maintenance(settings, uuid.uuid4())
    http = TestClient(create_app(), base_url="https://testserver")  # no lifespan: no database needed
    blocked = http.get("/api/v1/meta")
    assert blocked.status_code == 503 and blocked.json() == {"detail": "maintenance"}
    assert blocked.headers.get("retry-after") == "30"
    assert blocked.headers.get("x-content-type-options") == "nosniff"  # security headers still apply
    assert (
        http.post("/api/v1/auth/login", json={}, headers={"X-Requested-With": "heardloop"}).status_code == 503
    )
    rid = uuid.uuid4()
    # The restore status stays reachable (404 here only because this id is unknown).
    status_res = http.get(f"/api/v1/backup/restores/{rid}/status")
    assert status_res.status_code == 404 and status_res.json()["detail"] == "not_found"
    br.clear_maintenance(settings)
    assert http.get("/api/v1/meta").status_code == 200


def test_status_reads_state_file_without_session(settings: Settings) -> None:
    from heardloop.api.main import create_app

    rid = uuid.uuid4()
    job = br.RestoreJob(id=rid, user_id=uuid.uuid4(), path=br.upload_path(settings, rid), size=1)
    job.status, job.step, job.error = "failed", "rekey", "restore_failed"
    br.persist_state(settings, job)
    http = TestClient(create_app(), base_url="https://testserver")
    res = http.get(f"/api/v1/backup/restores/{rid}/status")
    assert res.status_code == 200
    assert res.json() == {"step": "rekey", "status": "failed", "error": "restore_failed"}


def test_confirm_words_include_english_and_hebrew() -> None:
    assert "RESTORE" in br.CONFIRM_WORDS and len(br.CONFIRM_WORDS) == 2
    assert all(len(word) >= 5 for word in br.CONFIRM_WORDS)


def test_worker_idles_while_maintenance_flag_exists(settings: Settings) -> None:
    from heardloop.worker import main as worker_main

    assert worker_main.maintenance_active is br.maintenance_active  # the loop's guard is this exact check
    br.set_maintenance(settings, uuid.uuid4())
    assert worker_main.maintenance_active(settings)
