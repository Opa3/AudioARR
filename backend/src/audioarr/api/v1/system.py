"""System information, health checks, jobs, logs, backups and restore (AP-086, AP-122), move
packages, uploads and restart (AP-230 to AP-234)."""

import asyncio
import logging
import shutil
import time
from collections.abc import Iterator
from datetime import datetime
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi import status as http_status
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from audioarr import __version__, restart
from audioarr.api import backup_upload
from audioarr.api.deps import CurrentUserDep, JobsDep, SessionDep, SettingsDep
from audioarr.backup import (
    BackupError,
    BackupInfo,
    BackupKind,
    cancel_restore,
    create_backup,
    delete_backup,
    find_backup,
    list_backups,
    pending_restore,
    schedule_restore,
)
from audioarr.backup_package import PasswordError, full_backup, package_name, sealer
from audioarr.core.auth import AuthMethod
from audioarr.core.history import record
from audioarr.core.system import CheckStatus, HealthChecks, ServiceReader, SetupChecker, SetupReport
from audioarr.core.updates import (
    SERVICE,
    InstallerBusyError,
    InstallerUnavailableError,
    InstallJobState,
    InstallState,
    InstallStep,
    Release,
    UpdateChecker,
    UpdateInstaller,
    UpdateStatus,
    image_name,
)
from audioarr.db.base import utcnow
from audioarr.db.models import Job, JobSchedule, JobStatus
from audioarr.jobs.queue import ACTIVE_STATUSES
from audioarr.jobs.registry import JobRegistry, RecurringJob
from audioarr.logbuffer import LogBuffer

router = APIRouter()


class RestoreOut(BaseModel):
    backup: str
    safety_backup: str | None
    """Backup of the state before, to go back."""
    error: str | None
    """Why the restore failed; AudioARR then started with the state it had."""
    at: datetime


class SystemStatus(BaseModel):
    version: str
    db_revision: str
    uptime_seconds: int
    ffmpeg_available: bool
    ffprobe_available: bool
    pending_restore: str | None
    """Backup that is restored at the next start."""
    can_restart: bool = False
    """AudioARR can restart itself (``POST /system/restart``)."""
    restored: RestoreOut | None = None
    """A planned restore ran at this start (or failed): the notice after a move (AP-234)."""


@router.get("/status")
async def status(request: Request) -> SystemStatus:
    state = request.app.state
    outcome = getattr(state, "restore_outcome", None)
    restored = (
        RestoreOut(
            backup=outcome.backup,
            safety_backup=outcome.safety_backup.name if outcome.safety_backup else None,
            error=outcome.error,
            at=state.restored_at,
        )
        if outcome is not None
        else None
    )
    return SystemStatus(
        version=__version__,
        db_revision=state.db_revision,
        uptime_seconds=int(time.monotonic() - state.started_at),
        ffmpeg_available=shutil.which("ffmpeg") is not None,
        ffprobe_available=shutil.which("ffprobe") is not None,
        pending_restore=pending_restore(state.settings),
        can_restart=restart.available(),
        restored=restored,
    )


class RestartOut(BaseModel):
    restarting: bool = True


@router.post("/restart", status_code=http_status.HTTP_202_ACCEPTED)
async def restart_now(session: SessionDep, user: CurrentUserDep) -> RestartOut:
    """Stop and start AudioARR again, in the same container (AP-232). A planned restore runs
    at that start. 409 if this process cannot restart itself (not started with
    ``audioarr serve``): then restart the container."""
    if not restart.available():
        raise HTTPException(
            http_status.HTTP_409_CONFLICT,
            "AudioARR kann sich hier nicht selbst neu starten; bitte den Container neu starten",
        )
    record(session, "system.restart", f"Neustart durch {user.name}", actor=f"user:{user.name}")
    await session.commit()
    restart.request()
    return RestartOut()


class BackupOut(BaseModel):
    name: str
    kind: BackupKind
    """``full``: database and key (contains the tokens). ``database``: copy taken before a
    migration, without the key."""
    label: str
    size: int
    created_at: datetime
    version: str | None
    revision: str | None
    has_key: bool


class RestorePlanned(BaseModel):
    backup: str
    restart_required: bool = True
    """The backup is restored when AudioARR starts the next time."""
    restarting: bool = False
    """AudioARR restarts now (``restart=true``)."""


class PackageRequest(BaseModel):
    password: str = Field(max_length=1024)
    """Encrypts the package; at least 10 characters. AudioARR does not keep it."""
    backup: str | None = Field(default=None, max_length=200)
    """Pack this full backup. Without: a new backup now (label ``export``)."""


def _out(backup: BackupInfo) -> BackupOut:
    return BackupOut(
        name=backup.name,
        kind=backup.kind,
        label=backup.label,
        size=backup.size,
        created_at=backup.created_at,
        version=backup.version,
        revision=backup.revision,
        has_key=backup.has_key,
    )


def _not_found(exc: BackupError) -> HTTPException:
    return HTTPException(http_status.HTTP_404_NOT_FOUND, str(exc))


@router.get("/backups")
async def backups(settings: SettingsDep) -> list[BackupOut]:
    """Backups in ``/config/backups``, newest first."""
    return [_out(backup) for backup in await asyncio.to_thread(list_backups, settings)]


@router.post("/backups", status_code=http_status.HTTP_201_CREATED)
async def backup_now(settings: SettingsDep, session: SessionDep, user: CurrentUserDep) -> BackupOut:
    """Full backup now (database and key)."""
    backup = await asyncio.to_thread(create_backup, settings, label="manual")
    record(
        session,
        "system.backup",
        f"Sicherung angelegt: {backup.name}",
        actor=f"user:{user.name}",
        data={"backup": backup.name},
    )
    await session.commit()
    return _out(backup)


@router.get("/backups/{name}", response_class=FileResponse)
async def download_backup(name: str, settings: SettingsDep) -> FileResponse:
    """The file itself. A full backup contains the key, so it decrypts the stored tokens."""
    try:
        path = find_backup(settings, name)
    except BackupError as exc:
        raise _not_found(exc) from exc
    return FileResponse(path, media_type="application/octet-stream", filename=path.name)


@router.post(
    "/backups/package",
    response_class=StreamingResponse,
    responses={200: {"content": {"application/octet-stream": {}}}},
)
async def download_package(
    body: PackageRequest, settings: SettingsDep, session: SessionDep, user: CurrentUserDep
) -> StreamingResponse:
    """Move package (AP-230): a full backup encrypted with ``password``, as a download.

    The package is encrypted while it is sent and never stored. 422 for a password that is too
    short, 404 for an unknown ``backup``, 409 for one that is no full backup.
    """
    try:
        seal = await asyncio.to_thread(sealer, body.password)
    except PasswordError as exc:
        raise HTTPException(http_status.HTTP_422_UNPROCESSABLE_CONTENT, str(exc)) from exc
    if body.backup:
        try:
            find_backup(settings, body.backup)
        except BackupError as exc:
            raise _not_found(exc) from exc
        try:
            backup = await asyncio.to_thread(full_backup, settings, body.backup)
        except BackupError as exc:
            raise HTTPException(http_status.HTTP_409_CONFLICT, str(exc)) from exc
    else:
        backup = await asyncio.to_thread(create_backup, settings, label="export")
    name = package_name(backup)
    record(
        session,
        "system.package",
        f"Umzugspaket {name} aus {backup.name} heruntergeladen",
        actor=f"user:{user.name}",
        data={"backup": backup.name, "package": name},
    )
    await session.commit()

    def chunks() -> Iterator[bytes]:  # run in a worker thread by Starlette
        with backup.path.open("rb") as source:
            yield from seal.encrypt(source)

    return StreamingResponse(
        chunks(),
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Content-Length": str(seal.size(backup.size)),
            "Cache-Control": "no-store",
        },
    )


@router.post(
    "/backups/upload",
    status_code=http_status.HTTP_201_CREATED,
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {"application/octet-stream": {"schema": {"type": "string"}}},
        }
    },
)
async def upload_backup(
    request: Request, settings: SettingsDep, session: SessionDep, user: CurrentUserDep
) -> BackupOut:
    """Upload a move package or a full backup of another AudioARR (AP-231).

    The file is the request body. Header ``X-Backup-Password``: password of a move package,
    ``X-Backup-Filename``: the file's name for messages, both percent-encoded. The file is
    checked like a restore and kept as backup ``uploaded``; restoring it is a second step.
    422 for a wrong or missing password and a damaged package, 409 for a file this version
    cannot use, 413 above 2 GB.
    """
    backup = await backup_upload.store(request, settings)
    record(
        session,
        "system.backup_uploaded",
        f"Sicherung hochgeladen: {backup.name}",
        actor=f"user:{user.name}",
        data={"backup": backup.name, "version": backup.version},
    )
    await session.commit()
    return _out(backup)


@router.delete("/backups/{name}", status_code=http_status.HTTP_204_NO_CONTENT)
async def remove_backup(name: str, settings: SettingsDep) -> None:
    try:
        await asyncio.to_thread(delete_backup, settings, name)
    except BackupError as exc:
        raise _not_found(exc) from exc


@router.post("/backups/{name}/restore", status_code=http_status.HTTP_202_ACCEPTED)
async def restore_at_next_start(
    name: str,
    settings: SettingsDep,
    session: SessionDep,
    user: CurrentUserDep,
    restart_now: Annotated[bool, Query(alias="restart")] = False,
) -> RestorePlanned:
    """Restore this backup at the next start. ``restart=true`` restarts AudioARR right away
    (AP-232) if it can; otherwise restart the container afterwards.

    409 if this version cannot use the backup (written by a newer version, damaged).
    """
    try:
        find_backup(settings, name)
    except BackupError as exc:
        raise _not_found(exc) from exc
    try:
        backup = await asyncio.to_thread(schedule_restore, settings, name)
    except BackupError as exc:
        raise HTTPException(http_status.HTTP_409_CONFLICT, str(exc)) from exc
    record(
        session,
        "system.restore_planned",
        f"Wiederherstellung von {backup.name} beim nächsten Start geplant",
        actor=f"user:{user.name}",
        data={"backup": backup.name},
    )
    await session.commit()
    restarting = restart_now and restart.request()
    return RestorePlanned(backup=backup.name, restarting=restarting)


@router.delete("/restore", status_code=http_status.HTTP_204_NO_CONTENT)
async def cancel_planned_restore(settings: SettingsDep) -> None:
    """Forget a planned restore. 404 if none is planned."""
    if not cancel_restore(settings):
        raise HTTPException(
            http_status.HTTP_404_NOT_FOUND, "Es ist keine Wiederherstellung geplant"
        )


# --- Health checks, jobs, logs (AP-086, docs/betrieb.md#systemseite) ------------------------


def _health(request: Request) -> HealthChecks:
    health: HealthChecks = request.app.state.health
    return health


def _service_reader(request: Request) -> ServiceReader:
    reader: ServiceReader = request.app.state.service_reader
    return reader


def _setup_checker(request: Request) -> SetupChecker:
    checker: SetupChecker = request.app.state.setup_checker
    return checker


def _update_checker(request: Request) -> UpdateChecker:
    checker: UpdateChecker = request.app.state.update_checker
    return checker


def _update_installer(request: Request) -> UpdateInstaller:
    installer: UpdateInstaller = request.app.state.update_installer
    return installer


def _logs(request: Request) -> LogBuffer:
    logs: LogBuffer = request.app.state.logs
    return logs


HealthDep = Annotated[HealthChecks, Depends(_health)]
ServiceReaderDep = Annotated[ServiceReader, Depends(_service_reader)]
SetupCheckerDep = Annotated[SetupChecker, Depends(_setup_checker)]
UpdateCheckerDep = Annotated[UpdateChecker, Depends(_update_checker)]
UpdateInstallerDep = Annotated[UpdateInstaller, Depends(_update_installer)]
LogsDep = Annotated[LogBuffer, Depends(_logs)]


class CheckOut(BaseModel):
    name: str
    """``database``, ``tools``, ``disk_config``, ``disk_library``, ``prowlarr``,
    ``qbittorrent``, ``audiobookshelf``, ``jobs``, ``imports``, ``downloads``,
    ``notifications`` or ``backups``."""
    status: CheckStatus
    message: str
    link: str | None
    """Page of the web UI where the cause can be fixed."""
    version: str | None = None
    """Services only: what the service says its version is."""
    checked_at: datetime | None = None
    """Services only: when the check asked the service. ``None``: not asked (not set up)."""


class HealthOut(BaseModel):
    status: CheckStatus
    """The worst result: ``ok``, ``warning`` or ``error``."""
    checked_at: datetime
    checks: list[CheckOut]


@router.get("/health")
async def health_checks(health: HealthDep, refresh: bool = False) -> HealthOut:
    """Run the health checks. Results are shared for 30 seconds; ``refresh`` checks now."""
    report = await health.report(force=refresh)
    return HealthOut(
        status=report.status,
        checked_at=report.checked_at,
        checks=[
            CheckOut(
                name=check.name,
                status=check.status,
                message=check.message,
                link=check.link,
                version=check.version,
                checked_at=check.checked_at,
            )
            for check in report.checks
        ],
    )


class ServiceMessageOut(BaseModel):
    level: Literal["notice", "warning", "error"]
    message: str
    """The service's own sentence."""
    wiki_url: str | None
    """Where the service explains it."""
    at: datetime | None
    """When the service noted it, if it says."""


class ServiceReportOut(BaseModel):
    kind: Literal["prowlarr", "sabnzbd", "qbittorrent"]
    name: str
    link: str | None
    """The service's own page."""
    error: str | None
    """Why the service could not be asked; then ``messages`` is empty."""
    messages: list[ServiceMessageOut]
    """Worst first, then newest first. Empty: the service has nothing to report."""


class ServiceReportsOut(BaseModel):
    read_at: datetime
    services: list[ServiceReportOut]
    """Only the services that are set up."""


@router.get("/service-reports")
async def service_reports(reader: ServiceReaderDep, refresh: bool = False) -> ServiceReportsOut:
    """What Prowlarr, SABnzbd and qBittorrent report about themselves (their health check,
    warnings and network state). Shared for ten minutes; ``refresh`` asks the services now."""
    found = await reader.round(force=refresh)
    return ServiceReportsOut(
        read_at=found.read_at,
        services=[
            ServiceReportOut(
                kind=report.kind,
                name=report.name,
                link=report.link,
                error=report.error,
                messages=[
                    ServiceMessageOut(
                        level=message.level,
                        message=message.message,
                        wiki_url=message.wiki_url,
                        at=message.at,
                    )
                    for message in report.messages
                ],
            )
            for report in found.services
        ],
    )


class FindingOut(BaseModel):
    id: str
    """Stable: ``connection.prowlarr``, ``category.qbittorrent.moved``, ``path.library``, ..."""
    area: Literal["connections", "categories", "paths"]
    subject: str
    """What the line is about."""
    status: CheckStatus
    message: str
    """German sentence, shown as it is."""
    hint: str | None
    """What to do about it."""
    link: str | None
    """Page of the web UI where it can be fixed."""
    examples: list[str]
    """Names of some of the downloads or folders concerned."""


class SetupCheckOut(BaseModel):
    status: CheckStatus
    """The worst result: ``ok``, ``warning`` or ``error``."""
    checked_at: datetime
    findings: list[FindingOut]


def _setup_out(report: SetupReport) -> SetupCheckOut:
    return SetupCheckOut(
        status=report.status,
        checked_at=report.checked_at,
        findings=[
            FindingOut(
                id=finding.id,
                area=finding.area.value,
                subject=finding.subject,
                status=finding.status,
                message=finding.message,
                hint=finding.hint,
                link=finding.link,
                examples=list(finding.examples),
            )
            for finding in report.findings
        ],
    )


@router.get("/setup-check")
async def last_setup_check(checker: SetupCheckerDep) -> SetupCheckOut | None:
    """The result of the last set-up check since the start, or ``null``. Asks nobody."""
    report = checker.latest
    return _setup_out(report) if report is not None else None


@router.post("/setup-check")
async def run_setup_check(checker: SetupCheckerDep) -> SetupCheckOut:
    """Check the whole set-up now: connections, categories of the download clients, folders
    (``docs/betrieb.md#einrichtung-prüfen``). Takes up to half a minute. Changes nothing."""
    return _setup_out(await checker.run())


class ReleaseOut(BaseModel):
    version: str
    """``0.14.0``, as the compose file names the tag."""
    name: str
    notes: str
    """The notes of the release, in Markdown. Show them as text, not as HTML."""
    published_at: datetime
    url: str
    """The page of the release on GitHub."""


def _release_out(release: Release) -> ReleaseOut:
    return ReleaseOut(
        version=release.version,
        name=release.name,
        notes=release.body,
        published_at=release.published_at,
        url=release.url,
    )


class UpdateOut(BaseModel):
    status: UpdateStatus
    """``off``: the hint is switched off. ``ok``: GitHub answered. Otherwise why it did not:
    ``needs_token``, ``token_rejected``, ``rate_limited``, ``unreachable`` or ``invalid``."""
    message: str | None
    """What went wrong, in English, as the connection words it."""
    current: str
    """The running version."""
    current_known: bool
    """The running version is a release version. Otherwise nothing is compared."""
    update_available: bool
    latest: ReleaseOut | None
    """The highest release there is, also when it is not newer than the running one."""
    newer: list[ReleaseOut]
    """Releases newer than the running version, the highest first, at most ten."""
    image: str
    """The image without a tag, ``ghcr.io/opa3/audioarr``."""
    compose_line: str | None
    """The line for the compose file that installs the newest release, only if there is one:
    ``image: ghcr.io/opa3/audioarr:0.14.0``."""
    service: str
    """Name of the container in the compose file, for ``yams start <service>``."""
    checked_at: datetime | None


@router.get("/update")
async def update_hint(checker: UpdateCheckerDep, refresh: bool = False) -> UpdateOut:
    """Whether a newer release than the running one exists, with its notes and the compose
    line to install it. Reads GitHub only while the hint is switched on (Einstellungen →
    Verbindungen); the answer is kept for six hours (fifteen minutes after a failure) and
    ``refresh`` asks GitHub now."""
    found = await checker.state(force=refresh)
    image = image_name()
    return UpdateOut(
        status=found.status,
        message=found.message,
        current=found.current,
        current_known=found.current_known,
        update_available=found.update_available,
        latest=_release_out(found.latest) if found.latest else None,
        newer=[_release_out(release) for release in found.newer],
        image=image,
        compose_line=f"image: {image}:{found.newer[0].version}" if found.newer else None,
        service=SERVICE,
        checked_at=found.checked_at,
    )


class InstallJobOut(BaseModel):
    id: str
    """The ``request_id`` of the request it belongs to."""
    old: str
    new: str
    state: InstallJobState
    """``running``, ``done``, ``failed`` (nothing was replaced, the old version ran on),
    ``rolled_back`` (the new version did not run, the old one does again, with its settings) or
    ``broken`` (neither runs)."""
    step: InstallStep
    code: str
    """Why it did not go well: ``crashed``, ``no_space``, ... Empty if it did."""
    detail: str
    """What Docker or the log said. Show it as text."""
    started_at: datetime | None
    finished_at: datetime | None


class InstallOut(BaseModel):
    available: bool
    """``arr`` runs on the server and takes requests (``arr updater on``)."""
    request_id: str | None
    """The request that ``arr`` has not taken yet; with ``POST`` the new one."""
    requested_at: datetime | None
    job: InstallJobOut | None
    """The update under way, else the last one."""


class InstallRequest(BaseModel):
    version: str = Field(max_length=40)
    """One of ``newer`` in ``GET /system/update``."""


def _install_out(state: InstallState) -> InstallOut:
    job = state.job
    return InstallOut(
        available=state.available,
        request_id=state.waiting_id,
        requested_at=state.waiting_since,
        job=InstallJobOut.model_validate(job, from_attributes=True) if job else None,
    )


@router.get("/update/install")
async def update_install_state(installer: UpdateInstallerDep) -> InstallOut:
    """Whether ``arr`` can install a newer release from here, and how far it is with it."""
    return _install_out(await asyncio.to_thread(installer.state))


@router.post("/update/install", status_code=http_status.HTTP_202_ACCEPTED)
async def install_update(
    body: InstallRequest,
    session: SessionDep,
    user: CurrentUserDep,
    checker: UpdateCheckerDep,
    installer: UpdateInstallerDep,
) -> InstallOut:
    """Ask ``arr`` on the server to bring AudioARR to a newer release. It copies the settings
    before and goes back if the new version does not run. Only for admins who are signed in
    themselves, not with the API key. 409 if ``arr`` takes no requests here, is busy, or the
    version is not one of the newer releases."""
    if user.method is AuthMethod.API_KEY:
        raise HTTPException(
            http_status.HTTP_403_FORBIDDEN,
            "Ein Update kann nur ein angemeldeter Admin starten, nicht der API-Key",
        )
    known = await checker.state()
    if body.version not in {release.version for release in known.newer}:
        raise HTTPException(
            http_status.HTTP_409_CONFLICT, "Diese Version ist kein neueres Release von AudioARR"
        )
    before = await asyncio.to_thread(installer.state)
    if before.available and not before.busy:
        # Before arr hears of it: it may stop AudioARR at any moment then.
        text = f"Update von {known.current} auf {body.version} angefordert durch {user.name}"
        record(session, "system.update", text, actor=f"user:{user.name}")
        await session.commit()
    try:
        request_id = await asyncio.to_thread(installer.request, body.version)
    except InstallerBusyError:
        raise HTTPException(http_status.HTTP_409_CONFLICT, "Ein Update läuft schon") from None
    except InstallerUnavailableError:
        raise HTTPException(
            http_status.HTTP_409_CONFLICT,
            "arr nimmt hier keine Aufträge an. Auf dem Server: sudo arr updater on",
        ) from None
    out = _install_out(await asyncio.to_thread(installer.state))
    return out.model_copy(update={"request_id": request_id})


@router.delete("/update/install", status_code=http_status.HTTP_204_NO_CONTENT)
async def withdraw_update(installer: UpdateInstallerDep) -> None:
    """Take the request back while ``arr`` has not started with it. 409 if it has."""
    if not await asyncio.to_thread(installer.withdraw):
        raise HTTPException(http_status.HTTP_409_CONFLICT, "Der Auftrag wartet nicht mehr")


class JobOut(BaseModel):
    id: int
    kind: str
    status: JobStatus
    attempts: int
    max_attempts: int
    run_at: datetime
    """Earliest start; in the future for delayed jobs and retries."""
    started_at: datetime | None
    finished_at: datetime | None
    created_at: datetime
    schedule_name: str | None
    last_error: str | None
    payload: dict[str, Any]


def _job_out(job: Job) -> JobOut:
    return JobOut(
        id=job.id,
        kind=job.kind,
        status=job.status,
        attempts=job.attempts,
        max_attempts=job.max_attempts,
        run_at=job.run_at,
        started_at=job.started_at,
        finished_at=job.finished_at,
        created_at=job.created_at,
        schedule_name=job.schedule_name,
        last_error=job.last_error,
        payload=dict(job.payload or {}),
    )


@router.get("/jobs")
async def list_jobs(
    jobs: JobsDep,
    status: Annotated[list[JobStatus] | None, Query()] = None,
    kind: str | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[JobOut]:
    """Background jobs, newest first. Finished jobs are purged after some days."""
    found = await jobs.list(status=status or None, kind=kind, limit=limit, offset=offset)
    return [_job_out(job) for job in found]


@router.post("/jobs/{job_id}/retry")
async def retry_job(job_id: int, jobs: JobsDep) -> JobOut:
    """Queue a failed or cancelled job again, with all attempts. 409 for other states."""
    job = await jobs.retry(job_id)
    if job is None:
        if await jobs.get(job_id) is None:
            raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Aufgabe nicht gefunden")
        raise HTTPException(
            http_status.HTTP_409_CONFLICT,
            "Nur fehlgeschlagene oder abgebrochene Aufgaben lassen sich wiederholen",
        )
    return _job_out(job)


@router.post("/jobs/{job_id}/cancel", status_code=http_status.HTTP_204_NO_CONTENT)
async def cancel_job(job_id: int, jobs: JobsDep) -> None:
    """Cancel a queued or running job. 409 if it has finished already."""
    if await jobs.cancel(job_id):
        return
    if await jobs.get(job_id) is None:
        raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Aufgabe nicht gefunden")
    raise HTTPException(http_status.HTTP_409_CONFLICT, "Die Aufgabe ist schon beendet")


class ScheduleOut(BaseModel):
    name: str
    kind: str
    interval_seconds: int
    enabled: bool
    next_run_at: datetime | None
    """``None`` until the job worker has seen the schedule once."""
    last_run_at: datetime | None
    active: bool
    """A run of this schedule is queued or running."""


class ScheduleChange(BaseModel):
    enabled: bool


async def _schedules(request: Request, session: AsyncSession) -> list[ScheduleOut]:
    registry: JobRegistry = request.app.state.job_registry
    rows = {row.name: row for row in (await session.scalars(select(JobSchedule))).all()}
    active = set(
        (
            await session.scalars(
                select(Job.schedule_name).where(
                    Job.schedule_name.is_not(None), Job.status.in_(ACTIVE_STATUSES)
                )
            )
        ).all()
    )
    result = []
    for recurring in sorted(registry.recurring, key=lambda item: item.name):
        row = rows.get(recurring.name)
        interval = (
            row.interval_override_seconds
            if row is not None and row.interval_override_seconds
            else int(recurring.interval.total_seconds())
        )
        result.append(
            ScheduleOut(
                name=recurring.name,
                kind=recurring.kind,
                interval_seconds=interval,
                enabled=row.enabled if row is not None else True,
                next_run_at=row.next_run_at if row is not None else None,
                last_run_at=row.last_run_at if row is not None else None,
                active=recurring.name in active,
            )
        )
    return result


def _recurring(request: Request, name: str) -> RecurringJob:
    registry: JobRegistry = request.app.state.job_registry
    for recurring in registry.recurring:
        if recurring.name == name:
            return recurring
    raise HTTPException(http_status.HTTP_404_NOT_FOUND, "Wiederkehrende Aufgabe nicht gefunden")


@router.get("/schedules")
async def list_schedules(request: Request, session: SessionDep) -> list[ScheduleOut]:
    """Recurring jobs with interval, last and next run."""
    return await _schedules(request, session)


@router.patch("/schedules/{name}")
async def change_schedule(
    name: str, change: ScheduleChange, request: Request, session: SessionDep
) -> ScheduleOut:
    """Switch a recurring job off or on. Switched off, it runs only on request."""
    recurring = _recurring(request, name)
    row = await session.get(JobSchedule, name)
    if row is None:
        row = JobSchedule(name=name, next_run_at=utcnow() + recurring.interval)
        session.add(row)
    row.enabled = change.enabled
    await session.commit()
    return next(item for item in await _schedules(request, session) if item.name == name)


@router.post("/schedules/{name}/run", status_code=http_status.HTTP_202_ACCEPTED)
async def run_schedule(name: str, request: Request, jobs: JobsDep) -> JobOut:
    """Run a recurring job now. If a run is queued or running, that one is returned."""
    recurring = _recurring(request, name)
    job = await jobs.enqueue(
        recurring.kind,
        recurring.payload,
        dedupe_key=f"schedule:{recurring.name}",
        schedule_name=recurring.name,
    )
    return _job_out(job)


class LogLineOut(BaseModel):
    id: int
    time: datetime
    level: str
    logger: str
    message: str
    exception: str | None


@router.get("/logs")
async def recent_logs(
    logs: LogsDep,
    level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO",
    after: Annotated[int, Query(ge=0)] = 0,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[LogLineOut]:
    """The newest log lines since the start, oldest first, secrets masked. ``after``: only
    lines with a higher ``id``. Requests themselves (uvicorn.access) are left out."""
    lines = logs.lines(min_level=logging.getLevelNamesMapping()[level], after=after, limit=limit)
    return [
        LogLineOut(
            id=line.id,
            time=line.time,
            level=line.level,
            logger=line.logger,
            message=line.message,
            exception=line.exception,
        )
        for line in lines
    ]
