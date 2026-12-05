"""AI connection check and instance AI settings from the UI (Prompt 50 / #112, Prompt 51 / #163)."""

from __future__ import annotations

import re
import time
import uuid
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from pydantic import Field
from sqlalchemy import select

from heardloop import audit
from heardloop.ai_assist import AssistError, ConnectionCheck, check_connection
from heardloop.ai_runtime import (
    AI_KEY_CONTEXT,
    PROVIDERS,
    AiEndpoint,
    AiUrlError,
    ModelEntry,
    assert_ai_url_allowed,
    endpoint_from_env,
    list_models,
    load_row,
    normalize_ai_url,
    public_settings_view,
    remove_key,
    reset_settings,
    resolve_endpoint,
    save_settings,
)
from heardloop.api.deps import CurrentPrincipal, Db, client_ip, require_client_header
from heardloop.api.routes_backup import _require_instance_owner, _verify_account_password
from heardloop.api.routes_mfa import confirm_second_factor
from heardloop.api.schemas import Strict
from heardloop.auth.permissions import Permission, has_permission
from heardloop.backup_export import unowned_workspace_names
from heardloop.config import get_settings
from heardloop.models import Membership
from heardloop.security.crypto import TokenProtector
from heardloop.timeutil import utcnow

router = APIRouter(prefix="/api/v1/ai", tags=["ai"], dependencies=[Depends(require_client_header)])

CHECK_INTERVAL_SEC = 10.0
# Models list: token bucket (capacity 6, refill 6/minute) — separate from check cooldown.
MODELS_BUCKET_CAPACITY = 6.0
MODELS_BUCKET_REFILL_PER_SEC = MODELS_BUCKET_CAPACITY / 60.0
_last_check: dict[uuid.UUID, float] = {}
# user_id -> (tokens remaining, monotonic timestamp of last update)
_models_bucket: dict[uuid.UUID, tuple[float, float]] = {}
WorkspaceIdQuery = Annotated[uuid.UUID, Query(description="Workspace that authorises this check")]

_MODEL_RE = re.compile(r"^[A-Za-z0-9._:/\-@]{1,200}$")


class AiModelOut(Strict):
    id: str
    label: str


class AiCheckOut(Strict):
    ok: bool
    code: str | None = None
    host: str | None = None
    model: str | None = None
    http_status: int | None = None
    latency_ms: int | None = None
    detail: str | None = None
    models: list[AiModelOut] = Field(default_factory=list)


class AiSettingsOut(Strict):
    source: Literal["settings", "env"]
    provider: str | None = None
    base_url: str | None = None
    model: str | None = None
    has_api_key: bool = False
    api_key_last4: str | None = None
    configured: bool = False
    host: str | None = None
    updated_at: datetime | None = None
    can_edit: bool = False
    instance_owner: bool = False
    unowned_workspaces: list[str] = Field(default_factory=list)
    normalized_url: str | None = None  # optional preview for form normalisation


class AiFormIn(Strict):
    provider: str = Field(min_length=1, max_length=32)
    base_url: str = Field(default="", max_length=512)
    model: str = Field(default="", max_length=200)
    api_key: str | None = Field(default=None, max_length=4096)
    keep_existing_key: bool = False


class AiSaveIn(AiFormIn):
    mfa_code: str = Field(min_length=6, max_length=32)
    current_password: str | None = Field(default=None, min_length=1, max_length=200)
    cloud_acknowledged: bool = False


class AiResetIn(Strict):
    mfa_code: str = Field(min_length=6, max_length=32)
    current_password: str = Field(min_length=1, max_length=200)


class AiRemoveKeyIn(Strict):
    mfa_code: str = Field(min_length=6, max_length=32)
    current_password: str = Field(min_length=1, max_length=200)


class AiModelsOut(Strict):
    models: list[AiModelOut]
    normalized_url: str


class AiNormalizeOut(Strict):
    url: str


def _rate_limit(bucket: dict[uuid.UUID, float], user_id: uuid.UUID) -> None:
    """Simple cooldown (check endpoint). Includes Retry-After when limited."""
    now = time.monotonic()
    previous = bucket.get(user_id)
    if previous is not None and (now - previous) < CHECK_INTERVAL_SEC:
        wait = max(1, int(CHECK_INTERVAL_SEC - (now - previous) + 0.999))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests",
            headers={"Retry-After": str(wait)},
        )
    bucket[user_id] = now


def _models_rate_limit(user_id: uuid.UUID) -> None:
    """Token bucket for /models: 6 requests/minute per user (separate from check)."""
    now = time.monotonic()
    tokens, last = _models_bucket.get(user_id, (MODELS_BUCKET_CAPACITY, now))
    tokens = min(MODELS_BUCKET_CAPACITY, tokens + (now - last) * MODELS_BUCKET_REFILL_PER_SEC)
    if tokens < 1.0:
        wait = max(1, int((1.0 - tokens) / MODELS_BUCKET_REFILL_PER_SEC + 0.999))
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "too_many_requests",
            headers={"Retry-After": str(wait)},
        )
    _models_bucket[user_id] = (tokens - 1.0, now)


def _model_outs(entries: list[ModelEntry]) -> list[AiModelOut]:
    return [AiModelOut(id=e.id, label=e.label) for e in entries]


def _out(result: ConnectionCheck, *, models: list[ModelEntry] | None = None) -> AiCheckOut:
    return AiCheckOut(
        ok=result.ok,
        code=result.code,
        host=result.host,
        model=result.model,
        http_status=result.http_status,
        latency_ms=result.latency_ms,
        detail=result.detail,
        models=_model_outs(models or []),
    )


def _protector(request: Request) -> TokenProtector:
    return request.app.state.token_protector


def _url_http(exc: AiUrlError) -> HTTPException:
    code = str(exc.args[0]) if exc.args else "invalid_ai_url"
    return HTTPException(status.HTTP_400_BAD_REQUEST, code)


async def _require_workspace_owner(db: Db, principal: CurrentPrincipal, workspace_id: uuid.UUID) -> None:
    membership = (
        await db.execute(
            select(Membership).where(
                Membership.workspace_id == workspace_id, Membership.user_id == principal.user.id
            )
        )
    ).scalar_one_or_none()
    if membership is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "workspace_not_found")
    if not has_permission(membership.role, Permission.SETTINGS_MANAGE):
        raise HTTPException(status.HTTP_403_FORBIDDEN, "forbidden")
    if principal.user.mfa_enabled_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "mfa_required")


async def _endpoint_from_form(
    body: AiFormIn,
    *,
    db: Db,
    protector: TokenProtector,
) -> AiEndpoint:
    provider = body.provider.strip().lower()
    if provider not in PROVIDERS:
        raise AiUrlError("invalid_ai_provider")
    model = (body.model or "").strip()
    if model and not _MODEL_RE.fullmatch(model):
        raise AiUrlError("invalid_ai_model")
    base = normalize_ai_url(body.base_url, provider=provider)
    await assert_ai_url_allowed(base, provider=provider)
    settings = get_settings()
    key = (body.api_key or "").strip()
    if not key and body.keep_existing_key:
        row = await load_row(db)
        if row is not None and row.api_key_encrypted:
            key = protector.unprotect(row.api_key_encrypted, AI_KEY_CONTEXT)
    return AiEndpoint(
        provider=provider,
        base_url=base,
        model=model,
        api_key=key,
        anthropic_workspace_id=settings.ai_anthropic_workspace_id,
        app_base_url=settings.app_base_url,
        timeout_seconds=settings.ai_timeout_seconds,
        check_timeout_seconds=settings.ai_check_timeout_seconds,
        source="settings",
    )


@router.get("/settings")
async def get_ai_settings(principal: CurrentPrincipal, db: Db, request: Request) -> AiSettingsOut:
    """Any signed-in user: current AI settings (no key). Instance owners get can_edit."""
    settings = get_settings()
    protector = _protector(request)
    row = await load_row(db)
    env = endpoint_from_env(settings)
    view = public_settings_view(row, env)
    if row is not None:
        # Prefer duck-typed configured (cloud needs a key).
        ep = await resolve_endpoint(db, protector=protector, settings=settings)
        view["configured"] = ep.ai_configured
        view["host"] = ep.ai_host
    missing = await unowned_workspace_names(db, principal.user.id)
    instance_owner = not missing and principal.user.mfa_enabled_at is not None
    return AiSettingsOut(
        **view,
        can_edit=instance_owner,
        instance_owner=not missing,
        unowned_workspaces=missing,
    )


@router.post("/normalize")
async def normalize_url(body: AiFormIn, principal: CurrentPrincipal, db: Db) -> AiNormalizeOut:
    """Preview the normalised base URL (instance owner)."""
    await _require_instance_owner(db, principal)
    try:
        provider = body.provider.strip().lower()
        if provider not in PROVIDERS:
            raise AiUrlError("invalid_ai_provider")
        url = normalize_ai_url(body.base_url, provider=provider)
        await assert_ai_url_allowed(url, provider=provider)
    except AiUrlError as exc:
        raise _url_http(exc) from None
    return AiNormalizeOut(url=url)


@router.post("/models")
async def ai_models(
    body: AiFormIn,
    principal: CurrentPrincipal,
    db: Db,
    request: Request,
) -> AiModelsOut:
    """List models from the form values (unsaved). Instance owner; token-bucket limited per user."""
    await _require_instance_owner(db, principal)
    _models_rate_limit(principal.user.id)
    try:
        endpoint = await _endpoint_from_form(body, db=db, protector=_protector(request))
        entries = await list_models(request.app.state.http, endpoint)
    except AiUrlError as exc:
        raise _url_http(exc) from None
    except AssistError as exc:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, exc.code) from None
    return AiModelsOut(models=_model_outs(entries), normalized_url=endpoint.base_url)


@router.api_route("/check", methods=["GET", "POST"])
async def ai_check(
    request: Request,
    principal: CurrentPrincipal,
    db: Db,
    workspace_id: WorkspaceIdQuery | None = None,
) -> AiCheckOut:
    """Probe AI: saved/env (workspace owner + workspace_id) or form body (instance owner)."""
    content_type = (request.headers.get("content-type") or "").lower()
    has_json = request.method == "POST" and "application/json" in content_type
    if has_json:
        await _require_instance_owner(db, principal)
        _rate_limit(_last_check, principal.user.id)
        raw = await request.json()
        try:
            body = AiFormIn.model_validate(raw)
            endpoint = await _endpoint_from_form(body, db=db, protector=_protector(request))
        except AiUrlError as exc:
            raise _url_http(exc) from None
        except Exception:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "invalid_body") from None
        if not endpoint.model:
            # Address present, model empty: list models so the UI can pick one (never not_configured).
            started = time.monotonic()
            try:
                entries = await list_models(request.app.state.http, endpoint)
            except AssistError as exc:
                return AiCheckOut(
                    ok=False,
                    code=exc.code,
                    host=urlparse(endpoint.base_url).netloc or None,
                    model=None,
                    http_status=exc.http_status,
                    latency_ms=int((time.monotonic() - started) * 1000),
                    detail=exc.detail,
                    models=[],
                )
            return AiCheckOut(
                ok=True,
                code="choose_model",
                host=urlparse(endpoint.base_url).netloc or None,
                model=None,
                http_status=200,
                latency_ms=int((time.monotonic() - started) * 1000),
                detail=None,
                models=_model_outs(entries),
            )
        result = await check_connection(request.app.state.http, endpoint)
        return _out(result)

    if workspace_id is None:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "workspace_id_required")
    await _require_workspace_owner(db, principal, workspace_id)
    _rate_limit(_last_check, workspace_id)
    endpoint = await resolve_endpoint(db, protector=_protector(request), settings=get_settings())
    result = await check_connection(request.app.state.http, endpoint)
    return _out(result)


@router.put("/settings")
async def put_ai_settings(
    body: AiSaveIn,
    principal: CurrentPrincipal,
    db: Db,
    request: Request,
) -> AiSettingsOut:
    """Save UI AI settings. Instance owner + MFA; password required when storing a key."""
    await _require_instance_owner(db, principal)
    key = (body.api_key or "").strip() or None
    if key is not None:
        if not body.current_password:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "password_required")
        await _verify_account_password(db, principal.user.id, body.current_password)
    await confirm_second_factor(db, request, principal.user.id, body.mfa_code)

    try:
        endpoint = await _endpoint_from_form(body, db=db, protector=_protector(request))
    except AiUrlError as exc:
        raise _url_http(exc) from None
    if not endpoint.model:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "ai_model_required")
    if endpoint.ai_is_cloud and not body.cloud_acknowledged:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "cloud_ack_required")
    if endpoint.ai_is_cloud and not endpoint.api_key and not body.keep_existing_key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "api_key_required")
    if endpoint.ai_is_cloud and body.keep_existing_key and not endpoint.api_key:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "api_key_required")

    # Require a successful check shape: model + configured.
    if not endpoint.ai_configured:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "not_configured")

    protector = _protector(request)
    row = await save_settings(
        db,
        protector=protector,
        provider=endpoint.provider,
        base_url=endpoint.base_url,
        model=endpoint.model,
        api_key=key,
        keep_existing_key=body.keep_existing_key and key is None,
        user_id=principal.user.id,
    )
    host = urlparse(endpoint.base_url).hostname or endpoint.base_url
    audit.record(
        db,
        action="ai.settings_saved",
        entity="ai_settings",
        entity_id=1,
        actor_id=principal.user.id,
        now=utcnow(),
        ip_address=client_ip(request),
        changes={"provider": endpoint.provider, "host": host, "model": endpoint.model},
    )
    await db.commit()
    await db.refresh(row)
    env = endpoint_from_env(get_settings())
    view = public_settings_view(row, env)
    missing = await unowned_workspace_names(db, principal.user.id)
    return AiSettingsOut(
        **view,
        can_edit=True,
        instance_owner=True,
        unowned_workspaces=missing,
    )


@router.post("/settings/reset")
async def reset_ai_settings(
    body: AiResetIn,
    principal: CurrentPrincipal,
    db: Db,
    request: Request,
) -> AiSettingsOut:
    await _require_instance_owner(db, principal)
    await _verify_account_password(db, principal.user.id, body.current_password)
    await confirm_second_factor(db, request, principal.user.id, body.mfa_code)
    await reset_settings(db)
    audit.record(
        db,
        action="ai.settings_reset",
        entity="ai_settings",
        entity_id=1,
        actor_id=principal.user.id,
        now=utcnow(),
        ip_address=client_ip(request),
    )
    await db.commit()
    env = endpoint_from_env(get_settings())
    view = public_settings_view(None, env)
    missing = await unowned_workspace_names(db, principal.user.id)
    return AiSettingsOut(
        **view,
        can_edit=True,
        instance_owner=True,
        unowned_workspaces=missing,
    )


@router.post("/settings/remove-key")
async def remove_ai_key(
    body: AiRemoveKeyIn,
    principal: CurrentPrincipal,
    db: Db,
    request: Request,
) -> AiSettingsOut:
    await _require_instance_owner(db, principal)
    await _verify_account_password(db, principal.user.id, body.current_password)
    await confirm_second_factor(db, request, principal.user.id, body.mfa_code)
    row = await remove_key(db, user_id=principal.user.id)
    audit.record(
        db,
        action="ai.key_removed",
        entity="ai_settings",
        entity_id=1,
        actor_id=principal.user.id,
        now=utcnow(),
        ip_address=client_ip(request),
    )
    await db.commit()
    if row is not None:
        await db.refresh(row)
    env = endpoint_from_env(get_settings())
    view = public_settings_view(row, env)
    missing = await unowned_workspace_names(db, principal.user.id)
    return AiSettingsOut(
        **view,
        can_edit=True,
        instance_owner=True,
        unowned_workspaces=missing,
    )
