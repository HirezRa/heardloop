"""Restore the whole instance from an encrypted ``.hlbackup`` file (Prompt 48 Issue C).

Flow (see ``run_restore``): maintenance flag on -> safety copy of the current state -> disconnect other
database sessions -> ``pg_restore`` from the decrypted stream -> media swap -> re-key (when the file was made
with another ``HEARDLOOP_TOKEN_KEY``) -> ``alembic upgrade head`` -> sessions wiped, maintenance off.
A failure after the database was touched restores the safety copy the same way.

Rules this module keeps:
* The decrypted backup is only ever streamed (pipes, the media folder); plain data never lands on staging.
* Nothing secret is logged or stored in the small state file (step, status, a short error code).
* ``MAINTENANCE`` lives on the staging volume: the API answers 503 and the worker idles while it exists.
"""

from __future__ import annotations

import asyncio
import contextlib
import hashlib
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
import threading
import uuid
from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from functools import lru_cache
from pathlib import Path
from typing import IO, Any, BinaryIO
from urllib.parse import parse_qs, unquote, urlparse

from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.pool import NullPool

from heardloop import audit
from heardloop import backup_bundle as bb
from heardloop.backup_export import (
    build_export_file,
    collect_export_inputs,
    libpq_url,
    pg_tool,
    staging_dir,
)
from heardloop.config import Settings
from heardloop.delivery import webhook_secret_context
from heardloop.keycheck import META_KEY, fingerprint
from heardloop.models import (
    AppMeta,
    LinkedInAccount,
    RecoveryCode,
    User,
    UserSession,
    Workspace,
)
from heardloop.security.crypto import TokenDecryptionError, TokenProtector
from heardloop.security_notice import RECOVERY_CODES_RESET, notify_security
from heardloop.timeutil import utcnow
from heardloop.version import app_version

log = logging.getLogger("heardloop.backup_restore")

MAINTENANCE_NAME = "MAINTENANCE"
SAFETY_PREFIX = "before-restore-"
UPLOAD_TTL_SECONDS = 2 * 3600
# Typed by the user to confirm. The Hebrew word is written as escapes: committed source stays ASCII.
CONFIRM_WORDS = frozenset({"RESTORE", "\u05e9\u05d7\u05d6\u05d5\u05e8"})

STEPS = (
    "maintenance",
    "safety_copy",
    "disconnect",
    "database",
    "media",
    "rekey",
    "migrate",
    "finalize",
)

MAX_MANIFEST_BYTES = 1024 * 1024
MAX_KEY_BYTES = 1024
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_TEMP_MEDIA_PREFIXES = (".incoming-", ".old-")
_BLOCK = 1024 * 1024


class RestoreError(Exception):
    """A restore step failed. ``code`` is a short, secret-free reason shown to the user."""

    def __init__(self, code: str, message: str | None = None) -> None:
        super().__init__(message or code)
        self.code = code


# --------------------------------------------------------------------------------------------------
# Paths, maintenance flag, state file
# --------------------------------------------------------------------------------------------------


def maintenance_path(settings: Settings) -> Path:
    return staging_dir(settings) / MAINTENANCE_NAME


def maintenance_active(settings: Settings) -> bool:
    """True while a restore holds the instance. Cheap (one stat): called per request and per worker loop."""
    try:
        return maintenance_path(settings).exists()
    except OSError:
        return False


def set_maintenance(settings: Settings, restore_id: uuid.UUID) -> None:
    path = maintenance_path(settings)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {"restore_id": str(restore_id), "started_at": datetime.now(UTC).isoformat()}
    tmp = path.with_name(path.name + ".tmp")
    # 0644: the worker container reads it too (read-only mount); there is nothing secret in it.
    fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o644)
    try:
        os.write(fd, json.dumps(payload).encode("ascii"))
    finally:
        os.close(fd)
    tmp.replace(path)


def clear_maintenance(settings: Settings) -> None:
    maintenance_path(settings).unlink(missing_ok=True)


def maintenance_restore_id(settings: Settings) -> uuid.UUID | None:
    try:
        data = json.loads(maintenance_path(settings).read_text(encoding="ascii"))
        return uuid.UUID(str(data["restore_id"]))
    except (OSError, ValueError, KeyError, TypeError):
        return None


def upload_path(settings: Settings, restore_id: uuid.UUID) -> Path:
    return staging_dir(settings) / f"{restore_id}.hlbackup"


def state_path(settings: Settings, restore_id: uuid.UUID) -> Path:
    return staging_dir(settings) / f"restore-{restore_id}.json"


@dataclass
class RestoreJob:
    id: uuid.UUID
    user_id: uuid.UUID
    path: Path
    size: int
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    status: str = "uploaded"  # uploaded | inspected | running | done | failed
    step: str = "uploaded"
    error: str | None = None
    verdict: str | None = None
    summary: dict[str, Any] | None = None
    key_differs: bool = False
    safety_path: Path | None = None
    # Ephemeral pack password for nightly→bundle restores; never written to the state file.
    bundle_password: str | None = None

    def public(self) -> dict[str, str | None]:
        return {"step": self.step, "status": self.status, "error": self.error}


@dataclass
class RestoreRegistry:
    """In-process registry. One restore at a time for the whole API process."""

    jobs: dict[uuid.UUID, RestoreJob] = field(default_factory=dict)
    # Held while a restore is being started, so two requests cannot both pass the "nothing running" check.
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    tasks: set[asyncio.Task[None]] = field(default_factory=set)

    def get(self, restore_id: uuid.UUID) -> RestoreJob | None:
        return self.jobs.get(restore_id)

    @property
    def busy(self) -> bool:
        return any(j.status == "running" for j in self.jobs.values())


def persist_state(settings: Settings, job: RestoreJob) -> None:
    """Small state file on staging: step, status and a short error code. Never secrets."""
    path = state_path(settings, job.id)
    payload = {
        "id": str(job.id),
        "step": job.step,
        "status": job.status,
        "error": job.error,
        "updated_at": datetime.now(UTC).isoformat(),
    }
    tmp = path.with_name(path.name + ".tmp")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd = os.open(tmp, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
        try:
            os.write(fd, json.dumps(payload).encode("ascii"))
        finally:
            os.close(fd)
        tmp.replace(path)
    except OSError:
        log.warning("Could not write the restore state file", extra={"restore_id": str(job.id)})


def load_state(settings: Settings, restore_id: uuid.UUID) -> dict[str, str | None] | None:
    try:
        data = json.loads(state_path(settings, restore_id).read_text(encoding="ascii"))
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("id") != str(restore_id):
        return None
    return {
        "step": str(data.get("step") or ""),
        "status": str(data.get("status") or ""),
        "error": data.get("error") if isinstance(data.get("error"), str) else None,
    }


def recover_interrupted(registry: RestoreRegistry, settings: Settings) -> uuid.UUID | None:
    """API start: a MAINTENANCE flag with no restore running in this process means the last run died.

    The flag stays (the database may be half-restored); the restore is marked failed so the UI can say so.
    """
    if not maintenance_active(settings) or registry.busy:
        return None
    restore_id = maintenance_restore_id(settings)
    log.error(
        "Maintenance flag found at start-up: a restore was interrupted",
        extra={"restore_id": str(restore_id) if restore_id else None},
    )
    if restore_id is None:
        return None
    previous = load_state(settings, restore_id) or {}
    job = RestoreJob(
        id=restore_id,
        user_id=uuid.UUID(int=0),
        path=upload_path(settings, restore_id),
        size=0,
        status="failed",
        step=previous.get("step") or "unknown",
        error="interrupted",
    )
    registry.jobs[restore_id] = job
    persist_state(settings, job)
    return restore_id


def sweep_uploads(registry: RestoreRegistry, settings: Settings, now: datetime | None = None) -> None:
    """Delete uploads nobody started within two hours (and abandoned partial uploads)."""
    now = now or datetime.now(UTC)
    staging = staging_dir(settings)
    running = {j.path for j in registry.jobs.values() if j.status == "running"}
    if staging.is_dir():
        for pattern in ("*.hlbackup", "*.hlbackup.part"):
            for path in staging.glob(pattern):
                if path.name.startswith(SAFETY_PREFIX) or path.name.startswith("heardloop-backup-"):
                    continue
                if path in running:
                    continue
                try:
                    age = now.timestamp() - path.stat().st_mtime
                except OSError:
                    continue
                if age >= UPLOAD_TTL_SECONDS:
                    path.unlink(missing_ok=True)
    for job in list(registry.jobs.values()):
        if job.status in ("uploaded", "inspected") and not job.path.exists():
            registry.jobs.pop(job.id, None)


class UploadWriter:
    """Streams an upload to ``<id>.hlbackup.part`` (mode 0600) and renames it when complete."""

    def __init__(self, dest: Path) -> None:
        self.dest = dest
        self.part = dest.with_name(dest.name + ".part")
        self.size = 0
        self._head = bytearray()
        dest.parent.mkdir(parents=True, exist_ok=True)
        self._fh: BinaryIO | None = os.fdopen(
            os.open(self.part, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb"
        )

    def write(self, chunk: bytes) -> None:
        assert self._fh is not None
        if len(self._head) < len(bb.MAGIC):
            self._head.extend(chunk[: len(bb.MAGIC) - len(self._head)])
        self._fh.write(chunk)
        self.size += len(chunk)

    def has_magic(self) -> bool:
        return bytes(self._head[: len(bb.MAGIC)]) == bb.MAGIC

    def finish(self) -> None:
        assert self._fh is not None
        self._fh.close()
        self._fh = None
        os.chmod(self.part, 0o600)
        self.part.replace(self.dest)

    def abort(self) -> None:
        if self._fh is not None:
            with contextlib.suppress(OSError):
                self._fh.close()
            self._fh = None
        self.part.unlink(missing_ok=True)


# --------------------------------------------------------------------------------------------------
# Reading a bundle
# --------------------------------------------------------------------------------------------------


def parse_version(value: str) -> tuple[int, int, int] | None:
    if not _VERSION_RE.fullmatch(value):
        return None
    a, b, c = (int(x) for x in value.split("."))
    return a, b, c


def migrations_dir() -> Path:
    import heardloop

    return Path(heardloop.__file__).resolve().parent.parent / "migrations"


def alembic_config() -> Config:
    """Same migrations as the image's ``alembic upgrade head``, without an ini file.

    Without ``alembic.ini`` the environment script does not call ``fileConfig``, so running it inside the
    API process leaves the application's logging untouched.
    """
    cfg = Config()
    cfg.set_main_option("script_location", str(migrations_dir()))
    return cfg


@lru_cache
def known_revisions() -> frozenset[str]:
    script = ScriptDirectory.from_config(alembic_config())
    return frozenset(rev.revision for rev in script.walk_revisions())


def upgrade_to_head() -> None:
    """Blocking: the environment script starts its own event loop, so call this from a worker thread."""
    command.upgrade(alembic_config(), "head")


def _validate_manifest(raw: bytes) -> dict[str, Any]:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise bb.BundleError("invalid manifest") from exc
    if not isinstance(data, dict) or data.get("format") != bb.FORMAT:
        raise bb.BundleError("unsupported manifest")
    version = data.get("app_version")
    revision = data.get("alembic_revision")
    counts = data.get("counts")
    sha = data.get("sha256")
    if not isinstance(version, str) or parse_version(version) is None:
        raise bb.BundleError("invalid manifest version")
    if not isinstance(revision, str) or not revision or len(revision) > 64:
        raise bb.BundleError("invalid manifest revision")
    if not isinstance(data.get("created_at"), str):
        raise bb.BundleError("invalid manifest date")
    if not isinstance(counts, dict) or any(
        not isinstance(counts.get(k), int) or isinstance(counts.get(k), bool) or counts[k] < 0
        for k in ("workspaces", "users", "posts", "media_files")
    ):
        raise bb.BundleError("invalid manifest counts")
    for key in ("db_bytes", "media_bytes"):
        value = data.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value < 0:
            raise bb.BundleError("invalid manifest sizes")
    if not isinstance(sha, str) or not _SHA_RE.fullmatch(sha):
        raise bb.BundleError("invalid manifest checksum")
    return data


def compatibility(manifest: dict[str, Any]) -> str:
    """``ok`` (same or older, revision known: it will be upgraded) or ``too_new``."""
    theirs = parse_version(str(manifest["app_version"]))
    ours = parse_version(app_version())
    if theirs is not None and ours is not None and theirs > ours:
        return "too_new"
    if str(manifest["alembic_revision"]) not in known_revisions():
        return "too_new"
    return "ok"


def summarize_manifest(manifest: dict[str, Any]) -> dict[str, Any]:
    """What the user sees before restoring. No names, e-mails or anything from the data itself."""
    counts = manifest["counts"]
    return {
        "created_at": manifest["created_at"],
        "app_version": manifest["app_version"],
        "counts": {k: int(counts[k]) for k in ("workspaces", "users", "posts", "media_files")},
        "db_bytes": int(manifest["db_bytes"]),
        "media_bytes": int(manifest["media_bytes"]),
    }


def safe_media_rel(member_name: str) -> str:
    rel = member_name[len("media/") :]
    parts = rel.split("/")
    if (
        not rel
        or "\\" in rel
        or "\x00" in rel
        or rel.startswith("/")
        or any(p in ("", ".", "..") for p in parts)
        or parts[0].startswith(_TEMP_MEDIA_PREFIXES)
    ):
        raise bb.BundleError("unsafe media path")
    return rel


def _classify(name: str) -> str:
    if name == "manifest.json":
        return "manifest"
    if name == "db.dump":
        return "db"
    if name == "key/token_key":
        return "key"
    if name.startswith("media/"):
        safe_media_rel(name)
        return "media"
    raise bb.BundleError("unexpected member")


_RANK = {"manifest": 0, "db": 1, "media": 2, "key": 3}


class _Bundle:
    """Context manager over an encrypted bundle: validated tar members, in order, streamed."""

    def __init__(self, path: Path, password: str) -> None:
        self._path = path
        self._password = password
        self._fh: BinaryIO | None = None
        self._reader: bb.DecryptingReader | None = None
        self._tar: tarfile.TarFile | None = None

    def __enter__(self) -> _Bundle:
        self._fh = self._path.open("rb")
        try:
            self._reader = bb.DecryptingReader(self._fh, self._password)
            self._tar = tarfile.open(fileobj=self._reader, mode="r|")
        except BaseException:
            self._fh.close()
            raise
        return self

    def __exit__(self, *_exc: object) -> None:
        if self._tar is not None:
            with contextlib.suppress(Exception):
                self._tar.close()
        if self._fh is not None:
            self._fh.close()

    def members(self) -> Iterator[tuple[str, str, IO[bytes]]]:
        assert self._tar is not None
        last_rank = -1
        seen: set[str] = set()
        while True:
            info = self._tar.next()
            if info is None:
                break
            if not info.isreg():
                raise bb.BundleError("unexpected member type")
            kind = _classify(info.name)
            rank = _RANK[kind]
            if rank < last_rank or (kind != "media" and kind in seen):
                raise bb.BundleError("members out of order")
            if not seen and kind != "manifest":
                raise bb.BundleError("manifest must come first")
            last_rank = rank
            seen.add(kind)
            fobj = self._tar.extractfile(info)
            if fobj is None:
                raise bb.BundleError("missing tar member")
            yield info.name, kind, fobj
        if not {"manifest", "db", "key"} <= seen:
            raise bb.BundleError("incomplete bundle")

    def finish(self) -> None:
        """Drain what tar left (padding), then require a clean end: no truncation, nothing trailing."""
        assert self._reader is not None
        while self._reader.read(_BLOCK):
            pass
        self._reader.ensure_consumed()


def _read_capped(fobj: BinaryIO, limit: int) -> bytes:
    data = fobj.read(limit + 1)
    if len(data) > limit:
        raise bb.BundleError("member too large")
    return data


def _decode_key(raw: bytes) -> str:
    try:
        key = raw.decode("ascii").strip()
        TokenProtector(key)  # validates: Base64 of exactly 32 bytes
    except (UnicodeDecodeError, ValueError) as exc:
        raise bb.BundleError("invalid key member") from exc
    return key


# --------------------------------------------------------------------------------------------------
# pg_restore plumbing
# --------------------------------------------------------------------------------------------------


def pg_connection(database_url: str) -> tuple[list[str], dict[str, str]]:
    """libpq arguments and environment for a SQLAlchemy URL. The password goes in PGPASSWORD, not argv."""
    parsed = urlparse(libpq_url(database_url))
    query = parse_qs(parsed.query)
    env = os.environ.copy()
    args: list[str] = []
    host = parsed.hostname or (query.get("host") or [""])[0]
    if host:
        args += ["--host", host]
    if parsed.port:
        args += ["--port", str(parsed.port)]
    if parsed.username:
        args += ["--username", unquote(parsed.username)]
    args += ["--dbname", unquote(parsed.path.lstrip("/"))]
    if parsed.password:
        env["PGPASSWORD"] = unquote(parsed.password)
    if query.get("sslmode"):
        env["PGSSLMODE"] = query["sslmode"][0]
    return args, env


class _PgProc:
    """A ``pg_restore`` process fed from a stream. Keeps only the first line of its error output."""

    def __init__(self, argv: list[str], env: dict[str, str]) -> None:
        self._proc = subprocess.Popen(  # noqa: S603
            argv,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
            env=env,
        )
        self._err = bytearray()
        self.stdin_closed_early = False
        self._thread = threading.Thread(target=self._drain, daemon=True)
        self._thread.start()

    def _drain(self) -> None:
        stream = self._proc.stderr
        if stream is None:
            return
        for block in iter(lambda: stream.read(4096), b""):
            if len(self._err) < 4096:
                self._err.extend(block[: 4096 - len(self._err)])

    def write(self, data: bytes) -> None:
        if self.stdin_closed_early or self._proc.stdin is None:
            return
        try:
            self._proc.stdin.write(data)
        except (BrokenPipeError, OSError):
            self.stdin_closed_early = True

    def finish(self) -> int:
        if self._proc.stdin is not None:
            with contextlib.suppress(BrokenPipeError, OSError):
                self._proc.stdin.close()
        code = self._proc.wait()
        self._thread.join(timeout=10)
        return code

    def kill(self) -> None:
        with contextlib.suppress(OSError):
            self._proc.kill()
        with contextlib.suppress(Exception):
            self._proc.wait(timeout=10)

    @property
    def error_line(self) -> str:
        text_out = self._err.decode("utf-8", errors="replace").strip()
        return (text_out.splitlines() or [""])[0][:200]


def _spawn_pg(argv: list[str], env: dict[str, str]) -> _PgProc:
    return _PgProc(argv, env)


def _pump_db_dump(fobj: BinaryIO, sink: _PgProc | None) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    try:
        while True:
            block = fobj.read(_BLOCK)
            if not block:
                break
            digest.update(block)
            total += len(block)
            if sink is not None:
                sink.write(block)
    except BaseException:
        if sink is not None:
            sink.kill()
        raise
    return digest.hexdigest(), total


# --------------------------------------------------------------------------------------------------
# Inspect: verify everything, write nothing
# --------------------------------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class InspectResult:
    verdict: str  # ok | too_new | bad_password | damaged
    summary: dict[str, Any] | None = None
    key_differs: bool = False


def inspect_bundle(path: Path, password: str, *, settings: Settings, running_key_b64: str) -> InspectResult:
    """Decrypt and verify the whole file: every chunk, tar structure, db.dump checksum, ``pg_restore --list``.

    Nothing is written to disk. Raises ``RuntimeError`` when ``pg_restore`` is not installed.
    """
    try:
        return _inspect(path, password, settings, running_key_b64)
    except bb.WrongPasswordError:
        return InspectResult("bad_password")
    except (bb.BundleError, tarfile.TarError, EOFError):
        return InspectResult("damaged")


def _inspect(path: Path, password: str, settings: Settings, running_key_b64: str) -> InspectResult:
    manifest: dict[str, Any] | None = None
    key_b64: str | None = None
    media_bytes = 0
    with _Bundle(path, password) as bundle:
        for _name, kind, fobj in bundle.members():
            if kind == "manifest":
                manifest = _validate_manifest(_read_capped(fobj, MAX_MANIFEST_BYTES))
                if compatibility(manifest) == "too_new":
                    return InspectResult("too_new", summary=summarize_manifest(manifest))
            elif kind == "db":
                assert manifest is not None
                sink = _spawn_pg([pg_tool("pg_restore", settings=settings), "--list"], os.environ.copy())
                digest, size = _pump_db_dump(fobj, sink)
                code = sink.finish()
                if code != 0:
                    raise bb.BundleError("pg_restore cannot read the dump")
                if digest != manifest["sha256"] or size != manifest["db_bytes"]:
                    raise bb.BundleError("dump checksum mismatch")
            elif kind == "media":
                media_bytes += _drain(fobj)
                assert manifest is not None
                if media_bytes > manifest["media_bytes"]:
                    raise bb.BundleError("media larger than the manifest says")
            else:
                key_b64 = _decode_key(_read_capped(fobj, MAX_KEY_BYTES))
        bundle.finish()
    assert manifest is not None and key_b64 is not None
    if media_bytes != manifest["media_bytes"]:
        raise bb.BundleError("media size mismatch")
    differs = fingerprint(key_b64) != fingerprint(running_key_b64)
    return InspectResult("ok", summary=summarize_manifest(manifest), key_differs=differs)


def _drain(fobj: BinaryIO) -> int:
    total = 0
    while True:
        block = fobj.read(_BLOCK)
        if not block:
            return total
        total += len(block)


def verify_password(path: Path, password: str) -> None:
    """Cheap check before a restore starts: authenticate the first chunk. Raises ``WrongPasswordError``."""
    with _Bundle(path, password) as bundle:
        reader = bundle._reader
        assert reader is not None
        reader.read(1)


# --------------------------------------------------------------------------------------------------
# Apply: database + media unpack (one streamed pass)
# --------------------------------------------------------------------------------------------------


def incoming_dir(media_root: Path, tag: str) -> Path:
    return media_root / f".incoming-{tag}"


def _write_member(fobj: BinaryIO, dest: Path) -> int:
    dest.parent.mkdir(parents=True, exist_ok=True)
    total = 0
    with dest.open("wb") as out:
        while True:
            block = fobj.read(_BLOCK)
            if not block:
                break
            out.write(block)
            total += len(block)
    return total


def apply_bundle(
    path: Path,
    password: str,
    *,
    settings: Settings,
    database_url: str,
    tag: str,
    on_step: Callable[[str], None] | None = None,
) -> str:
    """Restore the database from ``db.dump`` and unpack media into ``.incoming-<tag>``.

    Returns the token key stored in the bundle. Raises ``RestoreError`` / ``BundleError``; the caller
    removes the incoming folder. The media folder itself is not touched here (see ``swap_media``).
    """
    media_root = Path(settings.media_root)
    incoming = incoming_dir(media_root, tag)
    shutil.rmtree(incoming, ignore_errors=True)
    incoming.mkdir(parents=True)
    manifest: dict[str, Any] | None = None
    key_b64: str | None = None
    media_bytes = 0
    media_started = False
    with _Bundle(path, password) as bundle:
        for name, kind, fobj in bundle.members():
            if kind == "manifest":
                manifest = _validate_manifest(_read_capped(fobj, MAX_MANIFEST_BYTES))
                if compatibility(manifest) != "ok":
                    raise RestoreError("too_new")
            elif kind == "db":
                assert manifest is not None
                if on_step:
                    on_step("database")
                conn_args, env = pg_connection(database_url)
                argv = [
                    pg_tool("pg_restore", settings=settings),
                    "--clean",
                    "--if-exists",
                    "--no-owner",
                    "--no-privileges",
                    "--single-transaction",
                    "--exit-on-error",
                    *conn_args,
                ]
                sink = _spawn_pg(argv, env)
                digest, size = _pump_db_dump(fobj, sink)
                code = sink.finish()
                if code != 0:
                    log.error("pg_restore failed", extra={"detail": sink.error_line})
                    raise RestoreError("database_restore_failed")
                if digest != manifest["sha256"] or size != manifest["db_bytes"]:
                    raise RestoreError("checksum_mismatch")
            elif kind == "media":
                assert manifest is not None
                if not media_started:
                    media_started = True
                    if on_step:
                        on_step("media")
                size = _write_member(fobj, incoming / safe_media_rel(name))
                media_bytes += size
                if media_bytes > manifest["media_bytes"]:
                    raise bb.BundleError("media larger than the manifest says")
            else:
                key_b64 = _decode_key(_read_capped(fobj, MAX_KEY_BYTES))
        bundle.finish()
    assert manifest is not None and key_b64 is not None
    if media_bytes != manifest["media_bytes"]:
        raise bb.BundleError("media size mismatch")
    return key_b64


def _move(src: Path, dst: Path) -> None:
    src.rename(dst)


def _remove(path: Path) -> None:
    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
    else:
        path.unlink(missing_ok=True)


def swap_media(media_root: Path, tag: str) -> None:
    """Replace the media files with the unpacked ones. On failure the old files are back in place.

    The media root is a volume mount point and cannot itself be renamed, so its entries move one by one:
    old entries into ``.old-<tag>``, then the new ones in from ``.incoming-<tag>`` (same filesystem, so every
    move is an atomic rename).
    """
    incoming = incoming_dir(media_root, tag)
    old = media_root / f".old-{tag}"
    if not incoming.is_dir():
        raise RestoreError("media_missing")
    shutil.rmtree(old, ignore_errors=True)
    old.mkdir()
    moved_old: list[str] = []
    moved_new: list[str] = []
    try:
        for entry in sorted(media_root.iterdir()):
            if entry.name.startswith(_TEMP_MEDIA_PREFIXES):
                continue
            _move(entry, old / entry.name)
            moved_old.append(entry.name)
        for entry in sorted(incoming.iterdir()):
            _move(entry, media_root / entry.name)
            moved_new.append(entry.name)
    except BaseException:
        for name in moved_new:
            _remove(media_root / name)
        for name in moved_old:
            with contextlib.suppress(OSError):
                _move(old / name, media_root / name)
        shutil.rmtree(incoming, ignore_errors=True)
        with contextlib.suppress(OSError):
            old.rmdir()
        raise
    shutil.rmtree(incoming, ignore_errors=True)
    shutil.rmtree(old, ignore_errors=True)


# --------------------------------------------------------------------------------------------------
# Database housekeeping around the restore
# --------------------------------------------------------------------------------------------------


async def terminate_other_sessions(database_url: str) -> int:
    """End every other connection of this database role (the worker's included)."""
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text(
                    "SELECT count(pg_terminate_backend(pid)) FROM pg_stat_activity"
                    " WHERE datname = current_database() AND usename = current_user"
                    " AND pid <> pg_backend_pid()"
                )
            )
            return int(result.scalar_one())
    finally:
        await engine.dispose()


async def wipe_public_schema(database_url: str) -> None:
    """Empty ``public`` so ``pg_restore --clean`` is not blocked by newer tables' foreign keys.

    An older backup does not know about tables added later (e.g. ``ai_settings``). Those leftover
    objects keep FKs to ``users`` and make ``DROP CONSTRAINT users_pkey`` fail during ``--clean``.
    """
    engine = create_async_engine(database_url, poolclass=NullPool)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("DROP SCHEMA IF EXISTS public CASCADE"))
            await conn.execute(text("CREATE SCHEMA public"))
            await conn.execute(text("GRANT ALL ON SCHEMA public TO CURRENT_USER"))
            await conn.execute(text("GRANT ALL ON SCHEMA public TO public"))
    finally:
        await engine.dispose()


async def rekey_database(
    factory: async_sessionmaker[AsyncSession], *, old_key_b64: str, new_key_b64: str
) -> bool:
    """Re-encrypt every key-bound value with the running key, in one transaction. False when keys match.

    Covers exactly: TOTP secrets (``user-mfa:<id>``), LinkedIn access/refresh tokens
    (``linkedin-account:<id>``) and webhook signing secrets (``webhook_secret_context``). Recovery codes are
    HMACs with a pepper derived from the key, so they are deleted and their owners are told.
    """
    if fingerprint(old_key_b64) == fingerprint(new_key_b64):
        return False
    old = TokenProtector(old_key_b64)
    new = TokenProtector(new_key_b64)

    def move(value: str, context: str) -> str:
        try:
            return new.protect(old.unprotect(value, context), context)
        except TokenDecryptionError as exc:
            raise RestoreError("rekey_failed") from exc

    now = utcnow()
    async with factory() as db:
        try:
            users = (await db.execute(select(User).where(User.mfa_secret_encrypted.is_not(None)))).scalars()
            for user in users:
                assert user.mfa_secret_encrypted is not None
                user.mfa_secret_encrypted = move(user.mfa_secret_encrypted, f"user-mfa:{user.id}")
            accounts = (await db.execute(select(LinkedInAccount))).scalars()
            for account in accounts:
                context = f"linkedin-account:{account.id}"
                account.access_token_encrypted = move(account.access_token_encrypted, context)
                if account.refresh_token_encrypted:
                    account.refresh_token_encrypted = move(account.refresh_token_encrypted, context)
            workspaces = (
                await db.execute(select(Workspace).where(Workspace.webhook_secret_encrypted.is_not(None)))
            ).scalars()
            for workspace in workspaces:
                assert workspace.webhook_secret_encrypted is not None
                workspace.webhook_secret_encrypted = move(
                    workspace.webhook_secret_encrypted, webhook_secret_context(workspace.id)
                )
            await db.execute(delete(RecoveryCode))
            mfa_users = (
                (await db.execute(select(User.id).where(User.mfa_enabled_at.is_not(None)))).scalars().all()
            )
            for user_id in mfa_users:
                await notify_security(db, user_id, RECOVERY_CODES_RESET, now)
            meta = await db.get(AppMeta, META_KEY)
            if meta is None:
                db.add(AppMeta(key=META_KEY, value=fingerprint(new_key_b64), updated_at=now))
            else:
                meta.value = fingerprint(new_key_b64)
                meta.updated_at = now
            await db.commit()
        except BaseException:
            await db.rollback()
            raise
    return True


# --------------------------------------------------------------------------------------------------
# The restore itself
# --------------------------------------------------------------------------------------------------


@dataclass
class RestoreContext:
    settings: Settings
    job: RestoreJob
    password: str  # in memory only; also protects the safety copy
    engine: AsyncEngine
    factory: async_sessionmaker[AsyncSession]
    running_key_b64: str
    database_url: str
    actor_id: uuid.UUID
    ip_address: str | None = None
    key_changed: bool = False


def _set_step(ctx: RestoreContext, step: str) -> None:
    ctx.job.step = step
    persist_state(ctx.settings, ctx.job)
    log.info("Restore step", extra={"restore_id": str(ctx.job.id), "step": step})


async def _make_safety_copy(ctx: RestoreContext) -> Path:
    settings = ctx.settings
    async with ctx.factory() as db:
        counts, alembic, _media = await collect_export_inputs(db, settings)
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    dest = staging_dir(settings) / f"{SAFETY_PREFIX}{stamp}.hlbackup"
    await asyncio.to_thread(
        build_export_file,
        settings=settings,
        password=ctx.password,
        dsn=libpq_url(ctx.database_url),
        token_key_b64=ctx.running_key_b64,
        counts=counts,
        alembic=alembic,
        dest=dest,
    )
    for other in staging_dir(settings).glob(f"{SAFETY_PREFIX}*.hlbackup"):
        if other != dest:
            other.unlink(missing_ok=True)
    return dest


async def _apply(ctx: RestoreContext, bundle_path: Path, *, tag: str, report: bool) -> None:
    """Steps database .. migrate for one bundle (the uploaded file, or the safety copy on rollback)."""
    settings = ctx.settings
    media_root = Path(settings.media_root)

    def on_step(step: str) -> None:
        if report:
            _set_step(ctx, step)

    try:
        # Clear leftover tables from newer migrations before restoring an older dump.
        await wipe_public_schema(ctx.database_url)
        await ctx.engine.dispose()
        old_key = await asyncio.to_thread(
            apply_bundle,
            bundle_path,
            ctx.password,
            settings=settings,
            database_url=ctx.database_url,
            tag=tag,
            on_step=on_step,
        )
        if report:
            _set_step(ctx, "media")
        await asyncio.to_thread(swap_media, media_root, tag)
    finally:
        await asyncio.to_thread(shutil.rmtree, incoming_dir(media_root, tag), True)
    await ctx.engine.dispose()  # tables were replaced: drop pooled connections and cached statements
    if report:
        _set_step(ctx, "rekey")
    changed = await rekey_database(ctx.factory, old_key_b64=old_key, new_key_b64=ctx.running_key_b64)
    if report:
        ctx.key_changed = changed
        _set_step(ctx, "migrate")
    await asyncio.to_thread(upgrade_to_head)
    await ctx.engine.dispose()


async def _record_audit(ctx: RestoreContext, action: str, changes: dict[str, Any]) -> None:
    try:
        async with ctx.factory() as db:
            audit.record(
                db,
                action=action,
                entity="backup",
                entity_id=ctx.job.id,
                actor_id=ctx.actor_id,
                now=utcnow(),
                ip_address=ctx.ip_address,
                changes=changes,
            )
            await db.commit()
    except Exception:
        log.exception("Could not write the restore audit entry", extra={"action": action})


async def _finish_failed(ctx: RestoreContext, code: str, *, keep_maintenance: bool) -> None:
    job = ctx.job
    job.status = "failed"
    job.error = code
    if not keep_maintenance:
        await ctx.engine.dispose()
        await _record_audit(ctx, "backup.restore_failed", {"reason": code})
        clear_maintenance(ctx.settings)
    persist_state(ctx.settings, job)
    log.error("Restore failed", extra={"restore_id": str(job.id), "reason": code})


async def _rollback(ctx: RestoreContext) -> bool:
    """Put the safety copy back the same way. True when it worked."""
    safety = ctx.job.safety_path
    if safety is None or not safety.is_file():
        return False
    _set_step(ctx, "rollback")
    try:
        await ctx.engine.dispose()
        await terminate_other_sessions(ctx.database_url)
        await _apply(ctx, safety, tag=f"{ctx.job.id}-rollback", report=False)
    except Exception:
        log.exception("Rollback to the safety copy failed", extra={"restore_id": str(ctx.job.id)})
        return False
    return True


async def run_restore(ctx: RestoreContext) -> None:
    """The whole restore. Never raises: the outcome is in ``ctx.job`` (and the state file)."""
    job = ctx.job
    settings = ctx.settings
    touched = False
    try:
        _set_step(ctx, "maintenance")
        await asyncio.to_thread(set_maintenance, settings, job.id)
        _set_step(ctx, "safety_copy")
        try:
            job.safety_path = await _make_safety_copy(ctx)
        except Exception as exc:
            log.exception("Safety copy failed", extra={"restore_id": str(job.id)})
            raise RestoreError("safety_copy_failed") from exc
        _set_step(ctx, "disconnect")
        await asyncio.sleep(0.5)  # let the request that started us release its connection
        await ctx.engine.dispose()
        await terminate_other_sessions(ctx.database_url)
        touched = True
        await _apply(ctx, job.path, tag=str(job.id), report=True)
        _set_step(ctx, "finalize")
        async with ctx.factory() as db:
            await db.execute(delete(UserSession))  # the restored sessions belong to the old system
            audit.record(
                db,
                action="backup.restored",
                entity="backup",
                entity_id=job.id,
                actor_id=ctx.actor_id,
                now=utcnow(),
                ip_address=ctx.ip_address,
                changes={"key_changed": ctx.key_changed},
            )
            await db.commit()
    except asyncio.CancelledError:
        job.status = "failed"
        job.error = "interrupted"
        persist_state(settings, job)
        raise
    except Exception as exc:
        code = exc.code if isinstance(exc, RestoreError) else "restore_failed"
        if not isinstance(exc, RestoreError):
            log.exception("Restore failed", extra={"restore_id": str(job.id)})
        if touched:
            restored = await _rollback(ctx)
            await _finish_failed(ctx, code if restored else "rollback_failed", keep_maintenance=not restored)
        else:
            await _finish_failed(ctx, code, keep_maintenance=False)
    else:
        clear_maintenance(settings)
        await ctx.engine.dispose()
        job.status = "done"
        job.error = None
        persist_state(settings, job)
        log.info("Restore finished", extra={"restore_id": str(job.id)})
        with contextlib.suppress(OSError):
            job.path.unlink(missing_ok=True)
    finally:
        with contextlib.suppress(Exception):
            await asyncio.to_thread(shutil.rmtree, incoming_dir(Path(settings.media_root), str(job.id)), True)
