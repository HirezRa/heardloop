"""Restore the whole instance from an encrypted ``.hlbackup`` upload (Prompt 48 Issue C).

Flow: ``POST /restores`` (raw body, streamed to staging) -> ``POST /{id}/inspect`` (password, verifies the
whole file, returns a summary and a verdict) -> ``POST /{id}/start`` (account password + two-step code +
typed confirmation) -> poll ``GET /{id}/status``. The status route needs no session: a restore deletes every
session, and the id is an unguessable UUID that unlocks nothing but ``{step, status, error}``.
"""

from __future__ import annotations

import asyncio
import errno
import logging
import uuid
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import Field

from heardloop import audit
from heardloop import backup_bundle as bb
from heardloop.api.deps import CurrentPrincipal, Db, client_ip, require_client_header
from heardloop.api.routes_backup import _require_instance_owner, _verify_account_password
from heardloop.api.routes_mfa import confirm_second_factor
from heardloop.api.schemas import Strict
from heardloop.backup_export import (
    collect_export_inputs,
    database_size_bytes,
    estimate_needed_bytes,
    free_space,
    staging_dir,
)
from heardloop.backup_restore import (
    CONFIRM_WORDS,
    RestoreContext,
    RestoreJob,
    RestoreRegistry,
    UploadWriter,
    inspect_bundle,
    persist_state,
    run_restore,
    state_path,
    sweep_uploads,
    upload_path,
    verify_password,
)
from heardloop.backup_restore import load_state as load_restore_state
from heardloop.config import get_settings
from heardloop.timeutil import utcnow

log = logging.getLogger("heardloop.backup_restore")

router = APIRouter(
    prefix="/api/v1/backup/restores", tags=["backup"], dependencies=[Depends(require_client_header)]
)

_MIB = 1024 * 1024
_MIN_BUNDLE_BYTES = 64  # magic + header + one tagged chunk is far larger; this only rejects empty bodies


class RestoreUploaded(Strict):
    id: uuid.UUID
    size_bytes: int


class RestoreInspectRequest(Strict):
    password: str = Field(min_length=1, max_length=200)


class RestoreInspectOut(Strict):
    verdict: str  # ok | too_new | bad_password | damaged
    summary: dict[str, Any] | None = None
    key_differs: bool = False
    required_version: str | None = None


class RestoreStartRequest(Strict):
    password: str = Field(min_length=1, max_length=200)
    current_password: str = Field(min_length=1, max_length=200)
    mfa_code: str = Field(min_length=6, max_length=32)
    confirm: str = Field(min_length=1, max_length=32)


class RestoreStarted(Strict):
    id: uuid.UUID


class RestoreStatusOut(Strict):
    step: str
    status: str
    error: str | None = None


def _registry(request: Request) -> RestoreRegistry:
    reg = getattr(request.app.state, "backup_restores", None)
    if reg is None:
        reg = RestoreRegistry()
        request.app.state.backup_restores = reg
    return reg


def _own_job(reg: RestoreRegistry, restore_id: uuid.UUID, user_id: uuid.UUID) -> RestoreJob:
    job = reg.get(restore_id)
    if job is None or job.user_id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return job


@router.post("", status_code=status.HTTP_201_CREATED)
async def upload(request: Request, principal: CurrentPrincipal, db: Db) -> RestoreUploaded:
    """Raw body (the ``.hlbackup`` file) streamed to staging. No step-up: nothing changes until start."""
    await _require_instance_owner(db, principal)
    user_id = principal.user.id
    await db.rollback()  # release the connection: the upload below can take minutes

    settings = get_settings()
    reg = _registry(request)
    sweep_uploads(reg, settings)
    if reg.busy:
        raise HTTPException(status.HTTP_409_CONFLICT, "restore_busy")
    cap = settings.backup_upload_max_mb * _MIB
    staging = staging_dir(settings)
    declared = request.headers.get("content-length")
    if declared and declared.isdigit():
        size = int(declared)
        if size > cap:
            raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large")
        if free_space(staging) < size + 64 * _MIB:
            raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "not_enough_space")

    for old in [
        j for j in reg.jobs.values() if j.user_id == user_id and j.status in ("uploaded", "inspected")
    ]:
        old.path.unlink(missing_ok=True)
        reg.jobs.pop(old.id, None)

    restore_id = uuid.uuid4()
    dest = upload_path(settings, restore_id)
    writer = UploadWriter(dest)
    try:
        async for chunk in request.stream():
            await asyncio.to_thread(writer.write, chunk)
            if writer.size > cap:
                raise HTTPException(status.HTTP_413_CONTENT_TOO_LARGE, "file_too_large")
        if writer.size < _MIN_BUNDLE_BYTES or not writer.has_magic():
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "not_a_backup")
        writer.finish()
    except OSError as exc:
        writer.abort()
        if exc.errno == errno.ENOSPC:
            raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "not_enough_space") from None
        raise
    except BaseException:
        writer.abort()
        raise
    job = RestoreJob(id=restore_id, user_id=user_id, path=dest, size=writer.size)
    reg.jobs[restore_id] = job
    return RestoreUploaded(id=restore_id, size_bytes=writer.size)


@router.post("/{restore_id}/inspect")
async def inspect(
    restore_id: uuid.UUID,
    body: RestoreInspectRequest,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
) -> RestoreInspectOut:
    await _require_instance_owner(db, principal)
    user_id = principal.user.id
    await db.rollback()  # decrypting a large file takes a while
    reg = _registry(request)
    job = _own_job(reg, restore_id, user_id)
    if job.status in ("running", "done"):
        raise HTTPException(status.HTTP_409_CONFLICT, "restore_busy")
    if not job.path.is_file():
        reg.jobs.pop(job.id, None)
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")

    settings = get_settings()
    try:
        result = await asyncio.to_thread(
            inspect_bundle,
            job.path,
            body.password,
            settings=settings,
            running_key_b64=settings.token_key.get_secret_value(),
        )
    except RuntimeError:
        log.exception("pg_restore is not available")
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "restore_unavailable") from None

    job.verdict = result.verdict
    job.summary = result.summary if result.verdict == "ok" else None
    job.key_differs = result.key_differs
    job.status = "inspected" if result.verdict == "ok" else "uploaded"
    required = result.summary["app_version"] if result.verdict == "too_new" and result.summary else None
    return RestoreInspectOut(
        verdict=result.verdict,
        summary=result.summary,
        key_differs=result.key_differs,
        required_version=required,
    )


@router.post("/{restore_id}/start", status_code=status.HTTP_202_ACCEPTED)
async def start(
    restore_id: uuid.UUID,
    body: RestoreStartRequest,
    principal: CurrentPrincipal,
    request: Request,
    db: Db,
) -> RestoreStarted:
    await _require_instance_owner(db, principal)
    user_id = principal.user.id
    reg = _registry(request)
    job = _own_job(reg, restore_id, user_id)
    if job.status != "inspected" or job.verdict != "ok":
        raise HTTPException(status.HTTP_409_CONFLICT, "not_inspected")
    if body.confirm.strip() not in CONFIRM_WORDS:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "confirmation_required")

    await _verify_account_password(db, user_id, body.current_password)
    await confirm_second_factor(db, request, user_id, body.mfa_code)

    settings = get_settings()
    async with reg.lock:
        if reg.busy:
            raise HTTPException(status.HTTP_409_CONFLICT, "restore_busy")
        if not job.path.is_file():
            reg.jobs.pop(job.id, None)
            raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
        try:
            await asyncio.to_thread(verify_password, job.path, body.password)
        except bb.WrongPasswordError:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "bad_password") from None
        except (bb.BundleError, OSError):
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "damaged") from None

        # Room for the safety copy (staging) and for the unpacked media next to the live media (media volume).
        db_bytes = await database_size_bytes(db)
        _counts, _alembic, media_bytes = await collect_export_inputs(db, settings)
        incoming_media = int((job.summary or {}).get("media_bytes", 0) * 1.1) + _MIB
        if free_space(staging_dir(settings)) < estimate_needed_bytes(db_bytes, media_bytes) or (
            free_space(settings.media_root) < incoming_media
        ):
            raise HTTPException(status.HTTP_507_INSUFFICIENT_STORAGE, "not_enough_space")

        audit.record(
            db,
            action="backup.restore_started",
            entity="backup",
            entity_id=job.id,
            actor_id=user_id,
            now=utcnow(),
            ip_address=client_ip(request),
        )
        await db.commit()

        job.status = "running"
        job.step = "maintenance"
        job.error = None
        persist_state(settings, job)
        ctx = RestoreContext(
            settings=settings,
            job=job,
            password=body.password,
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
    return RestoreStarted(id=job.id)


@router.get("/{restore_id}/status")
async def restore_status(restore_id: uuid.UUID, request: Request) -> RestoreStatusOut:
    """No session needed (see the module docstring). Returns only step, status and a short error code."""
    job = _registry(request).get(restore_id)
    if job is not None:
        return RestoreStatusOut(**job.public())
    state = load_restore_state(get_settings(), restore_id)
    if state is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "not_found")
    return RestoreStatusOut(**state)


@router.delete("/{restore_id}", status_code=status.HTTP_204_NO_CONTENT)
async def discard(restore_id: uuid.UUID, principal: CurrentPrincipal, request: Request, db: Db) -> Response:
    """Drop an uploaded file that was not started."""
    await _require_instance_owner(db, principal)
    reg = _registry(request)
    job = _own_job(reg, restore_id, principal.user.id)
    if job.status in ("running", "done"):
        raise HTTPException(status.HTTP_409_CONFLICT, "restore_busy")
    job.path.unlink(missing_ok=True)
    state_path(get_settings(), job.id).unlink(missing_ok=True)
    reg.jobs.pop(job.id, None)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
