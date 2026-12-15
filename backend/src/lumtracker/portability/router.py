"""HTTP API: export, import preview/commit/restore and import-job progress."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from functools import partial
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy.ext.asyncio import AsyncSession
from starlette.datastructures import UploadFile

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import User
from lumtracker.portability import limits, service
from lumtracker.portability.book_csv import parse_book_csv
from lumtracker.portability.jobs import ActiveImportError, ImportJob, ImportJobManager, JobState
from lumtracker.portability.parsers import (
    ImportParseError,
    ImportTooLarge,
    parse_anilist_file,
    parse_backup,
    parse_mal_xml,
)
from lumtracker.portability.schemas import (
    BackupDocument,
    CommitReport,
    ConflictPolicy,
    Counters,
    ImportOptions,
    ImportReport,
    ImportSource,
    ParsedImport,
)
from lumtracker.portability.service import PortabilityService, UnmatchedItemsError
from lumtracker.providers import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    UnsupportedMediaType,
)

router = APIRouter(prefix="/api", tags=["import-export"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]

#: Allowance for multipart framing and the small text fields around the file.
_MULTIPART_OVERHEAD = 64 * 1024
_USERNAME_MAX = 64

_POLICIES = [p.value for p in ConflictPolicy]
_REQUEST_BODY: dict[str, Any] = {
    "requestBody": {
        "required": True,
        "content": {
            "multipart/form-data": {
                "schema": {
                    "type": "object",
                    "required": ["source"],
                    "properties": {
                        "source": {"type": "string", "enum": [s.value for s in ImportSource]},
                        "file": {"type": "string", "format": "binary"},
                        "username": {"type": "string", "maxLength": _USERNAME_MAX},
                        "on_conflict": {"type": "string", "enum": _POLICIES},
                        "skip_unmatched": {"type": "boolean"},
                    },
                }
            },
            "application/json": {
                "schema": {
                    "type": "object",
                    "required": ["source", "username"],
                    "properties": {
                        "source": {"type": "string", "enum": ["anilist"]},
                        "username": {"type": "string", "maxLength": _USERNAME_MAX},
                        "on_conflict": {"type": "string", "enum": _POLICIES},
                        "skip_unmatched": {"type": "boolean"},
                    },
                }
            },
        },
    }
}


# --- schemas ---------------------------------------------------------------------------------


class JsonImportRequest(BaseModel):
    """JSON form of an import request (AniList by username)."""

    source: ImportSource
    username: str = Field(min_length=1, max_length=_USERNAME_MAX, pattern=r"^[\w-]+$")
    on_conflict: ConflictPolicy = ConflictPolicy.SKIP
    skip_unmatched: bool = True


class ImportJobOut(BaseModel):
    """An import job's state."""

    id: str
    state: JobState
    counters: Counters
    report: CommitReport | None
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def of(cls, job: ImportJob) -> ImportJobOut:
        return cls(
            id=job.id,
            state=job.state,
            counters=job.counters,
            report=job.report,
            error=job.error,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )


# --- request handling ------------------------------------------------------------------------


@dataclass(slots=True)
class _Request:
    source: ImportSource
    data: bytes | None
    username: str | None
    options: ImportOptions


def _bad(detail: str, status: int = 422) -> HTTPException:
    return HTTPException(status_code=status, detail=detail)


def _check_length(request: Request, cap: int) -> None:
    raw = request.headers.get("content-length")
    if raw is None:
        raise _bad("Content-Length is required", 411)
    try:
        length = int(raw)
    except ValueError:
        raise _bad("Invalid Content-Length", 400) from None
    if length > cap:
        raise _bad(f"Request is larger than {cap // (1024 * 1024) or 1} MB", 413)


async def _read_request(request: Request, *, allow_json: bool = True) -> _Request:
    """Decode a multipart or JSON import request, enforcing the size limits."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type == "application/json" and allow_json:
        _check_length(request, limits.MAX_JSON_BODY_BYTES)
        try:
            body = JsonImportRequest.model_validate(await request.json())
        except (ValueError, ValidationError) as exc:
            raise _bad(f"Invalid request: {exc.__class__.__name__}") from exc
        if body.source is not ImportSource.ANILIST:
            raise _bad("JSON requests only support source=anilist (with a username)")
        options = ImportOptions(on_conflict=body.on_conflict, skip_unmatched=body.skip_unmatched)
        return _Request(body.source, None, body.username, options)
    if content_type != "multipart/form-data":
        raise _bad("Send multipart/form-data (file upload) or application/json", 415)

    _check_length(request, limits.MAX_UPLOAD_BYTES + _MULTIPART_OVERHEAD)
    form = await request.form()
    try:
        source = ImportSource(str(form.get("source", "")))
        options = ImportOptions(
            on_conflict=ConflictPolicy(str(form.get("on_conflict") or "skip")),
            skip_unmatched=str(form.get("skip_unmatched", "true")).lower() not in ("false", "0"),
        )
    except ValueError as exc:
        raise _bad("Invalid source or on_conflict") from exc
    if source is ImportSource.BGG:
        raise _bad("BoardGameGeek imports use /api/import/bgg/preview and /commit")
    upload = form.get("file")
    username = str(form.get("username") or "").strip() or None
    data: bytes | None = None
    if isinstance(upload, UploadFile):
        data = await upload.read(limits.MAX_UPLOAD_BYTES + 1)
        if len(data) > limits.MAX_UPLOAD_BYTES:
            raise _bad("Upload is too large", 413)
    if source is ImportSource.ANILIST:
        if (data is None) == (username is None):
            raise _bad("AniList imports need either a file or a username")
        if username is not None and (len(username) > _USERNAME_MAX or not username.isascii()):
            raise _bad("Invalid AniList username")
    elif data is None:
        raise _bad("A file is required")
    return _Request(source, data, username, options)


def _service(request: Request) -> PortabilityService:
    state = request.app.state
    return PortabilityService(state.session_factory, state.aggregation, state.providers)


def _jobs(request: Request) -> ImportJobManager:
    manager: ImportJobManager = request.app.state.imports
    return manager


async def _parse(req: _Request) -> ParsedImport:
    """Parse an uploaded file off the event loop."""
    assert req.data is not None  # noqa: S101  (checked by _read_request)
    parsers: dict[ImportSource, Callable[[bytes], ParsedImport]] = {
        ImportSource.MAL: parse_mal_xml,
        ImportSource.ANILIST: parse_anilist_file,
        ImportSource.BACKUP: parse_backup,
        ImportSource.GOODREADS: partial(parse_book_csv, source=ImportSource.GOODREADS),
        ImportSource.STORYGRAPH: partial(parse_book_csv, source=ImportSource.STORYGRAPH),
    }
    try:
        return await asyncio.to_thread(parsers[req.source], req.data)
    except ImportTooLarge as exc:
        raise _bad(str(exc), 413) from exc
    except ImportParseError as exc:
        raise _bad(str(exc)) from exc


def _provider_http(exc: Exception) -> HTTPException:
    if isinstance(exc, NotFound):
        return _bad(str(exc), 404)
    if isinstance(exc, ProviderConfigError | UnsupportedMediaType):
        return _bad(str(exc))
    if isinstance(exc, TimeoutError):
        return _bad("AniList timed out", 504)
    return _bad(f"AniList failed: {exc}", 502)


async def _acquire(req: _Request, svc: PortabilityService) -> ParsedImport:
    """The parsed list: from the upload, or fetched from AniList by username."""
    if req.data is not None:
        return await _parse(req)
    assert req.username is not None  # noqa: S101
    try:
        return await svc.fetch_anilist(req.username)
    except (ProviderError, TimeoutError) as exc:
        raise _provider_http(exc) from exc


# --- endpoints -------------------------------------------------------------------------------


@router.get("/export", response_model=BackupDocument)
async def export_library(session: DbSession, user: CurrentUser, response: Response) -> Any:
    """Download the whole library as a versioned JSON backup."""
    document = await service.export_backup(session, user.id)
    stamp = document.exported_at.strftime("%Y-%m-%d")
    response.headers["Content-Disposition"] = f'attachment; filename="lumtracker-{stamp}.json"'
    return document


@router.post("/import/preview", response_model=ImportReport, openapi_extra=_REQUEST_BODY)
async def preview_import(request: Request, session: DbSession, user: CurrentUser) -> ImportReport:
    """Dry run: parse and match an import without writing anything."""
    req = await _read_request(request)
    svc = _service(request)
    parsed = await _acquire(req, svc)
    return await svc.preview(session, user.id, parsed)


@router.post(
    "/import/commit", response_model=ImportJobOut, status_code=202, openapi_extra=_REQUEST_BODY
)
async def commit_import(request: Request, user: CurrentUser) -> ImportJobOut:
    """Start importing in the background; poll ``/api/import/jobs/{id}`` for progress."""
    req = await _read_request(request)
    manager = _jobs(request)
    if manager.active_for(user.id) is not None:
        raise _bad("An import is already running", 409)
    svc = _service(request)
    user_id = user.id
    parsed: ParsedImport | None = None
    if req.data is not None:
        parsed = await _parse(req)
        if not req.options.skip_unmatched and await svc.count_unmatched(parsed):
            raise _bad("The import contains entries that cannot be matched", 409)

    async def work(counters: Counters) -> CommitReport:
        nonlocal parsed
        if parsed is None:
            assert req.username is not None  # noqa: S101
            parsed = await svc.fetch_anilist(req.username)
        return await svc.commit(user_id, parsed, req.options, counters)

    try:
        job = manager.start(user_id, work)
    except ActiveImportError as exc:  # pragma: no cover  (checked above; single event loop)
        raise _bad(str(exc), 409) from exc
    return ImportJobOut.of(job)


@router.post("/import/backup", response_model=CommitReport)
async def restore_backup(request: Request, user: CurrentUser) -> CommitReport:
    """Restore an uploaded backup right away (no preview, no background job)."""
    req = await _read_request(request, allow_json=False)
    if req.source is not ImportSource.BACKUP:
        raise _bad("This endpoint only restores backups (source=backup)")
    if _jobs(request).active_for(user.id) is not None:
        raise _bad("An import is already running", 409)
    svc = _service(request)
    parsed = await _parse(req)
    try:
        return await svc.commit(user.id, parsed, req.options)
    except UnmatchedItemsError as exc:
        raise _bad(str(exc), 409) from exc


@router.get("/import/jobs/{job_id}", response_model=ImportJobOut)
async def get_import_job(job_id: str, request: Request, user: CurrentUser) -> ImportJobOut:
    """Progress and, once finished, the report of an import job."""
    job = _jobs(request).get(job_id, user.id)
    if job is None:
        raise _bad("Import job not found", 404)
    return ImportJobOut.of(job)
