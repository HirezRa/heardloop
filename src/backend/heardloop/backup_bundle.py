"""Encrypted full-backup file format (`.hlbackup`).

Outer stream (always encrypted):
  magic ``HLBK\\x01``, length-prefixed JSON header, then chunks
  ``[u32 length][AES-256-GCM ciphertext+tag]``.

Key = scrypt(password, salt). Nonce = nonce_prefix (7) + u32 counter + 1-byte last flag.
AAD = the raw header JSON bytes. The reader rejects a wrong password, a changed header, a
changed / reordered / missing chunk, truncation (no final chunk), and trailing data.

Inner plaintext is an uncompressed tar stream: ``manifest.json``, ``db.dump``, ``media/...``,
``key/token_key``. This module only handles the outer crypto and tar helpers; callers supply
member bytes (and must not write unencrypted backup data to durable disk).
"""

from __future__ import annotations

import base64
import hashlib
import io
import json
import os
import struct
import tarfile
from collections.abc import Callable, Iterable, Iterator, Mapping
from dataclasses import dataclass
from datetime import datetime
from typing import BinaryIO

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt

MAGIC = b"HLBK\x01"
FORMAT = 1
SCRYPT_N = 2**17
SCRYPT_R = 8
SCRYPT_P = 1
SALT_SIZE = 16
NONCE_PREFIX_SIZE = 7
CHUNK_SIZE = 1_048_576
KEY_SIZE = 32
_LEN = struct.Struct(">I")
_COUNTER = struct.Struct(">I")


class BundleError(Exception):
    """Raised for any malformed, truncated, reordered or wrongly decrypted bundle."""


class WrongPasswordError(BundleError):
    """The very first chunk failed to authenticate: wrong password (or a tampered header)."""


@dataclass(frozen=True, slots=True)
class BundleHeader:
    format: int
    kdf: str
    n: int
    r: int
    p: int
    salt: bytes
    nonce_prefix: bytes
    chunk: int
    raw: bytes  # exact JSON bytes used as AAD


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def _b64d(text: str, *, expect: int) -> bytes:
    try:
        raw = base64.b64decode(text, validate=True)
    except (ValueError, TypeError) as exc:
        raise BundleError("invalid header field") from exc
    if len(raw) != expect:
        raise BundleError("invalid header field length")
    return raw


def _derive_key(password: str, salt: bytes, *, n: int, r: int, p: int) -> bytes:
    if not password:
        raise BundleError("password required")
    kdf = Scrypt(salt=salt, length=KEY_SIZE, n=n, r=r, p=p)
    return kdf.derive(password.encode("utf-8"))


def _nonce(prefix: bytes, counter: int, *, last: bool) -> bytes:
    if len(prefix) != NONCE_PREFIX_SIZE:
        raise BundleError("bad nonce prefix")
    if counter < 0 or counter > 0xFFFFFFFF:
        raise BundleError("chunk counter out of range")
    return prefix + _COUNTER.pack(counter) + bytes([1 if last else 0])


def build_header_bytes(
    *,
    salt: bytes,
    nonce_prefix: bytes,
    chunk: int = CHUNK_SIZE,
    n: int = SCRYPT_N,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> bytes:
    if len(salt) != SALT_SIZE or len(nonce_prefix) != NONCE_PREFIX_SIZE:
        raise BundleError("bad header material")
    if chunk < 1:
        raise BundleError("bad chunk size")
    payload = {
        "format": FORMAT,
        "kdf": "scrypt",
        "n": n,
        "r": r,
        "p": p,
        "salt": _b64(salt),
        "nonce_prefix": _b64(nonce_prefix),
        "chunk": chunk,
    }
    return json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")


def parse_header(raw: bytes) -> BundleHeader:
    try:
        data = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BundleError("invalid header") from exc
    if not isinstance(data, dict):
        raise BundleError("invalid header")
    try:
        fmt = int(data["format"])
        kdf = str(data["kdf"])
        n = int(data["n"])
        r = int(data["r"])
        p = int(data["p"])
        chunk = int(data["chunk"])
        salt = _b64d(str(data["salt"]), expect=SALT_SIZE)
        nonce_prefix = _b64d(str(data["nonce_prefix"]), expect=NONCE_PREFIX_SIZE)
    except (KeyError, TypeError, ValueError, BundleError) as exc:
        raise BundleError("invalid header") from exc
    if fmt != FORMAT or kdf != "scrypt" or chunk < 1 or n < 2 or r < 1 or p < 1:
        raise BundleError("unsupported header")
    return BundleHeader(
        format=fmt, kdf=kdf, n=n, r=r, p=p, salt=salt, nonce_prefix=nonce_prefix, chunk=chunk, raw=raw
    )


class EncryptingWriter:
    """Write-only file object: plaintext in, length-prefixed AES-GCM chunks out."""

    def __init__(
        self,
        out: BinaryIO,
        password: str,
        *,
        chunk_size: int = CHUNK_SIZE,
        n: int = SCRYPT_N,
        r: int = SCRYPT_R,
        p: int = SCRYPT_P,
        salt: bytes | None = None,
        nonce_prefix: bytes | None = None,
    ) -> None:
        self._out = out
        self._chunk_size = chunk_size
        self._buf = bytearray()
        self._counter = 0
        self._closed = False
        salt = salt or os.urandom(SALT_SIZE)
        nonce_prefix = nonce_prefix or os.urandom(NONCE_PREFIX_SIZE)
        header = build_header_bytes(salt=salt, nonce_prefix=nonce_prefix, chunk=chunk_size, n=n, r=r, p=p)
        key = _derive_key(password, salt, n=n, r=r, p=p)
        self._aad = header
        self._nonce_prefix = nonce_prefix
        self._aead = AESGCM(key)
        out.write(MAGIC)
        out.write(_LEN.pack(len(header)))
        out.write(header)

    def writable(self) -> bool:
        return not self._closed

    def write(self, data: bytes | bytearray | memoryview) -> int:
        if self._closed:
            raise BundleError("writer is closed")
        view = memoryview(data).tobytes()
        if not view:
            return 0
        self._buf.extend(view)
        while len(self._buf) >= self._chunk_size:
            block = bytes(self._buf[: self._chunk_size])
            del self._buf[: self._chunk_size]
            self._emit(block, last=False)
        return len(view)

    def flush(self) -> None:
        return

    def close(self) -> None:
        if self._closed:
            return
        self._emit(bytes(self._buf), last=True)
        self._buf.clear()
        self._closed = True

    def _emit(self, plaintext: bytes, *, last: bool) -> None:
        # Empty non-final chunks are skipped; the final chunk may be empty (empty plaintext archive).
        if not plaintext and not last:
            return
        nonce = _nonce(self._nonce_prefix, self._counter, last=last)
        sealed = self._aead.encrypt(nonce, plaintext, self._aad)
        self._out.write(_LEN.pack(len(sealed)))
        self._out.write(sealed)
        self._counter += 1
        if last:
            self._closed = True


def _read_exact(inp: BinaryIO, n: int) -> bytes:
    buf = bytearray()
    while len(buf) < n:
        chunk = inp.read(n - len(buf))
        if not chunk:
            raise BundleError("truncated bundle")
        buf.extend(chunk)
    return bytes(buf)


class DecryptingReader:
    """Read-only file object over an encrypted bundle (plaintext view of the inner stream)."""

    def __init__(self, inp: BinaryIO, password: str) -> None:
        magic = _read_exact(inp, len(MAGIC))
        if magic != MAGIC:
            raise BundleError("bad magic")
        header_len = _LEN.unpack(_read_exact(inp, 4))[0]
        if header_len < 2 or header_len > 64 * 1024:
            raise BundleError("bad header length")
        header_raw = _read_exact(inp, header_len)
        header = parse_header(header_raw)
        # AAD is the exact header bytes as stored (re-serializing would break authentication).
        if header.raw != header_raw:
            raise BundleError("header mismatch")
        key = _derive_key(password, header.salt, n=header.n, r=header.r, p=header.p)
        self._inp = inp
        self._aead = AESGCM(key)
        self._aad = header_raw
        self._nonce_prefix = header.nonce_prefix
        self._chunk = header.chunk
        self._counter = 0
        self._buf = bytearray()
        self._done = False
        self._saw_last = False

    def readable(self) -> bool:
        return True

    def read(self, size: int = -1) -> bytes:
        if size == 0:
            return b""
        while (size < 0 or len(self._buf) < size) and not self._done:
            if not self._pull_chunk():
                break
        if size < 0 or size >= len(self._buf):
            out = bytes(self._buf)
            self._buf.clear()
            return out
        out = bytes(self._buf[:size])
        del self._buf[:size]
        return out

    def close(self) -> None:
        return

    def _pull_chunk(self) -> bool:
        if self._saw_last:
            # Anything after the final chunk is an error once the caller asks for more data,
            # or when the reader is closed via ensure_consumed().
            rest = self._inp.read(1)
            if rest:
                raise BundleError("trailing data after final chunk")
            self._done = True
            return False
        length_bytes = self._inp.read(4)
        if not length_bytes:
            raise BundleError("truncated bundle")
        if len(length_bytes) < 4:
            raise BundleError("truncated bundle")
        length = _LEN.unpack(length_bytes)[0]
        # ciphertext + 16-byte tag; reject absurd sizes
        if length < 16 or length > self._chunk + 64:
            raise BundleError("bad chunk length")
        sealed = _read_exact(self._inp, length)
        # Try both last=False and detect via successful decrypt with last flag from attempting
        # counter with last=0 first; if InvalidTag, try last=1 only when buffer expectations fit.
        # Spec: nonce includes the last-chunk flag, so we must know it. Protocol: only the final
        # chunk has last=1; try last=0 first, on failure try last=1 (wrong password fails both).
        plain = self._try_decrypt(sealed, last=False)
        last = False
        if plain is None:
            plain = self._try_decrypt(sealed, last=True)
            last = True
            if plain is None:
                if self._counter == 0:
                    raise WrongPasswordError("decryption failed")
                raise BundleError("decryption failed")
        if len(plain) > self._chunk:
            raise BundleError("chunk too large")
        if not last and len(plain) != self._chunk:
            # Non-final chunks must be full size (writer only emits full blocks until the end).
            raise BundleError("short non-final chunk")
        self._buf.extend(plain)
        self._counter += 1
        if last:
            self._saw_last = True
            rest = self._inp.read(1)
            if rest:
                raise BundleError("trailing data after final chunk")
            self._done = True
        return True

    def _try_decrypt(self, sealed: bytes, *, last: bool) -> bytes | None:
        nonce = _nonce(self._nonce_prefix, self._counter, last=last)
        try:
            return self._aead.decrypt(nonce, sealed, self._aad)
        except InvalidTag:
            return None

    def ensure_consumed(self) -> None:
        """Reject truncation (no final chunk yet) and any unread trailing ciphertext."""
        while not self._saw_last:
            if not self._pull_chunk():
                break
        if not self._saw_last:
            raise BundleError("truncated bundle")
        if self._buf:
            # Unread plaintext is fine for callers that stop early; only trailing *ciphertext* matters.
            self._buf.clear()
        rest = self._inp.read(1)
        if rest:
            raise BundleError("trailing data after final chunk")


def encrypt_bytes(
    password: str,
    plaintext: bytes,
    *,
    chunk_size: int = CHUNK_SIZE,
    n: int = SCRYPT_N,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> bytes:
    """Encrypt a single plaintext blob (tests and small helpers)."""
    out = io.BytesIO()
    writer = EncryptingWriter(out, password, chunk_size=chunk_size, n=n, r=r, p=p)
    if plaintext:
        writer.write(plaintext)
    writer.close()
    return out.getvalue()


def decrypt_bytes(password: str, blob: bytes) -> bytes:
    reader = DecryptingReader(io.BytesIO(blob), password)
    data = reader.read()
    reader.ensure_consumed()
    return data


def write_tar_members(out: BinaryIO, members: Iterable[tuple[str, bytes]]) -> None:
    """Write an uncompressed tar stream of named byte members to ``out`` (stream mode)."""
    with tarfile.open(fileobj=out, mode="w|") as tar:
        for name, data in members:
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            info.mtime = 0
            info.mode = 0o600
            tar.addfile(info, io.BytesIO(data))


def write_encrypted_tar(
    out: BinaryIO,
    password: str,
    members: Iterable[tuple[str, bytes]],
    *,
    chunk_size: int = CHUNK_SIZE,
    n: int = SCRYPT_N,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> None:
    writer = EncryptingWriter(out, password, chunk_size=chunk_size, n=n, r=r, p=p)
    try:
        write_tar_members(writer, members)
    finally:
        writer.close()


def read_encrypted_tar(password: str, blob: bytes) -> dict[str, bytes]:
    """Decrypt a bundle and return ``{member_name: data}`` (regular files only)."""
    reader = DecryptingReader(io.BytesIO(blob), password)
    files: dict[str, bytes] = {}
    with tarfile.open(fileobj=reader, mode="r|") as tar:
        while True:
            info = tar.next()
            if info is None:
                break
            if not info.isreg():
                continue
            extracted = tar.extractfile(info)
            if extracted is None:
                raise BundleError("missing tar member")
            files[info.name] = extracted.read()
    reader.ensure_consumed()
    return files


def iter_media_files(media_root: os.PathLike[str] | str) -> Iterator[tuple[str, int]]:
    """Yield ``(tar_name, size)`` for every regular file under the media root."""
    root = os.fspath(media_root)
    if not os.path.isdir(root):
        return
    for dirpath, _dirnames, filenames in os.walk(root):
        for name in sorted(filenames):
            full = os.path.join(dirpath, name)
            if not os.path.isfile(full):
                continue
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            yield f"media/{rel}", os.path.getsize(full)


def media_total_bytes(media_root: os.PathLike[str] | str) -> int:
    return sum(size for _name, size in iter_media_files(media_root))


def sha256_fileobj(fh: BinaryIO, *, chunk: int = 1024 * 1024) -> tuple[str, int]:
    digest = hashlib.sha256()
    total = 0
    while True:
        block = fh.read(chunk)
        if not block:
            break
        digest.update(block)
        total += len(block)
    return digest.hexdigest(), total


def build_manifest(
    *,
    app_version: str,
    alembic_revision: str,
    created_at: datetime,
    pg_dump_version: str,
    counts: Mapping[str, int],
    db_bytes: int,
    media_bytes: int,
    db_sha256: str,
) -> dict[str, object]:
    return {
        "format": FORMAT,
        "app_version": app_version,
        "alembic_revision": alembic_revision,
        "created_at": created_at.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pg_dump_version": pg_dump_version,
        "counts": {
            "workspaces": int(counts.get("workspaces", 0)),
            "users": int(counts.get("users", 0)),
            "posts": int(counts.get("posts", 0)),
            "media_files": int(counts.get("media_files", 0)),
        },
        "db_bytes": db_bytes,
        "media_bytes": media_bytes,
        "sha256": db_sha256,
    }


# Streaming tar writer that accepts an open file object for large members (db.dump / media).
AddFile = Callable[[tarfile.TarFile], None]


def write_encrypted_tar_streaming(
    out: BinaryIO,
    password: str,
    add_members: AddFile,
    *,
    chunk_size: int = CHUNK_SIZE,
    n: int = SCRYPT_N,
    r: int = SCRYPT_R,
    p: int = SCRYPT_P,
) -> None:
    writer = EncryptingWriter(out, password, chunk_size=chunk_size, n=n, r=r, p=p)
    try:
        with tarfile.open(fileobj=writer, mode="w|") as tar:
            add_members(tar)
    finally:
        writer.close()
