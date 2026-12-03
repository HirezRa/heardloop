#!/usr/bin/env python3
"""Fail when VERSION has a dated CHANGELOG section but tag vVERSION is missing.

The commit that bumps VERSION may land on main without the tag yet; later pushes fail
until the annotated tag exists. Exit 0 when there is no dated section for VERSION, when
the tag exists, or when this commit changed VERSION (the bump merge).
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_VERSION_RE = re.compile(r"^\d+\.\d+\.\d+$")
_SECTION_RE = re.compile(r"(?m)^## \[(\d+\.\d+\.\d+)\] - \d{4}-\d{2}-\d{2}\s*$")


def _run(args: list[str]) -> str:
    return subprocess.check_output(args, cwd=ROOT, text=True, stderr=subprocess.DEVNULL).strip()


def _version_changed_here() -> bool:
    """True when VERSION differs from the first parent (bump merge / direct bump)."""
    try:
        parents = _run(["git", "rev-list", "--parents", "-n", "1", "HEAD"]).split()
    except subprocess.CalledProcessError:
        return False
    if len(parents) < 2:
        return False
    parent = parents[1]
    try:
        diff = _run(["git", "diff", "--name-only", parent, "HEAD", "--", "VERSION"])
    except subprocess.CalledProcessError:
        return False
    return "VERSION" in diff.splitlines()


def _tag_exists(tag: str) -> bool:
    try:
        _run(["git", "rev-parse", "-q", "--verify", f"refs/tags/{tag}"])
        return True
    except subprocess.CalledProcessError:
        return False


def main() -> int:
    version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
    if not _VERSION_RE.fullmatch(version):
        print(f"VERSION is not semver: {version!r}", file=sys.stderr)
        return 1
    changelog = (ROOT / "CHANGELOG.md").read_text(encoding="utf-8")
    dated = {m.group(1) for m in _SECTION_RE.finditer(changelog)}
    if version not in dated:
        print(f"ok: VERSION {version} has no dated CHANGELOG section yet")
        return 0
    tag = f"v{version}"
    if _tag_exists(tag):
        print(f"ok: tag {tag} exists")
        return 0
    if _version_changed_here():
        print(f"ok: VERSION bumped to {version} in this commit; tag {tag} may be pushed next")
        return 0
    print(f"tag {tag} is missing", file=sys.stderr)
    print(
        f"VERSION {version} is in CHANGELOG with a date, but no git tag {tag}. "
        "Push the annotated release tag before the next merge to main.",
        file=sys.stderr,
    )
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
