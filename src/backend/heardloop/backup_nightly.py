"""List and pack nightly backup sets for in-app restore (Prompt 50 / #147).

Manifests are world-readable (0644). Data files stay group-readable for the shared ``hlbackup``
group so the API can restore without world-readable dumps.

A nightly set is packed into a temporary ``.hlbackup`` so the existing restore pipeline
(maintenance, safety copy, rollback, audit, re-key) can run unchanged. The pack password is
ephemeral and never returned to the client. For encrypted sets the operator supplies
``BACKUP_PASSPHRASE`` once; it is never stored.
"""

from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import os
import re
import shutil
import subprocess
import tarfile
from dataclasses import dataclass
from datetime import UTC
from pathlib import Path
from typing import BinaryIO

from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

from heardloop import backup_bundle as bb
from heardloop.backup import MAX_MANIFEST_BYTES, BackupManifest, read_manifest
from heardloop.backup_export import pg_tool
from heardloop.config import Settings
from heardloop.version import app_version

log = logging.getLogger("heardloop.backup_nightly")

_SET_NAME = re.compile(r"^heardloop-\d{8}T\d{6}Z$")
MAX_LIST = 100
OPENSSL_MAGIC = b"Salted__"
OPENSSL_ITERATIONS = 600_000
_SHA_LINE = re.compile(r"^([0-9a-f]{64})  (.+)$")


class NightlyError(Exception):
    """Short stable code for the API (never includes paths or secrets)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class NightlySetInfo:
    set_name: str
    finished_at: str
    status: str
    encrypted: bool
    db_bytes: int
    media_bytes: int
    error: str | None


def backup_root(settings: Settings) -> Path:
    path = Path(settings.backup_manifest_path)
    return path.parent if settings.backup_manifest_path else Path("/backups")


def list_nightly_sets(settings: Settings) -> list[NightlySetInfo]:
    """Newest-first ok/failed manifests the API can read. Never returns file paths."""
    root = backup_root(settings)
    if not root.is_dir():
        return []
    found: list[tuple[str, BackupManifest]] = []
    try:
        names = sorted(root.glob("heardloop-*.json"), reverse=True)
    except OSError:
        return []
    for path in names:
        if path.name == "latest.json":
            continue
        set_name = path.stem
        if not _SET_NAME.fullmatch(set_name):
            continue
        if path.stat().st_size > MAX_MANIFEST_BYTES:
            continue
        read = read_manifest(str(path))
        if read.state != "ok" or read.manifest is None:
            continue
        if read.manifest.set_name != set_name:
            continue
        found.append((set_name, read.manifest))
        if len(found) >= MAX_LIST:
            break
    out: list[NightlySetInfo] = []
    for set_name, m in found:
        out.append(
            NightlySetInfo(
                set_name=set_name,
                finished_at=m.finished_at.isoformat(),
                status=m.status,
                encrypted=m.encrypted,
                db_bytes=m.db_bytes,
                media_bytes=m.media_bytes,
                error=m.error,
            )
        )
    return out


def nightly_set_paths(settings: Settings, set_name: str) -> tuple[Path, Path, Path] | None:
    """Return (manifest, dump_or_enc, media_or_enc) when the set looks complete, else None."""
    if not _SET_NAME.fullmatch(set_name):
        return None
    root = backup_root(settings)
    manifest = root / f"{set_name}.json"
    read = read_manifest(str(manifest))
    if read.state != "ok" or read.manifest is None or read.manifest.status != "ok":
        return None
    m = read.manifest
    if m.encrypted:
        dump = root / f"{set_name}.dump.enc"
        media = root / f"{set_name}-media.tar.gz.enc"
    else:
        dump = root / f"{set_name}.dump"
        media = root / f"{set_name}-media.tar.gz"
    if not dump.is_file() or not media.is_file():
        return None
    return manifest, dump, media


def openssl_encrypt_file(src: Path, dest: Path, passphrase: str) -> None:
    """OpenSSL ``enc -aes-256-cbc -pbkdf2 -iter 600000 -salt`` compatible (for tests)."""
    salt = os.urandom(8)
    key, iv = _openssl_key_iv(passphrase, salt)
    encryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).encryptor()
    padder = padding.PKCS7(128).padder()
    with src.open("rb") as inp, dest.open("wb") as out:
        out.write(OPENSSL_MAGIC + salt)
        while True:
            chunk = inp.read(1024 * 1024)
            if not chunk:
                break
            out.write(encryptor.update(padder.update(chunk)))
        out.write(encryptor.update(padder.finalize()))
        out.write(encryptor.finalize())
    os.chmod(dest, 0o600)


def openssl_decrypt_file(src: Path, dest: Path, passphrase: str) -> None:
    """Decrypt an OpenSSL salted AES-256-CBC file written by ``backup.sh``."""
    with src.open("rb") as inp:
        header = inp.read(16)
        if len(header) < 16 or header[:8] != OPENSSL_MAGIC:
            raise NightlyError("damaged")
        salt = header[8:16]
        key, iv = _openssl_key_iv(passphrase, salt)
        decryptor = Cipher(algorithms.AES(key), modes.CBC(iv)).decryptor()
        unpadder = padding.PKCS7(128).unpadder()
        try:
            with dest.open("wb") as out:
                while True:
                    chunk = inp.read(1024 * 1024)
                    if not chunk:
                        break
                    out.write(unpadder.update(decryptor.update(chunk)))
                out.write(unpadder.update(decryptor.finalize()))
                out.write(unpadder.finalize())
        except ValueError as exc:
            dest.unlink(missing_ok=True)
            raise NightlyError("bad_passphrase") from exc
    os.chmod(dest, 0o600)


def _openssl_key_iv(passphrase: str, salt: bytes) -> tuple[bytes, bytes]:
    kdf = PBKDF2HMAC(
        algorithm=hashes.SHA256(),
        length=48,
        salt=salt,
        iterations=OPENSSL_ITERATIONS,
    )
    material = kdf.derive(passphrase.encode("utf-8"))
    return material[:32], material[32:48]


def verify_checksums(root: Path, set_name: str, *, encrypted: bool) -> None:
    """Refuse damaged sets before anything is decrypted or restored."""
    sha_path = root / f"{set_name}.sha256"
    if not sha_path.is_file():
        raise NightlyError("damaged")
    expected: dict[str, str] = {}
    try:
        for raw in sha_path.read_text(encoding="ascii").splitlines():
            line = raw.strip()
            if not line:
                continue
            match = _SHA_LINE.fullmatch(line)
            if not match:
                raise NightlyError("damaged")
            expected[match.group(2)] = match.group(1)
    except OSError as exc:
        raise NightlyError("damaged") from exc
    dump_name = f"{set_name}.dump.enc" if encrypted else f"{set_name}.dump"
    media_name = f"{set_name}-media.tar.gz.enc" if encrypted else f"{set_name}-media.tar.gz"
    for name in (dump_name, media_name):
        path = root / name
        if name not in expected or not path.is_file():
            raise NightlyError("damaged")
        digest = hashlib.sha256()
        with path.open("rb") as fh:
            while True:
                block = fh.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
        if digest.hexdigest() != expected[name]:
            raise NightlyError("damaged")


def _pg_restore_list_ok(dump: Path, *, settings: Settings) -> bool:
    try:
        exe = pg_tool("pg_restore", settings=settings)
    except RuntimeError:
        raise NightlyError("restore_unavailable") from None
    try:
        proc = subprocess.run(  # noqa: S603
            [exe, "--list", str(dump)],
            check=False,
            capture_output=True,
            timeout=120,
        )
    except (OSError, subprocess.SubprocessError) as exc:
        raise NightlyError("damaged") from exc
    return proc.returncode == 0


def _media_archive_ok(media_gz: Path) -> bool:
    try:
        with tarfile.open(media_gz, mode="r:gz") as tar:
            for _ in tar:
                pass
        return True
    except (OSError, tarfile.TarError, EOFError, gzip.BadGzipFile):
        return False


def prepare_plain_files(
    settings: Settings,
    set_name: str,
    *,
    passphrase: str | None,
    work: Path,
) -> tuple[Path, Path, BackupManifest]:
    """Checksum + decrypt/verify into ``work``. Raises ``NightlyError``; never starts a restore."""
    paths = nightly_set_paths(settings, set_name)
    if paths is None:
        raise NightlyError("not_found")
    manifest_path, dump_src, media_src = paths
    read = read_manifest(str(manifest_path))
    assert read.manifest is not None
    m = read.manifest
    root = backup_root(settings)
    verify_checksums(root, set_name, encrypted=m.encrypted)

    work.mkdir(parents=True, exist_ok=True)
    dump_plain = work / "db.dump"
    media_plain = work / "media.tar.gz"

    if m.encrypted:
        if not passphrase:
            raise NightlyError("passphrase_required")
        try:
            openssl_decrypt_file(dump_src, dump_plain, passphrase)
            openssl_decrypt_file(media_src, media_plain, passphrase)
        except NightlyError:
            shutil.rmtree(work, ignore_errors=True)
            raise
        if not _pg_restore_list_ok(dump_plain, settings=settings):
            shutil.rmtree(work, ignore_errors=True)
            raise NightlyError("bad_passphrase")
        if not _media_archive_ok(media_plain):
            shutil.rmtree(work, ignore_errors=True)
            raise NightlyError("bad_passphrase")
    else:
        shutil.copyfile(dump_src, dump_plain)
        shutil.copyfile(media_src, media_plain)
        os.chmod(dump_plain, 0o600)
        os.chmod(media_plain, 0o600)
        if not _pg_restore_list_ok(dump_plain, settings=settings):
            shutil.rmtree(work, ignore_errors=True)
            raise NightlyError("damaged")
        if not _media_archive_ok(media_plain):
            shutil.rmtree(work, ignore_errors=True)
            raise NightlyError("damaged")
    return dump_plain, media_plain, m


def pack_nightly_bundle(
    *,
    settings: Settings,
    set_name: str,
    passphrase: str | None,
    dest: Path,
    bundle_password: str,
    token_key_b64: str,
    alembic_revision: str,
) -> dict[str, object]:
    """Verify the set, pack it as ``.hlbackup`` at ``dest``, return an inspect-style summary.

    Plain intermediates live only under a sibling work directory and are removed afterwards.
    Wrong passphrase / damaged set raises ``NightlyError`` before ``dest`` is written.
    """
    work = dest.with_name(dest.name + ".work")
    shutil.rmtree(work, ignore_errors=True)
    dest.unlink(missing_ok=True)
    partial = dest.with_suffix(dest.suffix + ".partial")
    partial.unlink(missing_ok=True)

    try:
        dump_plain, media_plain, nightly = prepare_plain_files(
            settings, set_name, passphrase=passphrase, work=work
        )
        db_bytes = dump_plain.stat().st_size
        digest = hashlib.sha256()
        with dump_plain.open("rb") as dump_fh:
            while True:
                block = dump_fh.read(1024 * 1024)
                if not block:
                    break
                digest.update(block)
        db_sha = digest.hexdigest()

        media_members: list[tuple[str, int, Path]] = []
        media_bytes = 0
        extract = work / "media"
        extract.mkdir()
        with tarfile.open(media_plain, mode="r:gz") as media_tar:
            for info in media_tar:
                if not info.isreg():
                    continue
                rel = info.name.lstrip("./")
                if not rel or ".." in rel.split("/"):
                    continue
                target = extract / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                src = media_tar.extractfile(info)
                if src is None:
                    continue
                with src, target.open("wb") as out:
                    shutil.copyfileobj(src, out)
                size = target.stat().st_size
                media_members.append((rel, size, target))
                media_bytes += size

        created = (
            nightly.finished_at.replace(tzinfo=UTC)
            if nightly.finished_at.tzinfo is None
            else nightly.finished_at.astimezone(UTC)
        )
        manifest = bb.build_manifest(
            app_version=app_version(),
            alembic_revision=alembic_revision,
            created_at=created,
            pg_dump_version=nightly.pg_dump_version or "17",
            counts={
                "workspaces": 0,
                "users": 0,
                "posts": 0,
                "media_files": len(media_members),
            },
            db_bytes=db_bytes,
            media_bytes=media_bytes,
            db_sha256=db_sha,
        )
        manifest_bytes = json.dumps(manifest, separators=(",", ":"), sort_keys=True).encode("utf-8")

        with partial.open("wb") as out:

            def add_members(tar: tarfile.TarFile) -> None:
                _add_bytes(tar, "manifest.json", manifest_bytes)
                with dump_plain.open("rb") as dump_fh:
                    _add_stream(tar, "db.dump", dump_fh, db_bytes)
                for rel, size, path in media_members:
                    with path.open("rb") as fh:
                        _add_stream(tar, f"media/{rel}", fh, size)
                _add_bytes(tar, "key/token_key", token_key_b64.encode("ascii"))

            bb.write_encrypted_tar_streaming(out, bundle_password, add_members)
        os.chmod(partial, 0o600)
        partial.replace(dest)
        os.chmod(dest, 0o600)
        return {
            "created_at": manifest["created_at"],
            "app_version": manifest["app_version"],
            "counts": manifest["counts"],
            "db_bytes": db_bytes,
            "media_bytes": media_bytes,
        }
    except NightlyError:
        dest.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
        raise
    except Exception:
        dest.unlink(missing_ok=True)
        partial.unlink(missing_ok=True)
        log.exception("Packing nightly set failed", extra={"set_name": set_name})
        raise NightlyError("damaged") from None
    finally:
        shutil.rmtree(work, ignore_errors=True)


def _add_bytes(tar: tarfile.TarFile, name: str, data: bytes) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = len(data)
    info.mtime = 0
    info.mode = 0o600
    tar.addfile(info, io.BytesIO(data))


def _add_stream(tar: tarfile.TarFile, name: str, fh: BinaryIO, size: int) -> None:
    info = tarfile.TarInfo(name=name)
    info.size = size
    info.mtime = 0
    info.mode = 0o600
    tar.addfile(info, fh)
