"""HTTP API of the BoardGameGeek import: status, preview and commit (jobs: ``/api/import/jobs``)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.games.bgg import CONFIG_HELP, BggClient
from lumtracker.games.router import bgg_client
from lumtracker.models import User
from lumtracker.portability import bgg_import
from lumtracker.portability.bgg_schemas import BggImportRequest, BggPreview, BggStatus
from lumtracker.portability.jobs import ActiveImportError, ImportJobManager
from lumtracker.portability.router import ImportJobOut
from lumtracker.portability.schemas import CommitReport, Counters
from lumtracker.providers import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)

router = APIRouter(prefix="/api/import/bgg", tags=["import-export"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]
Bgg = Annotated[BggClient, Depends(bgg_client)]

NOT_CONFIGURED = f"{CONFIG_HELP}. See docs/providers/bgg.md"


def _http(exc: Exception) -> HTTPException:
    """404 unknown user, 503 not configured, 429 rate limited, 504 timeout, 502 otherwise."""
    if isinstance(exc, NotFound):
        return HTTPException(404, "BoardGameGeek does not know this username")
    if isinstance(exc, ProviderConfigError):
        return HTTPException(503, str(exc))
    if isinstance(exc, RateLimited):
        return HTTPException(429, "BoardGameGeek is rate limiting requests; try again shortly")
    if isinstance(exc, TimeoutError):
        return HTTPException(504, "BoardGameGeek timed out")
    if isinstance(exc, ProviderUnavailable):
        return HTTPException(502, f"BoardGameGeek is unavailable: {exc}")
    return HTTPException(502, f"BoardGameGeek failed: {exc}")


def _require_configured(client: BggClient) -> None:
    if not client.configured:
        raise HTTPException(503, NOT_CONFIGURED)


def _check(body: BggImportRequest) -> None:
    if not (body.import_collection or body.import_plays):
        raise HTTPException(422, "Import the collection, the plays or both")


@router.get("/status", response_model=BggStatus)
async def bgg_status(user: CurrentUser, client: Bgg) -> BggStatus:
    """Whether a BGG token is configured (without one the import cannot run)."""
    return BggStatus(
        configured=client.configured, message=None if client.configured else NOT_CONFIGURED
    )


@router.post("/preview", response_model=BggPreview)
async def preview_bgg(
    body: BggImportRequest, session: DbSession, user: CurrentUser, client: Bgg
) -> BggPreview:
    """Dry run: read the user's BGG data and report what an import would do (writes nothing)."""
    _check(body)
    _require_configured(client)
    try:
        data = await bgg_import.fetch_bgg_data(client, body)
    except (ProviderError, TimeoutError) as exc:
        raise _http(exc) from exc
    return await bgg_import.preview_bgg(session, user.id, data, body)


@router.post("/commit", response_model=ImportJobOut, status_code=202)
async def commit_bgg(
    body: BggImportRequest, request: Request, user: CurrentUser, client: Bgg
) -> ImportJobOut:
    """Import in the background; poll ``/api/import/jobs/{id}`` for progress and the report."""
    _check(body)
    _require_configured(client)
    manager: ImportJobManager = request.app.state.imports
    if manager.active_for(user.id) is not None:
        raise HTTPException(409, "An import is already running")
    factory = request.app.state.session_factory
    user_id = user.id

    async def work(counters: Counters) -> CommitReport:
        data = await bgg_import.fetch_bgg_data(client, body)
        return await bgg_import.commit_bgg(factory, client, user_id, data, body, counters)

    try:
        job = manager.start(user_id, work)
    except ActiveImportError as exc:  # pragma: no cover  (checked above; single event loop)
        raise HTTPException(409, str(exc)) from exc
    return ImportJobOut.of(job)
