"""Unit tests for nightly set listing (#147)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path

from heardloop.backup_nightly import list_nightly_sets, nightly_set_paths
from heardloop.config import Settings


def _settings(root: Path) -> Settings:
    return Settings(
        _env_file=None,
        HEARDLOOP_TOKEN_KEY="AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=",
        BACKUP_MANIFEST_PATH=str(root / "latest.json"),
    )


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


def test_list_nightly_sets_newest_first(tmp_path: Path) -> None:
    root = tmp_path / "backups"
    root.mkdir()
    _write_manifest(root, "heardloop-20261201T010000Z")
    _write_manifest(root, "heardloop-20261203T050000Z")
    _write_manifest(root, "heardloop-20261202T020000Z")
    rows = list_nightly_sets(_settings(root))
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
    assert nightly_set_paths(_settings(root), name) is None
    (root / f"{name}.dump").write_bytes(b"d")
    (root / f"{name}-media.tar.gz").write_bytes(b"m")
    paths = nightly_set_paths(_settings(root), name)
    assert paths is not None
    assert paths[1].name == f"{name}.dump"
