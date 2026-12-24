"""Voice profile endpoints (#81) and zip export/import (#82) against PostgreSQL. Needs TEST_DATABASE_URL."""

import asyncio
import io
import os
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from tests.test_auth_integration import World, client, login, world  # noqa: F401
from tests.test_posts_integration import _h

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")

PROFILE = {
    "voice": "Short sentences.\nNo jargon.",
    "audience": "Founders of small teams.",
    "story_bank": ["We cut churn by 12% in 2025."],
    "topics": ["pricing"],
    "never_say": ["synergy"],
    "private_notes": "secret plan",
    "share_what_worked": True,
}


def _url(world: World, tail: str = "") -> str:  # noqa: F811
    return f"/api/v1/workspaces/{world.workspace_id}/voice-profile{tail}"


def _audit_diffs(action: str) -> list[object]:
    async def run() -> list[object]:
        assert URL
        engine = create_async_engine(URL)
        async with engine.begin() as conn:
            rows = (
                await conn.execute(text("SELECT diff_json FROM audit_log WHERE action = :a"), {"a": action})
            ).all()
        await engine.dispose()
        return [r[0] for r in rows]

    return asyncio.run(run())


def _zip_bytes(h: TestClient, world: World) -> bytes:  # noqa: F811
    res = h.get(_url(world, "/export"))
    assert res.status_code == 200 and res.headers["content-type"] == "application/zip"
    return res.content


def _upload(c: TestClient, url: str, raw: bytes) -> httpx.Response:
    return c.post(url, content=raw, headers={**_h(c), "Content-Type": "application/zip"})


def test_profile_roles_and_private_notes_stay_out_of_audit(client: TestClient, world: World) -> None:  # noqa: F811
    login(client, "viewer@example.com")
    got = client.get(_url(world)).json()
    assert got["is_empty"] is True and got["can_edit"] is False
    assert client.put(_url(world), json=PROFILE, headers=_h(client)).status_code == 403
    client.cookies.clear()

    login(client, "editor@example.com")
    saved = client.put(_url(world), json=PROFILE, headers=_h(client))
    assert saved.status_code == 200 and saved.json()["is_empty"] is False
    diffs = _audit_diffs("voice_profile.updated")
    assert diffs and "secret plan" not in str(diffs) and "synergy" not in str(diffs)
    client.cookies.clear()

    login(client, "stranger@example.com")
    assert client.get(_url(world)).status_code == 404


def test_export_change_preview_import_keeps_private_notes(client: TestClient, world: World) -> None:  # noqa: F811
    login(client, "editor@example.com")
    client.put(_url(world), json=PROFILE, headers=_h(client))
    raw = _zip_bytes(client, world)
    with zipfile.ZipFile(io.BytesIO(raw)) as zf:
        files = {n: zf.read(n) for n in zf.namelist()}
    assert b"secret plan" not in b"".join(files.values())
    files["voice.md"] = files["voice.md"].replace(b"No jargon.", b"Plain words.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    changed = buf.getvalue()

    preview = _upload(client, _url(world, "/import/preview"), changed)
    assert preview.status_code == 200
    rows = {r["key"]: r for r in preview.json()["files"]}
    assert rows["voice"]["changed"] is True and rows["audience"]["changed"] is False
    assert {"op": "add", "text": "Plain words."} in rows["voice"]["diff"]
    # Preview writes nothing.
    assert client.get(_url(world)).json()["voice"] == PROFILE["voice"]

    applied = _upload(client, _url(world, "/import?voice=replace&rules=merge"), changed)
    assert applied.status_code == 200
    body = applied.json()
    assert body["voice"] == "Short sentences.\nPlain words."
    assert body["private_notes"] == "secret plan"
    diffs = _audit_diffs("voice_profile.imported")
    assert diffs and "Plain words" not in str(diffs) and "secret plan" not in str(diffs)


def test_import_rejects_bad_zips_and_viewers(client: TestClient, world: World) -> None:  # noqa: F811
    login(client, "viewer@example.com")
    ok_zip = _zip_bytes(client, world)  # viewers may export (no private notes in it)
    assert _upload(client, _url(world, "/import/preview"), ok_zip).status_code == 403
    client.cookies.clear()

    login(client, "editor@example.com")
    bad = _upload(client, _url(world, "/import/preview"), b"not a zip")
    assert bad.status_code == 422 and bad.json()["detail"] == "profile_zip_invalid"
    big = _upload(client, _url(world, "/import/preview"), b"x" * (1024 * 1024 + 1))
    assert big.status_code == 413
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("voice.md", b"# Voice\n")
        zf.writestr("evil.sh", b"rm -rf /")
    named = _upload(client, _url(world, "/import"), buf.getvalue())
    assert named.json()["detail"] == "profile_zip_bad_name"
