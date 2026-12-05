"""Runtime AI endpoint: UI-saved settings win over .env; URL normalisation and model listing."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlparse
from uuid import UUID

import httpx
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from heardloop import delivery
from heardloop.ai_assist import (
    MAX_ERROR_BODY_BYTES,
    MAX_RESPONSE_BYTES,
    AssistError,
    classify_http_status,
    sanitize_detail,
)
from heardloop.config import AI_PROVIDER_DEFAULT_BASE, CLOUD_AI_PROVIDERS, Settings
from heardloop.models import AiSettingsRow
from heardloop.security.crypto import TokenProtector
from heardloop.timeutil import utcnow

AI_KEY_CONTEXT = "ai-api-key"
MAX_MODELS = 200
KNOWN_CLOUD_HOSTS = {
    "openrouter": frozenset({"openrouter.ai"}),
    "openai": frozenset({"api.openai.com"}),
    "anthropic": frozenset({"api.anthropic.com"}),
}
PROVIDERS = frozenset({"ollama", "openrouter", "openai", "anthropic", "other"})


class AiUrlError(ValueError):
    """Stable code in ``args[0]`` for the API (e.g. ``invalid_ai_url``)."""


@dataclass(frozen=True, slots=True)
class ModelEntry:
    """One selectable model: stable id for the form, label for the picker."""

    id: str
    label: str


@dataclass(frozen=True)
class AiEndpoint:
    """What ``build_request`` / ``check_connection`` / ``assist`` need (Settings-compatible)."""

    provider: str
    base_url: str
    model: str
    api_key: str
    anthropic_workspace_id: str = ""
    app_base_url: str = "http://localhost:8380"
    timeout_seconds: float = 60.0
    check_timeout_seconds: float = 120.0
    source: str = "env"  # env | settings

    @property
    def ai_provider(self) -> str:
        return self.provider if self.provider != "other" else "openai"

    @property
    def ai_effective_base_url(self) -> str:
        return self.base_url

    @property
    def ai_model(self) -> str:
        return self.model

    @property
    def ai_anthropic_workspace_id(self) -> str:
        return self.anthropic_workspace_id

    @property
    def ai_api_key(self) -> SecretStr:
        return SecretStr(self.api_key)

    @property
    def ai_timeout_seconds(self) -> float:
        return self.timeout_seconds

    @property
    def ai_check_timeout_seconds(self) -> float:
        return self.check_timeout_seconds

    @property
    def ai_is_cloud(self) -> bool:
        return self.provider in CLOUD_AI_PROVIDERS or self.provider == "other"

    @property
    def ai_configured(self) -> bool:
        if not self.model or not self.base_url:
            return False
        return bool(self.api_key) if self.ai_is_cloud else True

    @property
    def ai_host(self) -> str | None:
        if not self.base_url:
            return None
        # Host for form checks even when model is still empty (Prompt 52).
        if not self.model and not self.ai_is_cloud:
            return urlparse(self.base_url).netloc or None
        if not self.ai_configured:
            return None
        return urlparse(self.base_url).netloc or None


def endpoint_from_env(settings: Settings) -> AiEndpoint:
    return AiEndpoint(
        provider=settings.ai_provider,
        base_url=settings.ai_effective_base_url,
        model=settings.ai_model,
        api_key=settings.ai_api_key.get_secret_value(),
        anthropic_workspace_id=settings.ai_anthropic_workspace_id,
        app_base_url=settings.app_base_url,
        timeout_seconds=settings.ai_timeout_seconds,
        check_timeout_seconds=settings.ai_check_timeout_seconds,
        source="env",
    )


def endpoint_from_row(row: AiSettingsRow, *, protector: TokenProtector, settings: Settings) -> AiEndpoint:
    key = ""
    if row.api_key_encrypted:
        key = protector.unprotect(row.api_key_encrypted, AI_KEY_CONTEXT)
    return AiEndpoint(
        provider=row.provider,
        base_url=row.base_url,
        model=row.model,
        api_key=key,
        anthropic_workspace_id=settings.ai_anthropic_workspace_id,
        app_base_url=settings.app_base_url,
        timeout_seconds=settings.ai_timeout_seconds,
        check_timeout_seconds=settings.ai_check_timeout_seconds,
        source="settings",
    )


async def load_row(db: AsyncSession) -> AiSettingsRow | None:
    return (await db.execute(select(AiSettingsRow).where(AiSettingsRow.id == 1))).scalar_one_or_none()


async def resolve_endpoint(db: AsyncSession, *, protector: TokenProtector, settings: Settings) -> AiEndpoint:
    row = await load_row(db)
    if row is not None:
        return endpoint_from_row(row, protector=protector, settings=settings)
    return endpoint_from_env(settings)


def normalize_ai_url(raw: str, *, provider: str) -> str:
    """Normalise a user-typed AI base URL. Raises ``AiUrlError`` with a stable code."""
    text = (raw or "").strip()
    if not text or text.startswith("<"):
        if provider in CLOUD_AI_PROVIDERS:
            return AI_PROVIDER_DEFAULT_BASE[provider]
        raise AiUrlError("ai_url_required")
    if "://" not in text:
        text = "http://" + text
    try:
        parsed = urlparse(text)
    except ValueError as exc:
        raise AiUrlError("invalid_ai_url") from exc
    if parsed.scheme not in ("http", "https"):
        raise AiUrlError("invalid_ai_url")
    if parsed.username is not None or parsed.password is not None:
        raise AiUrlError("invalid_ai_url")
    if parsed.query or parsed.fragment:
        raise AiUrlError("invalid_ai_url")
    host = (parsed.hostname or "").lower().rstrip(".")
    if not host:
        raise AiUrlError("invalid_ai_url")
    path = (parsed.path or "").rstrip("/")
    if provider == "ollama":
        if path in ("", "/"):
            path = "/v1"
        elif not path.endswith("/v1"):
            path = path + "/v1"
    elif provider in CLOUD_AI_PROVIDERS and not path:
        path = "/v1"
    netloc = f"{host}:{parsed.port}" if parsed.port else host
    return f"{parsed.scheme}://{netloc}{path}"


async def assert_ai_url_allowed(url: str, *, provider: str) -> None:
    """SSRF + cloud host rules. Raises ``AiUrlError``."""
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower().rstrip(".")
    # Own compose services + backup (prompt 51).
    blocked = delivery.BLOCKED_HOSTS | frozenset({"backup"})
    if host in blocked:
        raise AiUrlError("blocked_destination")
    if provider in KNOWN_CLOUD_HOSTS:
        if parsed.scheme != "https":
            raise AiUrlError("ai_https_required")
        allowed = KNOWN_CLOUD_HOSTS[provider]
        if host not in allowed and not any(host.endswith("." + h) for h in allowed):
            raise AiUrlError("ai_host_not_allowed")
        # Still run destination check (DNS / blocked ranges).
        err = await delivery.check_destination(url, allow_private=False)
        if err:
            raise AiUrlError(err)
        return
    if provider == "other":
        if parsed.scheme != "https":
            raise AiUrlError("ai_https_required")
        err = await delivery.check_destination(url, allow_private=False)
        if err:
            raise AiUrlError(err)
        return
    # Local Ollama: private LAN OK; link-local / metadata / own services refused.
    err = await delivery.check_destination(url, allow_private=True)
    if err:
        raise AiUrlError(err)


def _last4(key: str) -> str | None:
    key = key.strip()
    if len(key) < 4:
        return key or None
    return key[-4:]


async def save_settings(
    db: AsyncSession,
    *,
    protector: TokenProtector,
    provider: str,
    base_url: str,
    model: str,
    api_key: str | None,
    keep_existing_key: bool,
    user_id: UUID,
) -> AiSettingsRow:
    row = await load_row(db)
    now = utcnow()
    if row is None:
        row = AiSettingsRow(id=1, provider=provider, base_url=base_url, model=model, updated_at=now)
        db.add(row)
    row.provider = provider
    row.base_url = base_url
    row.model = model
    row.updated_by = user_id
    row.updated_at = now
    if api_key is not None and api_key != "":
        row.api_key_encrypted = protector.protect(api_key, AI_KEY_CONTEXT)
        row.api_key_last4 = _last4(api_key)
    elif not keep_existing_key:
        row.api_key_encrypted = None
        row.api_key_last4 = None
    await db.flush()
    return row


async def reset_settings(db: AsyncSession) -> None:
    row = await load_row(db)
    if row is not None:
        await db.delete(row)
        await db.flush()


async def remove_key(db: AsyncSession, *, user_id: UUID) -> AiSettingsRow | None:
    row = await load_row(db)
    if row is None:
        return None
    row.api_key_encrypted = None
    row.api_key_last4 = None
    row.updated_by = user_id
    row.updated_at = utcnow()
    await db.flush()
    return row


def public_settings_view(row: AiSettingsRow | None, env: AiEndpoint) -> dict[str, Any]:
    if row is not None:
        has_key = bool(row.api_key_encrypted)
        is_cloud = row.provider in CLOUD_AI_PROVIDERS or row.provider == "other"
        configured = bool(row.model and row.base_url) and (not is_cloud or has_key)
        return {
            "source": "settings",
            "provider": row.provider,
            "base_url": row.base_url,
            "model": row.model,
            "has_api_key": has_key,
            "api_key_last4": row.api_key_last4,
            "configured": configured,
            "host": urlparse(row.base_url).netloc or None,
            "updated_at": row.updated_at,
        }
    return {
        "source": "env",
        "provider": env.provider,
        "base_url": env.base_url or None,
        "model": env.model or None,
        "has_api_key": bool(env.api_key),
        "api_key_last4": _last4(env.api_key) if env.api_key else None,
        "configured": env.ai_configured,
        "host": env.ai_host,
        "updated_at": None,
    }


async def _read_capped(response: httpx.Response, *, limit: int) -> bytes:
    chunks: list[bytes] = []
    size = 0
    async for chunk in response.aiter_bytes():
        size += len(chunk)
        if size > limit:
            raise AssistError("bad_response")
        chunks.append(chunk)
    return b"".join(chunks)


def _dedupe_models(entries: list[ModelEntry]) -> list[ModelEntry]:
    seen: set[str] = set()
    out: list[ModelEntry] = []
    for entry in sorted(entries, key=lambda e: e.id.lower()):
        key = entry.id.lower()
        if key in seen:
            continue
        seen.add(key)
        out.append(entry)
        if len(out) >= MAX_MODELS:
            break
    return out


def ollama_model_entry(item: dict[str, object]) -> ModelEntry | None:
    """Filter Ollama tag rows: keep completion models; label with parameter size when present."""
    name = item.get("name") or item.get("model")
    if not isinstance(name, str) or not name.strip():
        return None
    mid = name.strip()
    caps = item.get("capabilities")
    # Newer Ollama: hide embedding-only (and anything without completion).
    if isinstance(caps, list) and caps and "completion" not in caps:
        return None
    details = item.get("details")
    size = None
    if isinstance(details, dict):
        raw_size = details.get("parameter_size")
        if isinstance(raw_size, str) and raw_size.strip():
            size = raw_size.strip()
    label = f"{mid} · {size}" if size else mid
    return ModelEntry(id=mid, label=label)


async def list_models(http: httpx.AsyncClient, endpoint: AiEndpoint) -> list[ModelEntry]:
    """OpenAI ``GET /models``; Ollama falls back to ``GET /api/tags``. Max 200."""
    if not endpoint.base_url:
        raise AssistError("not_configured")
    key = endpoint.api_key
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    base = endpoint.base_url.rstrip("/")
    entries: list[ModelEntry] = []
    try:
        async with http.stream(
            "GET",
            base + "/models",
            headers=headers,
            timeout=httpx.Timeout(endpoint.timeout_seconds, connect=10.0),
            follow_redirects=False,
        ) as response:
            if response.status_code == 200:
                body = await _read_capped(response, limit=MAX_RESPONSE_BYTES)
                data = json.loads(body)
                for item in data.get("data") or []:
                    if not isinstance(item, dict):
                        continue
                    mid = item.get("id")
                    if isinstance(mid, str) and mid.strip():
                        name = mid.strip()
                        entries.append(ModelEntry(id=name, label=name))
            elif response.is_redirect:
                raise AssistError("provider_error")
            else:
                err_body = await _read_capped(response, limit=MAX_ERROR_BODY_BYTES)
                # Ollama without /v1/models: try tags
                if endpoint.provider == "ollama" and response.status_code in (404, 405):
                    entries = await _ollama_tags(http, base, headers, endpoint.timeout_seconds)
                else:
                    raise AssistError(
                        classify_http_status(response.status_code),
                        detail=sanitize_detail(err_body, api_key=key),
                        http_status=response.status_code,
                    )
    except AssistError:
        raise
    except httpx.TimeoutException:
        raise AssistError("timeout") from None
    except httpx.HTTPError:
        raise AssistError("unreachable") from None
    except (ValueError, TypeError, KeyError):
        raise AssistError("bad_response") from None

    if not entries and endpoint.provider == "ollama":
        entries = await _ollama_tags(http, base, headers, endpoint.timeout_seconds)

    return _dedupe_models(entries)


async def _ollama_tags(
    http: httpx.AsyncClient, base_v1: str, headers: dict[str, str], timeout_seconds: float
) -> list[ModelEntry]:
    # http://host:11434/v1 -> http://host:11434/api/tags
    root = re.sub(r"/v1$", "", base_v1.rstrip("/"))
    try:
        async with http.stream(
            "GET",
            root + "/api/tags",
            headers=headers,
            timeout=httpx.Timeout(timeout_seconds, connect=10.0),
            follow_redirects=False,
        ) as response:
            if response.status_code != 200:
                err_body = await _read_capped(response, limit=MAX_ERROR_BODY_BYTES)
                raise AssistError(
                    classify_http_status(response.status_code),
                    detail=sanitize_detail(err_body),
                    http_status=response.status_code,
                )
            body = await _read_capped(response, limit=MAX_RESPONSE_BYTES)
            data = json.loads(body)
    except AssistError:
        raise
    except httpx.TimeoutException:
        raise AssistError("timeout") from None
    except httpx.HTTPError:
        raise AssistError("unreachable") from None
    except (ValueError, TypeError):
        raise AssistError("bad_response") from None
    entries: list[ModelEntry] = []
    for item in data.get("models") or []:
        if isinstance(item, dict):
            entry = ollama_model_entry(item)
            if entry is not None:
                entries.append(entry)
    return entries
