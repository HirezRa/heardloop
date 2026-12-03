"""AI connection check for workspace owners (Prompt 50 / #112)."""

from __future__ import annotations

import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select

from heardloop.ai_assist import ConnectionCheck, check_connection
from heardloop.api.deps import CurrentPrincipal, Db, require_client_header
from heardloop.api.schemas import Strict
from heardloop.auth.permissions import Permission, has_permission
from heardloop.config import get_settings
from heardloop.models import Membership

router = APIRouter(prefix="/api/v1/ai", tags=["ai"], dependencies=[Depends(require_client_header)])

CHECK_INTERVAL_SEC = 10.0
_last_check: dict[uuid.UUID, float] = {}
WorkspaceIdQuery = Annotated[uuid.UUID, Query(description="Workspace that authorises this check")]


class AiCheckOut(Strict):
    ok: bool
    code: str | None = None
    host: str | None = None
    model: str | None = None
    http_status: int | None = None
    latency_ms: int | None = None
    detail: str | None = None


def _rate_limit(workspace_id: uuid.UUID) -> None:
    now = time.monotonic()
    previous = _last_check.get(workspace_id)
    if previous is not None and (now - previous) < CHECK_INTERVAL_SEC:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "too_many_requests")
    _last_check[workspace_id] = now


def _out(result: ConnectionCheck) -> AiCheckOut:
    return AiCheckOut(
        ok=result.ok,
        code=result.code,
        host=result.host,
        model=result.model,
        http_status=result.http_status,
        latency_ms=result.latency_ms,
        detail=result.detail,
    )


async def _require_owner(db: Db, principal: CurrentPrincipal, workspace_id: uuid.UUID) -> None:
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


@router.api_route("/check", methods=["GET", "POST"])
async def ai_check(
    request: Request,
    principal: CurrentPrincipal,
    db: Db,
    workspace_id: WorkspaceIdQuery,
) -> AiCheckOut:
    """Owner only: probe the configured AI server. At most once per 10 seconds per workspace."""
    await _require_owner(db, principal, workspace_id)
    _rate_limit(workspace_id)
    settings = get_settings()
    result = await check_connection(request.app.state.http, settings)
    return _out(result)
