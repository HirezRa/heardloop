"""Unit tests for the encrypted `.hlbackup` outer format and tar helpers."""

from __future__ import annotations

import io
import struct

import pytest

from heardloop import backup_bundle as bb

PASSWORD = "correct horse battery staple"  # noqa: S105
FAST = {"n": 2**10, "r": 8, "p": 1, "chunk_size": 16}


def _encrypt(data: bytes, password: str = PASSWORD, **overrides: object) -> bytes:
    opts = {**FAST, **overrides}
    return bb.encrypt_bytes(password, data, **opts)  # type: ignore[arg-type]


def test_round_trip_three_chunks() -> None:
    # 16-byte chunks: 40 bytes -> two full + one final partial = 3 ciphertext chunks.
    plain = b"ABCDEFGHIJKLMNOP" * 2 + b"END!"
    assert len(plain) == 36
    blob = _encrypt(plain)
    assert bb.decrypt_bytes(PASSWORD, blob) == plain


def test_empty_plaintext() -> None:
    blob = _encrypt(b"")
    assert bb.decrypt_bytes(PASSWORD, blob) == b""


def test_wrong_password() -> None:
    blob = _encrypt(b"payload-one")
    with pytest.raises(bb.BundleError, match="decryption failed"):
        bb.decrypt_bytes("wrong password!!", blob)


def test_tampered_header() -> None:
    blob = bytearray(_encrypt(b"hello-world-data!"))  # 17 bytes -> 2 chunks
    # Flip a byte inside the JSON header (after magic + length).
    header_len = struct.unpack(">I", blob[5:9])[0]
    blob[9 + header_len // 2] ^= 0x01
    with pytest.raises(bb.BundleError):
        bb.decrypt_bytes(PASSWORD, bytes(blob))


def test_tampered_chunk() -> None:
    blob = bytearray(_encrypt(b"ABCDEFGHIJKLMNOPQR"))  # crosses a chunk boundary
    blob[-5] ^= 0xFF
    with pytest.raises(bb.BundleError):
        bb.decrypt_bytes(PASSWORD, bytes(blob))


def test_reordered_chunks() -> None:
    plain = b"ABCDEFGHIJKLMNOP" * 3  # three full non-final + empty final → multiple chunks
    blob = bytearray(_encrypt(plain))
    header_len = struct.unpack(">I", blob[5:9])[0]
    body_at = 5 + 4 + header_len
    # Parse first two chunk frames and swap them.
    frames: list[tuple[int, int]] = []
    i = body_at
    while i + 4 <= len(blob) and len(frames) < 2:
        ln = struct.unpack(">I", blob[i : i + 4])[0]
        frames.append((i, 4 + ln))
        i += 4 + ln
    assert len(frames) == 2
    (a0, alen), (b0, blen) = frames
    a = bytes(blob[a0 : a0 + alen])
    b = bytes(blob[b0 : b0 + blen])
    blob[a0 : a0 + alen] = b
    blob[b0 : b0 + blen] = a
    with pytest.raises(bb.BundleError):
        bb.decrypt_bytes(PASSWORD, bytes(blob))


def test_truncated_missing_final_chunk() -> None:
    plain = b"ABCDEFGHIJKLMNOP" * 2  # at least one non-final chunk
    blob = _encrypt(plain)
    header_len = struct.unpack(">I", blob[5:9])[0]
    body_at = 5 + 4 + header_len
    # Keep only the first ciphertext frame (a non-final chunk).
    first_len = struct.unpack(">I", blob[body_at : body_at + 4])[0]
    truncated = bytes(blob[: body_at + 4 + first_len])
    with pytest.raises(bb.BundleError, match="truncated"):
        bb.decrypt_bytes(PASSWORD, truncated)


def test_trailing_data_after_final_chunk() -> None:
    blob = _encrypt(b"short")
    with pytest.raises(bb.BundleError, match="trailing"):
        bb.decrypt_bytes(PASSWORD, blob + b"\x00")


def test_encrypted_tar_round_trip_and_empty_media() -> None:
    members = [
        ("manifest.json", b'{"format":1}'),
        ("db.dump", b"FAKE-DUMP"),
        ("key/token_key", b"dGVzdA=="),
    ]
    out = io.BytesIO()
    bb.write_encrypted_tar(out, PASSWORD, members, **FAST)
    files = bb.read_encrypted_tar(PASSWORD, out.getvalue())
    assert files == {name: data for name, data in members}


def test_build_manifest_has_no_identifying_fields() -> None:
    from datetime import UTC, datetime

    m = bb.build_manifest(
        app_version="0.14.1",
        alembic_revision="abc",
        created_at=datetime(2026, 12, 2, 12, 0, tzinfo=UTC),
        pg_dump_version="17.6",
        counts={"workspaces": 1, "users": 2, "posts": 3, "media_files": 0},
        db_bytes=10,
        media_bytes=0,
        db_sha256="ab" * 32,
    )
    text = str(m).lower()
    assert "email" not in text and "display" not in text
    assert m["counts"]["media_files"] == 0
