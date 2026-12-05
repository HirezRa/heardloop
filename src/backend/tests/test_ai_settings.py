"""AI settings from the UI: URL normalisation, SSRF, models list, encryption (Prompt 51 / #163)."""

from __future__ import annotations

import json
from unittest.mock import AsyncMock, patch

import httpx
import pytest

from heardloop.ai_assist import AssistError
from heardloop.ai_runtime import (
    AI_KEY_CONTEXT,
    AiEndpoint,
    AiUrlError,
    assert_ai_url_allowed,
    list_models,
    normalize_ai_url,
    ollama_model_entry,
    public_settings_view,
)
from heardloop.config import Settings
from heardloop.models import AiSettingsRow
from heardloop.security.crypto import TokenProtector
from heardloop.timeutil import utcnow

LAN = "192.168.1.186"  # privacy-allow: example
LAN_SHORT = "192.168.1.1"  # privacy-allow: example
METADATA = "169.254.169.254"  # privacy-allow
LAN_OTHER = "192.168.1.10"  # privacy-allow: example


def _settings(**kw: str) -> Settings:
    values = {
        "DATABASE_URL": "postgresql+asyncpg://u@h/db",
        "HEARDLOOP_TOKEN_KEY": "A" * 43 + "=",
        **kw,
    }
    return Settings(**values)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("raw", "provider", "expected"),
    [
        (f"{LAN}:11434", "ollama", f"http://{LAN}:11434/v1"),
        (f"http://{LAN}:11434/", "ollama", f"http://{LAN}:11434/v1"),
        ("http://ollama:11434/v1", "ollama", "http://ollama:11434/v1"),
        (f"http://{LAN}:11434", "ollama", f"http://{LAN}:11434/v1"),
        ("", "openai", "https://api.openai.com/v1"),
        ("", "openrouter", "https://openrouter.ai/api/v1"),
        ("https://api.openai.com/v1", "openai", "https://api.openai.com/v1"),
    ],
)
def test_normalize_ai_url(raw: str, provider: str, expected: str) -> None:
    assert normalize_ai_url(raw, provider=provider) == expected


@pytest.mark.parametrize(
    ("raw", "provider"),
    [
        ("ftp://x/v1", "ollama"),
        (f"http://user:pw@{LAN_SHORT}:11434/v1", "ollama"),
        (f"http://{LAN_SHORT}:11434/v1?x=1", "ollama"),
        (f"http://{LAN_SHORT}:11434/v1#frag", "ollama"),
        ("", "ollama"),
        ("", "other"),
    ],
)
def test_normalize_ai_url_rejects(raw: str, provider: str) -> None:
    with pytest.raises(AiUrlError):
        normalize_ai_url(raw, provider=provider)


@pytest.mark.asyncio
async def test_ssrf_refuses_link_local_metadata_and_services() -> None:
    with pytest.raises(AiUrlError):
        await assert_ai_url_allowed(f"http://{METADATA}/v1", provider="ollama")
    with pytest.raises(AiUrlError):
        await assert_ai_url_allowed("http://db:11434/v1", provider="ollama")
    with pytest.raises(AiUrlError):
        await assert_ai_url_allowed("http://api/v1", provider="ollama")
    with pytest.raises(AiUrlError):
        await assert_ai_url_allowed("http://backup:11434/v1", provider="ollama")
    with pytest.raises(AiUrlError):
        await assert_ai_url_allowed("http://openrouter.ai/api/v1", provider="openrouter")  # http
    with patch("heardloop.delivery.check_destination", new_callable=AsyncMock, return_value=None):
        await assert_ai_url_allowed("https://openrouter.ai/api/v1", provider="openrouter")
    with patch("heardloop.delivery.check_destination", new_callable=AsyncMock, return_value=None) as check:
        await assert_ai_url_allowed(f"http://{LAN}:11434/v1", provider="ollama")
        check.assert_awaited_once()
        assert check.await_args.kwargs.get("allow_private") is True


@pytest.mark.asyncio
async def test_list_models_openai_shape_and_cap() -> None:
    payload = {"data": [{"id": f"m{i}"} for i in range(250)] + [{"id": "Alpha"}, {"id": "alpha"}]}

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/models")
        return httpx.Response(200, json=payload)

    endpoint = AiEndpoint(
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt",
        api_key="sk-test",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        names = await list_models(http, endpoint)
    assert len(names) == 200
    assert names[0].id.lower() <= names[-1].id.lower()
    assert names[0].label == names[0].id


@pytest.mark.asyncio
async def test_list_models_ollama_tags_fallback() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/models"):
            return httpx.Response(404, json={"error": "nope"})
        if request.url.path.endswith("/api/tags"):
            return httpx.Response(
                200,
                json={
                    "models": [
                        {
                            "name": "qwen2.5:7b",
                            "details": {"parameter_size": "7.6B"},
                            "capabilities": ["completion"],
                        },
                        {
                            "name": "nomic-embed-text",
                            "details": {"parameter_size": "137M"},
                            "capabilities": ["embedding"],
                        },
                        {"name": "mistral", "capabilities": ["completion", "tools"]},
                    ]
                },
            )
        return httpx.Response(500)

    endpoint = AiEndpoint(
        provider="ollama",
        base_url=f"http://{LAN}:11434/v1",
        model="llama3.1:8b",
        api_key="",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        names = await list_models(http, endpoint)
    assert [m.id for m in names] == ["mistral", "qwen2.5:7b"]
    assert names[1].label == "qwen2.5:7b · 7.6B"


def test_ollama_model_entry_filters_and_labels() -> None:
    assert ollama_model_entry(
        {"name": "nomic-embed-text", "capabilities": ["embedding"]}
    ) is None
    entry = ollama_model_entry(
        {
            "name": "qwen2.5:7b",
            "details": {"parameter_size": "7.6B"},
            "capabilities": ["completion", "thinking"],
        }
    )
    assert entry is not None
    assert entry.id == "qwen2.5:7b" and entry.label == "qwen2.5:7b · 7.6B"
    # Older tags without capabilities stay visible.
    legacy = ollama_model_entry({"name": "llama3.1:8b"})
    assert legacy is not None and legacy.label == "llama3.1:8b"


@pytest.mark.asyncio
async def test_list_models_classifies_auth_error() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, content=b"nope sk-secret-key")

    endpoint = AiEndpoint(
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt",
        api_key="sk-secret-key",
    )
    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(AssistError) as exc:
            await list_models(http, endpoint)
    assert exc.value.code == "auth"
    assert exc.value.detail is None or "sk-secret-key" not in (exc.value.detail or "")


def test_key_encrypted_and_last4_never_full_key() -> None:
    protector = TokenProtector("A" * 43 + "=")
    key = "sk-live-abcdefghijklmnopqrstuvwxyz"
    enc = protector.protect(key, AI_KEY_CONTEXT)
    assert key not in enc
    assert protector.unprotect(enc, AI_KEY_CONTEXT) == key
    row = AiSettingsRow(
        id=1,
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt-4o-mini",
        api_key_encrypted=enc,
        api_key_last4=key[-4:],
        updated_at=utcnow(),
    )
    env = AiEndpoint(provider="ollama", base_url="", model="", api_key="")
    view = public_settings_view(row, env)
    blob = json.dumps(view, default=str)
    assert key not in blob
    assert view["api_key_last4"] == key[-4:]
    assert view["has_api_key"] is True


def test_public_view_prefers_settings_source() -> None:
    row = AiSettingsRow(
        id=1,
        provider="ollama",
        base_url=f"http://{LAN_OTHER}:11434/v1",
        model="llama",
        api_key_encrypted=None,
        api_key_last4=None,
        updated_at=utcnow(),
    )
    env = AiEndpoint(
        provider="openai",
        base_url="https://api.openai.com/v1",
        model="gpt",
        api_key="sk-env",
        source="env",
    )
    view = public_settings_view(row, env)
    assert view["source"] == "settings"
    assert view["provider"] == "ollama"
    assert "sk-env" not in json.dumps(view, default=str)
