"""HTTP API. Run: uvicorn heardloop.api.main:app"""

import asyncio
import contextlib
import logging
import re
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy import text

from heardloop.ai_assist import run_startup_check
from heardloop.ai_runtime import resolve_endpoint
from heardloop.api import (
    routes_ai,
    routes_audiences,
    routes_auth,
    routes_backup,
    routes_backup_restore,
    routes_calendar,
    routes_campaigns,
    routes_hooks,
    routes_linkedin,
    routes_media,
    routes_metrics,
    routes_mfa,
    routes_notifications,
    routes_posts,
    routes_settings,
    routes_settings_transfer,
    routes_templates,
    routes_version,
    routes_voice_profile,
    routes_workspaces,
)
from heardloop.backup_export import ExportRegistry, sweep_expired
from heardloop.backup_restore import RestoreRegistry, maintenance_active, recover_interrupted, sweep_uploads
from heardloop.config import get_settings
from heardloop.db import create_engine, create_session_factory
from heardloop.delivery import refresh_blocked_service_ips
from heardloop.keycheck import ensure_token_key
from heardloop.logging_setup import configure_logging
from heardloop.safehttp import guarded_client
from heardloop.security.crypto import TokenProtector
from heardloop.version import app_version

log = logging.getLogger("heardloop.api")

_SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Cache-Control": "no-store",
    # JSON only: nothing here may load or embed anything. Media and CSV routes may set their own values.
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
}
_RESTORE_STATUS = re.compile(r"/api/v1/backup/restores/[0-9a-fA-F-]{36}/status")
_DOCS_PATHS = ("/api/docs", "/api/openapi.json")  # Swagger UI (development only) needs its own scripts


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncIterator[None]:
    settings = get_settings()
    configure_logging(settings.log_level)
    engine = create_engine(settings)
    app.state.engine = engine
    app.state.session_factory = create_session_factory(engine)
    await ensure_token_key(app.state.session_factory, settings.token_key.get_secret_value())
    app.state.token_protector = TokenProtector(settings.token_key.get_secret_value())
    app.state.backup_exports = ExportRegistry()
    sweep_expired(app.state.backup_exports, settings)
    app.state.backup_restores = RestoreRegistry()
    sweep_uploads(app.state.backup_restores, settings)
    recover_interrupted(app.state.backup_restores, settings)  # a MAINTENANCE flag left by a dead restore
    app.state.http = httpx.AsyncClient(follow_redirects=False)  # LinkedIn, GitHub, the owner's AI server
    app.state.preview_http = guarded_client(allow_private=False)  # user URLs: pinned, vetted IPs only
    await refresh_blocked_service_ips()
    log.info("API started", extra={"environment": settings.environment})
    for warning in settings.config_warnings():
        log.warning("Unsafe setting for a server", extra={"warning": warning})

    # AI connection check must not delay readiness; failures are logged only.
    async def _startup_ai_check() -> None:
        try:
            async with app.state.session_factory() as db:
                endpoint = await resolve_endpoint(db, protector=app.state.token_protector, settings=settings)
            await run_startup_check(app.state.http, endpoint)
        except Exception:
            log.exception("ai.check failed")

    ai_check_task = asyncio.create_task(_startup_ai_check())
    yield
    ai_check_task.cancel()
    with contextlib.suppress(asyncio.CancelledError, Exception):
        await ai_check_task
    await app.state.http.aclose()
    await app.state.preview_http.aclose()
    await engine.dispose()


def create_app() -> FastAPI:
    settings = get_settings()
    docs = settings.is_development
    app = FastAPI(
        title="Heardloop",
        version=app_version(),
        lifespan=lifespan,
        docs_url="/api/docs" if docs else None,
        redoc_url=None,
        openapi_url="/api/openapi.json" if docs else None,
    )

    @app.middleware("http")
    async def maintenance_gate(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        """While a restore runs (MAINTENANCE flag on staging) only health and the restore status answer."""
        if maintenance_active(settings) and not (
            request.method == "GET"
            and (request.url.path == "/api/v1/health" or _RESTORE_STATUS.fullmatch(request.url.path))
        ):
            return JSONResponse({"detail": "maintenance"}, status_code=503, headers={"Retry-After": "30"})
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        response = await call_next(request)
        docs_page = settings.is_development and request.url.path.startswith(_DOCS_PATHS)
        for name, value in _SECURITY_HEADERS.items():
            if docs_page and name == "Content-Security-Policy":
                continue
            response.headers.setdefault(name, value)
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        """Never echo the submitted values (a mistyped password must not come back in the response)."""
        detail = [
            {
                "loc": list(err.get("loc", ())),
                "msg": str(err.get("msg", "")),
                "type": str(err.get("type", "")),
            }
            for err in exc.errors()
        ]
        return JSONResponse({"detail": detail}, status_code=422)

    @app.get("/api/v1/health")
    async def health(request: Request) -> JSONResponse:
        try:
            async with request.app.state.engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
        except Exception:
            log.exception("Health check: database unreachable")
            return JSONResponse({"status": "unhealthy", "database": "down"}, status_code=503)
        return JSONResponse({"status": "healthy", "database": "up"})

    @app.get("/api/v1/meta")
    async def meta() -> dict[str, str | None]:
        """Public: the web app reads `ui_language` before sign-in to pick language and text direction.

        No version here: anonymous callers do not learn it (signed-in users get it from `/version`).
        """
        return {
            "name": "Heardloop",
            "environment": settings.environment if settings.is_development else None,
            "ui_language": settings.ui_language,
            # Shown before sign-in too (footer of the sign-in page); empty = the repository templates.
            "privacy_url": settings.privacy_url or None,
            "accessibility_url": settings.accessibility_url or None,
        }

    app.include_router(routes_auth.router)
    app.include_router(routes_mfa.router)
    app.include_router(routes_workspaces.router)
    app.include_router(routes_settings.router)
    app.include_router(routes_settings_transfer.router)
    app.include_router(routes_voice_profile.router)
    app.include_router(routes_hooks.router)
    app.include_router(routes_backup.router)
    app.include_router(routes_backup_restore.router)
    app.include_router(routes_ai.router)
    app.include_router(routes_linkedin.router)
    app.include_router(routes_posts.router)
    app.include_router(routes_templates.router)
    app.include_router(routes_templates.posts_router)
    app.include_router(routes_media.router)
    app.include_router(routes_campaigns.router)
    app.include_router(routes_audiences.router)
    app.include_router(routes_calendar.router)
    app.include_router(routes_notifications.router)
    app.include_router(routes_metrics.router)
    app.include_router(routes_version.router)
    return app


app = create_app()
