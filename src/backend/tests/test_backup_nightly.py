"""Unit tests for nightly set listing and pack (#147)."""

from __future__ import annotations

import hashlib
import json
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest

from heardloop import backup_nightly as bn
from heardloop.config import Settings


def _settings(root: Path, staging: Path | None = None) -> Settings:
    kwargs: dict[str, Any] = {
        "_env_file": None,
        "HEARDLOOP_TOKEN_KEY": "AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        "BACKUP_MANIFEST_PATH": str(root / "latest.json"),
    }
    if staging is not None:
        kwargs["BACKUP_STAGING_DIR"] = str(staging)
        kwargs["MEDIA_ROOT"] = str(staging / "media")
    return Settings(**kwargs)


def _write_manifest(root: Path, set_name: str, *, encrypted: bool = False, status: str = "ok") -> None:
    finished = datetime(2026, 12, 3, 5, 0, 0, tzinfo=UTC).isoformat().replace("+00:00", "Z")
    payload = {
        "set": set_name,
        "started_at": finished,
        "finished_at": finished,
        "status": status,
        "error": None,
        "files": [],
        "db_bytes": 10,
        "media_bytes": 20,
        "encrypted": encrypted,
        "pg_dump_version": "17.0",
    }
    (root / f"{set_name}.json").write_text(json.dumps(payload), encoding="ascii")


def _write_sha(root: Path, set_name: str, *files: Path) -> None:
    lines = []
    for path in files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest}  {path.name}")
    (root / f"{set_name}.sha256").write_text("\n".join(lines) + "\n", encoding="ascii")


def _make_media_tar(path: Path, files: dict[str, bytes]) -> None:
    with tarfile.open(path, "w:gz") as tar:
        for name, data in files.items():
            info = tarfile.TarInfo(name=name)
            info.size = len(data)
            import io

            tar.addfile(info, io.BytesIO(data))


def test_list_nightly_sets_newest_first(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    root.mkdir()
    _write_manifest(root, "heardloop-20261201T010000Z")
    _write_manifest(root, "heardloop-20261203T050000Z")
    _write_manifest(root, "heardloop-20261202T020000Z")
    rows = bn.list_nightly_sets(_settings(root))
    assert [r.set_name for r in rows] == [
        "heardloop-20261203T050000Z",
        "heardloop-20261202T020000Z",
        "heardloop-20261201T010000Z",
    ]


def test_nightly_set_paths_requires_data_files(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    root.mkdir()
    name = "heardloop-20261203T050000Z"
    _write_manifest(root, name)
    assert bn.nightly_set_paths(_settings(root), name) is None
    (root / f"{name}.dump").write_bytes(b"d")
    (root / f"{name}-media.tar.gz").write_bytes(b"m")
    paths = bn.nightly_set_paths(_settings(root), name)
    assert paths is not None
    assert paths[1].name == f"{name}.dump"


def test_openssl_roundtrip(tmp_path: Path) -> None:
    plain = tmp_path / "plain.bin"
    enc = tmp_path / "plain.bin.enc"
    out = tmp_path / "out.bin"
    plain.write_bytes(b"heardloop-nightly-payload" * 200)
    bn.openssl_encrypt_file(plain, enc, "correct-passphrase")
    bn.openssl_decrypt_file(enc, out, "correct-passphrase")
    assert out.read_bytes() == plain.read_bytes()
    with pytest.raises(bn.NightlyError) as exc:
        bn.openssl_decrypt_file(enc, tmp_path / "bad.bin", "wrong-passphrase")
    assert exc.value.code == "bad_passphrase"


def test_verify_checksums_detects_tamper(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    root.mkdir()
    name = "heardloop-20261203T050000Z"
    dump = root / f"{name}.dump"
    media = root / f"{name}-media.tar.gz"
    dump.write_bytes(b"dump-bytes")
    media.write_bytes(b"media-bytes")
    _write_sha(root, name, dump, media)
    bn.verify_checksums(root, name, encrypted=False)
    dump.write_bytes(b"changed")
    with pytest.raises(bn.NightlyError) as exc:
        bn.verify_checksums(root, name, encrypted=False)
    assert exc.value.code == "damaged"


def test_pack_plain_and_encrypted_wrong_passphrase(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    root = tmp_path / "backups"
    staging = tmp_path / "staging"
    root.mkdir()
    staging.mkdir()
    name = "heardloop-20261203T050000Z"
    settings = _settings(root, staging)

    dump = root / f"{name}.dump"
    media = root / f"{name}-media.tar.gz"
    # Fake custom-format-ish bytes; pg_restore is stubbed below.
    dump.write_bytes(b"PGDMP-fake-dump" * 50)
    _make_media_tar(media, {"ws1/a.png": b"PNG"})
    _write_manifest(root, name, encrypted=False)
    _write_sha(root, name, dump, media)

    monkeypatch.setattr(bn, "_pg_restore_list_ok", lambda *_a, **_k: True)

    dest = staging / "out.hlbackup"
    summary = bn.pack_nightly_bundle(
        settings=settings,
        set_name=name,
        passphrase=None,
        dest=dest,
        bundle_password="pack-pass-12chars",  # noqa: S106
        token_key_b64=settings.token_key.get_secret_value(),
        alembic_revision="0022",
    )
    assert dest.is_file() and dest.stat().st_size > 64
    assert summary["db_bytes"] == dump.stat().st_size
    assert summary["media_bytes"] == 3

    # Encrypted set: wrong passphrase must fail before dest exists.
    enc_name = "heardloop-20261204T060000Z"
    dump2 = root / f"{enc_name}.dump"
    media2 = root / f"{enc_name}-media.tar.gz"
    dump2.write_bytes(b"PGDMP-fake-dump" * 40)
    _make_media_tar(media2, {"ws1/b.png": b"XX"})
    dump_enc = root / f"{enc_name}.dump.enc"
    media_enc = root / f"{enc_name}-media.tar.gz.enc"
    bn.openssl_encrypt_file(dump2, dump_enc, "right-pass")
    bn.openssl_encrypt_file(media2, media_enc, "right-pass")
    dump2.unlink()
    media2.unlink()
    _write_manifest(root, enc_name, encrypted=True)
    _write_sha(root, enc_name, dump_enc, media_enc)

    bad_dest = staging / "bad.hlbackup"
    with pytest.raises(bn.NightlyError) as exc:
        bn.pack_nightly_bundle(
            settings=settings,
            set_name=enc_name,
            passphrase="wrong-pass",  # noqa: S106
            dest=bad_dest,
            bundle_password="pack-pass-12chars",  # noqa: S106
            token_key_b64=settings.token_key.get_secret_value(),
            alembic_revision="0022",
        )
    assert exc.value.code == "bad_passphrase"
    assert not bad_dest.exists()

    good_dest = staging / "good.hlbackup"
    bn.pack_nightly_bundle(
        settings=settings,
        set_name=enc_name,
        passphrase="right-pass",  # noqa: S106
        dest=good_dest,
        bundle_password="pack-pass-12chars",  # noqa: S106
        token_key_b64=settings.token_key.get_secret_value(),
        alembic_revision="0022",
    )
    assert good_dest.is_file()
