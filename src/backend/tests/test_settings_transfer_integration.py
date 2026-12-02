"""Workspace settings export / import. Needs TEST_DATABASE_URL."""

from __future__ import annotations

import json
import os

import pytest
from fastapi.testclient import TestClient

from tests.test_auth_integration import (  # noqa: F401
    HDR,
    PASSWORD,
    World,
    client,
    login,
    next_totp,
    world,
)

pytestmark = pytest.mark.skipif(not os.environ.get("TEST_DATABASE_URL"), reason="TEST_DATABASE_URL not set")


def _owner_headers(http: TestClient) -> dict[str, str]:
    csrf = login(http, "owner@example.com")
    return {**HDR, "X-CSRF-Token": csrf}


def _stranger_owner_headers(http: TestClient) -> dict[str, str]:
    """Other-workspace owner needs MFA for SETTINGS_MANAGE (not seeded with TOTP)."""
    csrf = login(http, "stranger@example.com")
    h = {**HDR, "X-CSRF-Token": csrf}
    setup = http.post("/api/v1/auth/mfa/setup", json={"password": PASSWORD}, headers=h)
    assert setup.status_code == 200, setup.text
    secret = setup.json()["secret"]
    enable = http.post(
        "/api/v1/auth/mfa/enable", json={"code": next_totp("stranger@example.com", secret)}, headers=h
    )
    assert enable.status_code == 200, enable.text
    # Fresh login with the new TOTP (login() defaults to the main owner's secret).
    http.cookies.clear()
    res = http.post(
        "/api/v1/auth/login",
        json={"email": "stranger@example.com", "password": PASSWORD},
        headers=HDR,
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body.get("mfa_required") is True
    h = {**HDR, "X-CSRF-Token": body["csrf_token"]}
    res = http.post(
        "/api/v1/auth/mfa/verify",
        json={"code": next_totp("stranger@example.com", secret)},
        headers=h,
    )
    assert res.status_code == 200, res.text
    return {**HDR, "X-CSRF-Token": str(res.json()["csrf_token"])}


def test_export_import_round_trip_into_second_workspace(client: TestClient, world: World) -> None:  # noqa: F811
    h = _owner_headers(client)
    ws = world.workspace_id
    patch = {
        "name": "Export Source",
        "time_zone": "Europe/Berlin",
        "require_approval": False,
        "weekly_digest": False,
    }
    assert client.patch(f"/api/v1/workspaces/{ws}/settings", json=patch, headers=h).status_code == 200
    assert (
        client.post(
            f"/api/v1/workspaces/{ws}/templates",
            json={"name": "Hello", "body": "Hi {{name}}", "tags": ["greet"]},
            headers=h,
        ).status_code
        == 201
    )
    tag_res = client.post(f"/api/v1/workspaces/{ws}/posts/hashtags", json={"tag": "Heardloop"}, headers=h)
    assert tag_res.status_code == 201
    assert (
        client.post(
            f"/api/v1/workspaces/{ws}/audiences",
            json={
                "name": "Israel",
                "code": "IL",
                "time_zone": "Asia/Jerusalem",
                "weekend_days": [4, 5],
                "is_default": True,
            },
            headers=h,
        ).status_code
        == 201
    )
    assert (
        client.put(
            f"/api/v1/workspaces/{ws}/webhook",
            json={"url": "https://example.com/hooks/hl", "include_text": True},
            headers=h,
        ).status_code
        == 200
    )
    assert (
        client.put(
            "/api/v1/auth/me/preferences",
            json={"locale": "he", "theme": "dark", "accent": "#112233"},
            headers=h,
        ).status_code
        == 200
    )

    exported = client.get(f"/api/v1/workspaces/{ws}/settings/export", headers=h)
    assert exported.status_code == 200
    assert "attachment" in exported.headers.get("content-disposition", "")
    assert exported.headers.get("cache-control") == "no-store"
    data = exported.json()
    assert data["format"] == "heardloop-settings" and data["version"] == 1
    assert "secret" not in json.dumps(data)
    assert data["webhook"] == {
        "url": "https://example.com/hooks/hl",
        "include_text": True,
        "query_removed": False,
    }
    assert data["workspace"]["name"] == "Export Source"
    assert any(t["name"] == "Hello" for t in data["templates"])
    assert "Heardloop" in data["hashtags"]
    assert any(a["code"] == "IL" for a in data["audiences"])

    client.cookies.clear()
    h2 = _stranger_owner_headers(client)
    other = world.other_workspace_id

    preview = client.post(
        f"/api/v1/workspaces/{other}/settings/import/preview",
        content=json.dumps(data).encode("utf-8"),
        headers={**h2, "Content-Type": "application/json"},
    )
    assert preview.status_code == 200
    prev = preview.json()
    assert "Hello" in prev["templates_add"]
    assert "Heardloop" in prev["hashtags_add"]
    assert "IL" in prev["audiences_add"]
    assert prev["webhook"] == "will_be_set"
    assert prev["appearance"] is True

    assert client.get(f"/api/v1/workspaces/{other}/templates", headers=h2).json() == []
    assert client.get(f"/api/v1/workspaces/{other}/webhook", headers=h2).json()["configured"] is False

    groups = ("workspace", "templates", "hashtags", "audiences", "webhook", "appearance")
    apply_body = {**data, "apply": {k: True for k in groups}}
    imported = client.post(
        f"/api/v1/workspaces/{other}/settings/import",
        content=json.dumps(apply_body).encode("utf-8"),
        headers={**h2, "Content-Type": "application/json"},
    )
    assert imported.status_code == 200
    secret = imported.json()["webhook_secret"]
    assert secret and len(secret) > 20

    settings = client.get(f"/api/v1/workspaces/{other}/settings", headers=h2).json()
    assert settings["name"] == "Export Source"
    assert settings["time_zone"] == "Europe/Berlin"
    assert settings["require_approval"] is False
    templates = client.get(f"/api/v1/workspaces/{other}/templates", headers=h2).json()
    assert any(t["name"] == "Hello" and t["body"] == "Hi {{name}}" for t in templates)
    tags = client.get(f"/api/v1/workspaces/{other}/posts/hashtags", headers=h2).json()["saved"]
    assert "Heardloop" in tags
    audiences = client.get(f"/api/v1/workspaces/{other}/audiences", headers=h2).json()
    assert any(a["code"] == "IL" and a["time_zone"] == "Asia/Jerusalem" for a in audiences)
    webhook = client.get(f"/api/v1/workspaces/{other}/webhook", headers=h2).json()
    assert webhook["configured"] is True and webhook["url"] == "https://example.com/hooks/hl"
    prefs = client.get("/api/v1/auth/me", headers=h2).json()["ui_prefs"]
    assert prefs["locale"] == "he" and prefs["theme"] == "dark" and prefs["accent"] == "#112233"

    again = client.post(
        f"/api/v1/workspaces/{other}/settings/import",
        content=json.dumps(apply_body).encode("utf-8"),
        headers={**h2, "Content-Type": "application/json"},
    )
    assert again.status_code == 200
    assert again.json()["webhook_secret"] is None


def test_preview_does_not_write_and_bad_format_refused(client: TestClient, world: World) -> None:  # noqa: F811
    h = _owner_headers(client)
    ws = world.workspace_id
    bad = client.post(
        f"/api/v1/workspaces/{ws}/settings/import/preview",
        content=b'{"format":"nope","version":1}',
        headers={**h, "Content-Type": "application/json"},
    )
    assert bad.status_code == 422
    assert bad.json()["detail"] == "settings_import_unsupported"

    newer = {
        "format": "heardloop-settings",
        "version": 1,
        "app_version": "9.9.9",
        "exported_at": "2026-01-01T00:00:00Z",
        "workspace": {
            "name": "X",
            "timezone": "UTC",
            "require_approval": True,
            "weekly_digest": True,
        },
        "templates": [],
        "hashtags": [],
        "audiences": [],
        "webhook": None,
        "appearance": {},
        "future_field": True,
    }
    res = client.post(
        f"/api/v1/workspaces/{ws}/settings/import/preview",
        content=json.dumps(newer).encode("utf-8"),
        headers={**h, "Content-Type": "application/json"},
    )
    assert res.status_code == 422


def test_other_workspace_owner_cannot_export(client: TestClient, world: World) -> None:  # noqa: F811
    login(client, "stranger@example.com")
    assert client.get(f"/api/v1/workspaces/{world.workspace_id}/settings/export").status_code == 404


def test_export_never_contains_webhook_secret(client: TestClient, world: World) -> None:  # noqa: F811
    h = _owner_headers(client)
    ws = world.workspace_id
    put = client.put(
        f"/api/v1/workspaces/{ws}/webhook",
        json={"url": "https://hooks.example.test/a", "include_text": False},
        headers=h,
    )
    assert put.status_code == 200
    secret = put.json()["secret"]
    assert secret
    raw = client.get(f"/api/v1/workspaces/{ws}/settings/export", headers=h).text
    assert secret not in raw
    assert "webhook_secret" not in raw


def test_export_strips_webhook_url_query_token(client: TestClient, world: World) -> None:  # noqa: F811
    h = _owner_headers(client)
    ws = world.workspace_id
    put = client.put(
        f"/api/v1/workspaces/{ws}/webhook",
        json={"url": "https://hooks.example.com/x?token=abc", "include_text": False},
        headers=h,
    )
    assert put.status_code == 200
    exported = client.get(f"/api/v1/workspaces/{ws}/settings/export", headers=h)
    assert exported.status_code == 200
    raw = exported.text
    assert "abc" not in raw
    data = exported.json()
    assert data["webhook"] == {
        "url": "https://hooks.example.com/x",
        "include_text": False,
        "query_removed": True,
    }
    preview = client.post(
        f"/api/v1/workspaces/{ws}/settings/import/preview",
        content=json.dumps(data).encode("utf-8"),
        headers={**h, "Content-Type": "application/json"},
    )
    assert preview.status_code == 200
    assert preview.json()["webhook_query_removed"] is True
