"""Instance-wide encrypted backup download and "back up now" (Prompt 48 Issue B).

Only a user who owns every workspace may start these actions. Both require the account password
and a second factor (same lockout counters as sign-in / audit purge).
"""

from __future__ import annotations

import asyncio
import logging
import secrets
import uuid
from datetime import UTC, datetime

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Request, status
from fastapi.responses import FileResponse
from pydantic import Field, model_validator
from sqlalchemy import select

from heardloop import audit
from heardloop.api.deps import CurrentPrincipal, Db, client_ip, require_client_header
from heardloop.api.routes_mfa import confirm_second_factor
from heardloop.api.schemas import Strict
from heardloop.auth.service import register_failure, revoke_other_sessions
from heardloop.backup_export import (
    ExportJob,
    ExportRegistry,
    alembic_revision,
    build_export_file,
    collect_export_inputs,
    database_size_bytes,
    estimate_needed_bytes,
    free_space,
    libpq_url,
    staging_dir,
    sweep_expired,
    trigger_recently_requested,
    unowned_workspace_names,
    write_run_now_trigger,
)
from heardloop.backup_nightly import NightlyError, list_nightly_sets, pack_nightly_bundle
from heardloop.backup_restore import (
    CONFIRM_WORDS,
    RestoreContext,
    RestoreJob,
    RestoreRegistry,
    persist_state,
    run_restore,
    upload_path,
)
from heardloop.config import get_settings
from heardloop.models import User
from heardloop.security.passwords import verify_password_async
from heardloop.timeutil import utcnow

log = logging.getLogger("heardloop.backup_export")

router = APIRouter(prefix="/api/v1/backup", tags=["backup"], dependencies=[Depends(require_client_header)])


class BackupExportRequest(Strict):
    password: str = Field(min_length=12, max_length=200)
    password_confirm: str = Field(min_length=12, max_length=200)
    mfa_code: str = Field(min_length=6, max_length=32)
    current_password: str = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def _match(self) -> BackupExportRequest:
        if self.password != self.password_confirm:
            raise ValueError("passwords_do_not_match")
        return self


class BackupStepUpRequest(Strict):
    current_password: str = Field(min_length=1, max_length=200)
    mfa_code: str = Field(min_length=6, max_length=32)


class BackupExportCreated(Strict):
    id: uuid.UUID


class BackupExportStatus(Strict):
    status: str
    bytes_done: int = 0
    error: str | None = None
    filename: str | None = None


class BackupRunNowOut(Strict):
    ok: bool = True


class BackupCapabilitiesOut(Strict):
    instance_owner: bool
    recently_requested: bool = False
    unowned_workspaces: list[str] = Field(default_factory=list)


class NightlySetOut(Strict):
    set_name: str
    finished_at: str
    status: str
    encrypted: bool
    db_bytes: int
    media_bytes: int
    error: str | None = None


class NightlySetsOut(Strict):
    sets: list[NightlySetOut]


class NightlyRestoreRequest(Strict):
    current_password: str = Field(min_length=1, max_length=200)
    mfa_code: str = Field(min_length=6, max_length=32)
    confirm: str = Field(min_length=1, max_length=32)
    passphrase: str | None = Field(default=None, max_length=500)


class NightlyRestoreStarted(Strict):
    id: uuid.UUID


def _registry(request: Request) -> ExportRegistry:
    reg = getattr(request.app.state, "backup_exports", None)
    if reg is None:
        reg = ExportRegistry()
        request.app.state.backup_exports = reg
    return reg


async def _require_instance_owner(db: Db, principal: CurrentPrincipal) -> None:
    if principal.user.mfa_enabled_at is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "mfa_required")
    missing = await unowned_workspace_names(db, principal.user.id)
    if missing:
        raise HTTPException(
            status.HTTP_403_FORBIDDEN,
            {"code": "instance_owner_required", "workspaces": missing},
        )


async def _verify_account_password(db: Db, user_id: object, password: str) -> User:
    now = utcnow()
    user = (await db.execute(select(User).where(User.id == user_id).with_for_update())).scalar_one()
    if user.locked_until is not None and user.locked_until > now:
        raise HTTPException(status.HTTP_423_LOCKED, "account_locked")
    matches, _ = await verify_password_async(user.password_hash, password)
    if not matches:
        register_failure(user, now)
        if user.locked_until is not None:
            await revoke_other_sessions(db, user.id, keep=None)
        await db.commit()
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "invalid_password")
    user.failed_login_count = 0
    user.locked_until = None
    return user


@router.get("/capabilities")
async def capabilities(principal: CurrentPrincipal, db: Db) -> BackupCapabilitiesOut:
    settings = get_settings()
    missing = await unowned_workspace_names(db, principal.user.id)
    return BackupCapabilitiesOut(
        instance_owner=not missing,
        unowned_workspaces=missing,
        recently_requested=await asyncio.to_thread(trigger_recently_requested, settings),
    )


@router.get("/nightly-sets")
async def nightly_sets(principal: CurrentPrincipal, db: Db) -> NightlySetsOut:
    """Instance owner: nightly sets on this machine (manifest fields only; no paths)."""
    await _require_instance_owner(db, principal)
    rows = await asyncio.to_thread(list_nightly_sets, get_settings())
    return NightlySetsOut(
        sets=[
            NightlySetOut(
                set_name=r.set_name,
                finished_at=r.finished_at,
                status=r.status,
                encrypted=r.encrypted,
                db_bytes=r.db_bytes,
                media_bytes=r.media_bytes,
                error=r.error,
            )
            for r in rows
        ]
    )


def _restore_registry(request: Request) -> RestoreRegistry:
    reg = getattr(request.app.state, "backup_restores", None)
    if reg is None:
        reg = RestoreRegistry()
        request.app.state.backup_restores = reg
    return reg


@router.post("/nightly-sets/{set_name}/restore", status_code=status.HTTP_202_ACCEPTED)
async def restore_nightly_set(
    set_name: str,
    body: NightlyRestoreRequest,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
) -> NightlyRestoreStarted:
    """Pack a nightly set into a temporary ``.hlbackup`` and start the existing restore pipeline.

    Passphrase (encrypted sets only) is checked before maintenance or any database change.
    """
    await _require_instance_owner(db, principal)
    user_id = principal.user.id
    if body.confirm.strip() not in CONFIRM_WORDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "confirmation_required")
    await _verify_account_password(db, user_id, body.current_password)
    await confirm_second_factor(db, request, user_id, body.mfa_code)

    settings = get_settings()
    reg = _restore_registry(request)
    async with reg.lock:
        if reg.busy:
            raise HTTPException(status.HTTP_409_CONFLICT, "restore_busy")

        restore_id = uuid.uuid4()
        dest = upload_path(settings, restore_id)
        bundle_password = secrets.token_urlsafe(32)
        revision = await alembic_revision(db)
        db_bytes = await database_size_bytes(db)
        _counts, _alembic, media_bytes = await collect_export_inputs(db, settings)
        await db.rollback()  # packing can take a while; do not hold the connection

        staging = staging_dir(settings)
        if free_space(staging) < estimate_needed_bytes(db_bytes, media_bytes) + 64 * 1024 * 1024:
            raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "not_enough_space")

        try:
            summary = await asyncio.to_thread(
                pack_nightly_bundle,
                settings=settings,
                set_name=set_name,
                passphrase=body.passphrase,
                dest=dest,
                bundle_password=bundle_password,
                token_key_b64=settings.token_key.get_secret_value(),
                alembic_revision=revision,
            )
        except NightlyError as exc:
            dest.unlink(missing_ok=True)
            raise HTTPException(
                status.HTTP_400_BAD_REQUEST
                if exc.code in {"bad_passphrase", "passphrase_required"}
                else status.HTTP_404_NOT_FOUND
                if exc.code == "not_found"
                else status.HTTP_503_SERVICE_UNAVAILABLE
                if exc.code == "restore_unavailable"
                else status.HTTP_422_UNPROCESSABLE_CONTENT,
                exc.code,
            ) from None

        incoming_media = int(int(summary["media_bytes"]) * 1.1) + 1024 * 1024
        if free_space(settings.media_root) < incoming_media:
            dest.unlink(missing_ok=True)
            raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "not_enough_space")

        audit.record(
            db,
            action="backup.restore_started",
            entity="backup",
            entity_id=restore_id,
            actor_id=user_id,
            now=utcnow(),
            ip_address=client_ip(request),
            changes={"source": "nightly", "set_name": set_name},
        )
        await db.commit()

        job = RestoreJob(
            id=restore_id,
            user_id=user_id,
            path=dest,
            size=dest.stat().st_size,
            status="running",
            step="maintenance",
            verdict="ok",
            summary=summary,  # type: ignore[arg-type]
            key_differs=False,
            bundle_password=bundle_password,
        )
        reg.jobs[restore_id] = job
        persist_state(settings, job)
        ctx = RestoreContext(
            settings=settings,
            job=job,
            password=bundle_password,
            engine=request.app.state.engine,
            factory=request.app.state.session_factory,
            running_key_b64=settings.token_key.get_secret_value(),
            database_url=settings.database_url.get_secret_value(),
            actor_id=user_id,
            ip_address=client_ip(request),
        )
        task = asyncio.create_task(run_restore(ctx))
        reg.tasks.add(task)
        task.add_done_callback(reg.tasks.discard)
    return NightlyRestoreStarted(id=restore_id)


@router.post("/exports", status_code=status.HTTP_202_ACCEPTED)
async def start_export(
    body: BackupExportRequest,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
) -> BackupExportCreated:
    await _require_instance_owner(db, principal)
    await _verify_account_password(db, principal.user.id, body.current_password)
    await confirm_second_factor(db, request, principal.user.id, body.mfa_code)

    settings = get_settings()
    reg = _registry(request)
    sweep_expired(reg, settings)
    if reg.busy or any(j.status == "running" for j in reg.jobs.values()):
        raise HTTPException(status.HTTP_409_CONFLICT, "backup_busy")

    staging = staging_dir(settings)
    staging.mkdir(parents=True, exist_ok=True)
    db_est = await database_size_bytes(db)
    counts, alembic, media_bytes = await collect_export_inputs(db, settings)
    needed = estimate_needed_bytes(db_est, media_bytes)
    if free_space(staging) < needed:
        raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "not_enough_space")

    job_id = uuid.uuid4()
    stamp = datetime.now(UTC).strftime("%Y%m%d-%H%M")
    filename = f"heardloop-backup-{stamp}.hlbackup"
    dest = staging / f"{job_id.hex}-{filename}"
    job = ExportJob(id=job_id, user_id=principal.user.id, path=dest, filename=filename)
    reg.jobs[job_id] = job
    reg.busy = True

    audit.record(
        db,
        action="backup.exported",
        entity="backup",
        entity_id=job_id,
        actor_id=principal.user.id,
        now=utcnow(),
        ip_address=client_ip(request),
    )
    await db.commit()

    password = body.password
    dsn = libpq_url(settings.database_url.get_secret_value())
    token_key = settings.token_key.get_secret_value()

    async def _run() -> None:
        try:

            def progress(n: int) -> None:
                job.bytes_done = n

            await asyncio.to_thread(
                build_export_file,
                settings=settings,
                password=password,
                dsn=dsn,
                token_key_b64=token_key,
                counts=counts,
                alembic=alembic,
                dest=dest,
                on_bytes=progress,
            )
            job.status = "ready"
            job.ready_at = datetime.now(UTC)
        except Exception:
            log.exception("backup export failed")
            job.status = "failed"
            job.error = "export_failed"
            dest.unlink(missing_ok=True)
        finally:
            reg.busy = False

    tasks: set[asyncio.Task[None]] = getattr(request.app.state, "backup_export_tasks", None) or set()
    request.app.state.backup_export_tasks = tasks
    task = asyncio.create_task(_run())
    tasks.add(task)
    task.add_done_callback(tasks.discard)
    return BackupExportCreated(id=job_id)


@router.get("/exports/{export_id}")
async def export_status(
    export_id: uuid.UUID, principal: CurrentPrincipal, request: Request
) -> BackupExportStatus:
    settings = get_settings()
    reg = _registry(request)
    sweep_expired(reg, settings)
    job = reg.get(export_id)
    if job is None or job.user_id != principal.user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return BackupExportStatus(
        status=job.status,
        bytes_done=job.bytes_done,
        error=job.error,
        filename=job.filename if job.status == "ready" else None,
    )


@router.get("/exports/{export_id}/download")
async def export_download(
    export_id: uuid.UUID,
    principal: CurrentPrincipal,
    request: Request,
    background: BackgroundTasks,
) -> FileResponse:
    settings = get_settings()
    reg = _registry(request)
    sweep_expired(reg, settings)
    job = reg.get(export_id)
    if job is None or job.user_id != principal.user.id or job.status != "ready":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    if not job.path.is_file():
        reg.jobs.pop(job.id, None)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")

    path = job.path
    filename = job.filename

    def _cleanup() -> None:
        path.unlink(missing_ok=True)
        reg.jobs.pop(export_id, None)

    background.add_task(_cleanup)
    return FileResponse(
        path,
        filename=filename,
        media_type="application/octet-stream",
        headers={"Cache-Control": "no-store"},
    )


@router.post("/run-now")
async def run_now(
    body: BackupStepUpRequest,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
) -> BackupRunNowOut:
    await _require_instance_owner(db, principal)
    # Rate limit before password/MFA so a cooldown does not burn a TOTP or lockout count.
    settings = get_settings()
    if await asyncio.to_thread(trigger_recently_requested, settings):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "backup_recently_requested")
    await _verify_account_password(db, principal.user.id, body.current_password)
    await confirm_second_factor(db, request, principal.user.id, body.mfa_code)

    await asyncio.to_thread(write_run_now_trigger, settings)
    audit.record(
        db,
        action="backup.run_requested",
        entity="backup",
        entity_id=None,
        actor_id=principal.user.id,
        now=utcnow(),
        ip_address=client_ip(request),
    )
    await db.commit()
    return BackupRunNowOut()
