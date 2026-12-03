"""Build a streamed encrypted full-backup file into the staging directory.

Flow: one ``pg_dump`` pass is hashed while writing an encrypted sidecar on staging; then the
final ``.hlbackup`` is assembled (manifest, decrypted dump stream, media files, token key) and
encrypted. Nothing unencrypted is written to durable disk; only the final bundle (mode 0600)
and the short-lived encrypted sidecar remain on staging.
"""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from heardloop import backup_bundle as bb
from heardloop.config import Settings, get_settings
from heardloop.models import MediaAsset, Membership, Post, User, Workspace, WorkspaceRole
from heardloop.version import app_version

log = logging.getLogger("heardloop.backup_export")

TRIGGER_NAME = "run-backup-now"
TRIGGER_MIN_INTERVAL_SEC = 600  # API 429 + backup service rate limit
EXPORT_TTL_SECONDS = 3600
_PG_DUMP_ARGS = ("--format=custom", "--compress=6", "--no-owner", "--no-privileges")
_VERSION_RE = re.compile(r"(\d+)\.")


def pg_tool(name: str, *, settings: Settings | None = None) -> str:
    """Resolve ``pg_dump`` / ``pg_restore`` without trusting a distro ``pg_wrapper`` on PATH.

    Prefers ``PG_BIN_DIR/<name>`` when that file exists; otherwise ``shutil.which(name)``.
    """
    cfg = settings or get_settings()
    candidate = Path(cfg.pg_bin_dir) / name
    if candidate.is_file() and os.access(candidate, os.X_OK):
        return str(candidate)
    found = shutil.which(name)
    if found:
        return found
    raise RuntimeError(f"{name} is not available (checked {candidate} and PATH)")


@dataclass
class ExportJob:
    id: uuid.UUID
    user_id: uuid.UUID
    path: Path
    filename: str
    status: str = "running"  # running | ready | failed
    bytes_done: int = 0
    error: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    ready_at: datetime | None = None


@dataclass
class ExportRegistry:
    """In-process registry: one export at a time for the whole API process."""

    jobs: dict[uuid.UUID, ExportJob] = field(default_factory=dict)
    busy: bool = False

    def get(self, job_id: uuid.UUID) -> ExportJob | None:
        return self.jobs.get(job_id)


def staging_dir(settings: Settings) -> Path:
    return Path(settings.backup_staging_dir)


def trigger_path(settings: Settings) -> Path:
    return staging_dir(settings) / TRIGGER_NAME


def libpq_url(database_url: str) -> str:
    """Convert a SQLAlchemy URL (possibly ``+asyncpg``) to a libpq URL for ``pg_dump``."""
    raw = database_url.replace("postgresql+asyncpg://", "postgresql://", 1)
    return raw.replace("postgres+asyncpg://", "postgresql://", 1)


def pg_dump_version(*, settings: Settings | None = None) -> str:
    exe = pg_tool("pg_dump", settings=settings)
    try:
        out = subprocess.run(  # noqa: S603
            [exe, "--version"],
            check=True,
            capture_output=True,
            text=True,
            timeout=30,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise RuntimeError("pg_dump is not available") from exc
    text_out = (out.stdout or "").strip()
    match = _VERSION_RE.search(text_out)
    if not match or match.group(1) != "17":
        raise RuntimeError(f"pg_dump major version must be 17, got: {text_out!r}")
    parts = text_out.split()
    return parts[-1] if parts else text_out


def estimate_needed_bytes(db_bytes: int, media_bytes: int) -> int:
    return int((db_bytes + media_bytes) * 1.10) + 1_048_576


def free_space(path: Path) -> int:
    path.mkdir(parents=True, exist_ok=True)
    return shutil.disk_usage(path).free


async def database_size_bytes(session: AsyncSession) -> int:
    value = (await session.execute(text("SELECT pg_database_size(current_database())"))).scalar_one()
    return int(value)


async def alembic_revision(session: AsyncSession) -> str:
    value = (await session.execute(text("SELECT version_num FROM alembic_version"))).scalar_one()
    return str(value)


async def row_counts(session: AsyncSession) -> dict[str, int]:
    workspaces = int((await session.execute(select(func.count()).select_from(Workspace))).scalar_one())
    users = int((await session.execute(select(func.count()).select_from(User))).scalar_one())
    posts = int((await session.execute(select(func.count()).select_from(Post))).scalar_one())
    media_files = int((await session.execute(select(func.count()).select_from(MediaAsset))).scalar_one())
    return {
        "workspaces": workspaces,
        "users": users,
        "posts": posts,
        "media_files": media_files,
    }


async def membered_workspace_ids(session: AsyncSession) -> set[uuid.UUID]:
    """Workspace ids that have at least one membership. Empty workspaces belong to nobody."""
    rows = (await session.execute(select(Membership.workspace_id).distinct())).scalars().all()
    return set(rows)


async def unowned_workspace_names(session: AsyncSession, user_id: uuid.UUID) -> list[str]:
    """Names of membered workspaces the user does not own (sorted). Used in 403 / UI copy."""
    membered = await membered_workspace_ids(session)
    if not membered:
        return []
    owned = set(
        (
            await session.execute(
                select(Membership.workspace_id).where(
                    Membership.user_id == user_id, Membership.role == WorkspaceRole.OWNER
                )
            )
        )
        .scalars()
        .all()
    )
    missing = membered - owned
    if not missing:
        return []
    stmt = select(Workspace.name).where(Workspace.id.in_(missing)).order_by(Workspace.name)
    names = (await session.execute(stmt)).scalars().all()
    return list(names)


async def user_owns_every_workspace(session: AsyncSession, user_id: uuid.UUID) -> bool:
    """True when the user owns every workspace that has members (vacuous if there are none).

    Workspaces with zero memberships are ignored: they block nobody and still appear in backups.
    """
    return not await unowned_workspace_names(session, user_id)


def _pg_env(dsn: str) -> dict[str, str]:
    env = os.environ.copy()
    parsed = urlparse(dsn)
    if parsed.password:
        env["PGPASSWORD"] = unquote(parsed.password)
    return env


def _dump_to_encrypted_part(
    dsn: str, part: Path, *, settings: Settings | None = None
) -> tuple[str, int, str]:
    """Stream ``pg_dump`` through SHA-256 into an encrypted sidecar (never plaintext on disk).

    Returns ``(sha256_hex, plaintext_bytes, part_password)``. The password stays in memory only.
    """
    env = _pg_env(dsn)
    exe = pg_tool("pg_dump", settings=settings)
    proc = subprocess.Popen(  # noqa: S603
        [exe, *_PG_DUMP_ARGS, f"--dbname={dsn}"],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=env,
    )
    assert proc.stdout is not None
    import hashlib

    digest = hashlib.sha256()
    total = 0
    part_password = os.urandom(32).hex()
    try:
        with part.open("wb") as out:
            writer = bb.EncryptingWriter(out, part_password, n=2**10, chunk_size=bb.CHUNK_SIZE)
            try:
                while True:
                    block = proc.stdout.read(1024 * 1024)
                    if not block:
                        break
                    digest.update(block)
                    total += len(block)
                    writer.write(block)
            finally:
                writer.close()
        err = proc.stderr.read() if proc.stderr else b""
        if proc.wait() != 0:
            message = err.decode("utf-8", errors="replace").strip()[:200] or "pg_dump failed"
            raise RuntimeError(message)
        os.chmod(part, 0o600)
    except Exception:
        part.unlink(missing_ok=True)
        raise
    return digest.hexdigest(), total, part_password


def _add_file(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o600
    tar.addfile(info, io.BytesIO(data))


def _add_stream(tar: tarfile.TarFile, name: str, fh: Any, size: int) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = size
    info.mtime = 0
    info.mode = 0o600
    tar.addfile(info, fh)


class _CountingReader:
    def __init__(self, inner: Any, on_delta: Callable[[int], None] | None) -> None:
        self._inner = inner
        self._on_delta = on_delta

    def read(self, n: int = -1) -> bytes:
        data = self._inner.read(n)
        if data and self._on_delta:
            self._on_delta(len(data))
        return data


def build_export_file(
    *,
    settings: Settings,
    password: str,
    dsn: str,
    token_key_b64: str,
    counts: dict[str, int],
    alembic: str,
    dest: Path,
    on_bytes: Callable[[int], None] | None = None,
) -> None:
    """Write ``dest`` as an encrypted bundle. Raises on failure; removes partials."""
    media_root = settings.media_root
    media_bytes = bb.media_total_bytes(media_root)
    created_at = datetime.now(UTC)
    dump_ver = pg_dump_version(settings=settings)
    tmp = dest.with_suffix(dest.suffix + ".partial")
    part = dest.with_suffix(dest.suffix + ".dbpart")
    for path in (tmp, part, dest):
        path.unlink(missing_ok=True)

    reported = 0

    def bump(n: int) -> None:
        nonlocal reported
        reported += n
        if on_bytes:
            on_bytes(reported)

    try:
        db_sha256, db_bytes, part_password = _dump_to_encrypted_part(dsn, part, settings=settings)
        manifest = bb.build_manifest(
            app_version=app_version(),
            alembic_revision=alembic,
            created_at=created_at,
            pg_dump_version=dump_ver,
            counts=counts,
            db_bytes=db_bytes,
            media_bytes=media_bytes,
            db_sha256=db_sha256,
        )
        manifest_bytes = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("utf-8")

        with tmp.open("wb") as out:

            def add_members(tar: tarfile.TarFile) -> None:
                _add_file(tar, "manifest.json", manifest_bytes)
                bump(len(manifest_bytes))
                with part.open("rb") as enc_fh:
                    reader = bb.DecryptingReader(enc_fh, part_password)
                    _add_stream(tar, "db.dump", _CountingReader(reader, bump), db_bytes)
                    # Drain any padding the tar reader did not consume, then require a clean end.
                    while reader.read(1024 * 1024):
                        pass
                    reader.ensure_consumed()
                root = os.fspath(media_root)
                if os.path.isdir(root):
                    for dirpath, _dns, filenames in os.walk(root):
                        for name in sorted(filenames):
                            full = os.path.join(dirpath, name)
                            if not os.path.isfile(full):
                                continue
                            rel = os.path.relpath(full, root).replace(os.sep, "/")
                            size = os.path.getsize(full)
                            with open(full, "rb") as fh:
                                _add_stream(tar, f"media/{rel}", _CountingReader(fh, bump), size)
                key_bytes = token_key_b64.encode("ascii")
                _add_file(tar, "key/token_key", key_bytes)
                bump(len(key_bytes))

            bb.write_encrypted_tar_streaming(out, password, add_members)
        os.chmod(tmp, 0o600)
        tmp.replace(dest)
        os.chmod(dest, 0o600)
    except Exception:
        tmp.unlink(missing_ok=True)
        dest.unlink(missing_ok=True)
        raise
    finally:
        part.unlink(missing_ok=True)


async def collect_export_inputs(session: AsyncSession, settings: Settings) -> tuple[dict[str, int], str, int]:
    """counts, alembic revision, media_bytes (for free-space check)."""
    counts = await row_counts(session)
    alembic = await alembic_revision(session)
    media_bytes = await asyncio.to_thread(bb.media_total_bytes, settings.media_root)
    return counts, alembic, media_bytes


def sweep_expired(registry: ExportRegistry, settings: Settings, now: datetime | None = None) -> None:
    """Delete export files older than one hour and drop their jobs."""
    now = now or datetime.now(UTC)
    staging = staging_dir(settings)
    if staging.is_dir():
        for path in staging.glob("heardloop-backup-*.hlbackup*"):
            try:
                age = now.timestamp() - path.stat().st_mtime
            except OSError:
                continue
            if age >= EXPORT_TTL_SECONDS:
                path.unlink(missing_ok=True)
    for job in list(registry.jobs.values()):
        age = (now - (job.ready_at or job.created_at)).total_seconds()
        if age >= EXPORT_TTL_SECONDS:
            job.path.unlink(missing_ok=True)
            registry.jobs.pop(job.id, None)


def trigger_recently_requested(settings: Settings, *, now: float | None = None) -> bool:
    """True when the trigger file's mtime is newer than ``TRIGGER_MIN_INTERVAL_SEC`` ago."""
    path = trigger_path(settings)
    try:
        mtime = path.stat().st_mtime
    except OSError:
        return False
    clock = time.time() if now is None else now
    return (clock - mtime) < TRIGGER_MIN_INTERVAL_SEC


def write_run_now_trigger(settings: Settings) -> None:
    """(Re)write the trigger so its mtime changes. The backup service never mutates this file;
    it tracks the last handled mtime under ``/backups/.last-trigger`` (owned by uid 70).
    """
    path = trigger_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o666)
    try:
        os.write(fd, b"1\n")
    finally:
        os.close(fd)
    # Ensure mtime advances even on filesystems with coarse resolution.
    now = time.time()
    os.utime(path, (now, now))
