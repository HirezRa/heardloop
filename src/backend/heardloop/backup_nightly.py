"""List nightly backup sets on disk (Prompt 50 / #147).

Manifests are world-readable (0644). Data files stay group-readable for the shared ``hlbackup``
group so the API can restore without world-readable dumps.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from heardloop.backup import BackupManifest, MAX_MANIFEST_BYTES, read_manifest
from heardloop.config import Settings

_SET_NAME = re.compile(r"^heardloop-\d{8}T\d{6}Z$")
MAX_LIST = 100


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
