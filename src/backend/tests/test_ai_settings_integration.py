"""AI settings UI APIs against PostgreSQL. Needs TEST_DATABASE_URL."""

from __future__ import annotations

import os
from collections.abc import Iterator
from unittest.mock import AsyncMock, patch

import pytest
from fastapi.testclient import TestClient

from heardloop.ai_assist import ConnectionCheck
from heardloop.ai_runtime import ModelEntry
from heardloop.api import routes_ai
from heardloop.config import get_settings
from tests.test_auth_integration import PASSWORD, World, login, world  # noqa: F401
from tests.test_backup_export_integration import _make_instance_owner
from tests.test_backup_restore_integration import fresh_totp
from tests.test_posts_integration import _h

URL = os.environ.get("TEST_DATABASE_URL")
pytestmark = pytest.mark.skipif(not URL, reason="TEST_DATABASE_URL not set")


@pytest.fixture
def client(world: World, monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:  # noqa: F811
    monkeypatch.delenv("AI_BASE_URL", raising=False)
    monkeypatch.delenv("AI_MODEL", raising=False)
    monkeypatch.delenv("AI_API_KEY", raising=False)
    get_settings.cache_clear()
    from heardloop.api.main import create_app

    with TestClient(create_app(), base_url="https://testserver") as c:
        yield c
    get_settings.cache_clear()
    routes_ai._last_check.clear()
    routes_ai._models_bucket.clear()


def test_settings_authz_and_key_never_returned(client: TestClient, world: World) -> None:  # noqa: F811
    login(client, "editor@example.com")
    assert client.get("/api/v1/ai/settings", headers=_h(client)).status_code == 200

    login(client, "owner@example.com")
    _make_instance_owner(world)
    h = _h(client)
    got = client.get("/api/v1/ai/settings", headers=h)
    assert got.status_code == 200
    body = got.json()
    assert body["can_edit"] is True
    assert "api_key" not in body
    assert body["has_api_key"] is False

    # Save without password when sending a key -> refused (dummy MFA: not checked yet)
    refused = client.put(
        "/api/v1/ai/settings",
        headers=h,
        json={
            "provider": "openai",
            "base_url": "",
            "model": "gpt-4o-mini",
            "api_key": "sk-test-secret-abcdef",
            "mfa_code": "000000",
            "cloud_acknowledged": True,
        },
    )
    assert refused.status_code == 400 and refused.json()["detail"] == "password_required"

    with (
        patch("heardloop.ai_runtime.assert_ai_url_allowed", new_callable=AsyncMock),
        patch(
            "heardloop.api.routes_ai.check_connection",
            new_callable=AsyncMock,
            return_value=ConnectionCheck(
                ok=True,
                code=None,
                host="api.openai.com",
                model="gpt-4o-mini",
                http_status=200,
                latency_ms=12,
                detail=None,
            ),
        ),
    ):
        # Form check does not require password
        check = client.post(
            "/api/v1/ai/check",
            headers=h,
            json={
                "provider": "openai",
                "base_url": "",
                "model": "gpt-4o-mini",
                "api_key": "sk-test-secret-abcdef",
            },
        )
        assert check.status_code == 200 and check.json()["ok"] is True

        saved = client.put(
            "/api/v1/ai/settings",
            headers=h,
            json={
                "provider": "openai",
                "base_url": "",
                "model": "gpt-4o-mini",
                "api_key": "sk-test-secret-abcdef",
                "current_password": PASSWORD,
                "mfa_code": fresh_totp(),
                "cloud_acknowledged": True,
            },
        )
    assert saved.status_code == 200, saved.text
    out = saved.json()
    assert out["source"] == "settings"
    assert out["has_api_key"] is True
    assert out["api_key_last4"] == "cdef"
    blob = saved.text
    assert "sk-test-secret-abcdef" not in blob

    me = client.get("/api/v1/auth/me", headers=h).json()
    assert me["ai_assist"] is True
    assert me["ai_host"] == "api.openai.com"

    reset = client.post(
        "/api/v1/ai/settings/reset",
        headers=h,
        json={"current_password": PASSWORD, "mfa_code": fresh_totp()},
    )
    assert reset.status_code == 200
    assert reset.json()["source"] == "env"


def test_non_instance_owner_cannot_save(client: TestClient, world: World) -> None:  # noqa: F811
    # Seeded owner is not instance owner: workspace "Other" belongs only to stranger.
    login(client, "owner@example.com")
    h = _h(client)
    caps = client.get("/api/v1/ai/settings", headers=h).json()
    assert caps["instance_owner"] is False
    assert caps["can_edit"] is False
    res = client.put(
        "/api/v1/ai/settings",
        headers=h,
        json={
            "provider": "ollama",
            "base_url": "http://192.168.1.10:11434",  # privacy-allow: example
            "model": "llama",
            "mfa_code": "000000",
        },
    )
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail == "instance_owner_required" or (
        isinstance(detail, dict) and detail.get("code") == "instance_owner_required"
    )


def test_form_check_empty_model_lists_without_not_configured(client: TestClient, world: World) -> None:  # noqa: F811
    login(client, "owner@example.com")
    _make_instance_owner(world)
    h = _h(client)
    with (
        patch("heardloop.ai_runtime.assert_ai_url_allowed", new_callable=AsyncMock),
        patch(
            "heardloop.api.routes_ai.list_models",
            new_callable=AsyncMock,
            return_value=[
                ModelEntry(id="qwen2.5:7b", label="qwen2.5:7b · 7.6B"),
                ModelEntry(id="mistral", label="mistral"),
            ],
        ),
    ):
        check = client.post(
            "/api/v1/ai/check",
            headers=h,
            json={
                "provider": "ollama",
                "base_url": "http://192.168.1.10:11434",  # privacy-allow: example
                "model": "",
            },
        )
    assert check.status_code == 200, check.text
    body = check.json()
    assert body["ok"] is True
    assert body["code"] == "choose_model"
    assert body["code"] != "not_configured"
    assert [m["id"] for m in body["models"]] == ["qwen2.5:7b", "mistral"]
    assert body["models"][0]["label"] == "qwen2.5:7b · 7.6B"


def test_models_twice_quickly_does_not_429(client: TestClient, world: World) -> None:  # noqa: F811
    """Open-card then Check both hit /models; token bucket must allow the burst."""
    login(client, "owner@example.com")
    _make_instance_owner(world)
    h = _h(client)
    payload = {
        "provider": "ollama",
        "base_url": "http://192.168.1.10:11434",  # privacy-allow: example
        "model": "qwen2.5:7b",
    }
    with (
        patch("heardloop.ai_runtime.assert_ai_url_allowed", new_callable=AsyncMock),
        patch(
            "heardloop.api.routes_ai.list_models",
            new_callable=AsyncMock,
            return_value=[ModelEntry(id=f"m{i}", label=f"m{i}") for i in range(11)],
        ),
    ):
        first = client.post("/api/v1/ai/models", headers=h, json=payload)
        second = client.post("/api/v1/ai/models", headers=h, json=payload)
    assert first.status_code == 200, first.text
    assert second.status_code == 200, second.text
    assert len(first.json()["models"]) == 11
    assert len(second.json()["models"]) == 11
