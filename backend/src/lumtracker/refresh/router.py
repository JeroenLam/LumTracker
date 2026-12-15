"""HTTP API: forced refresh of source data (bulk job for the library, single item)."""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.service import AggregationService
from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.media_api.router import MediaDetailOut, load_media_detail
from lumtracker.models import Media, MediaSource, User
from lumtracker.preferences.deps import TitlePreference
from lumtracker.providers import NotFound, ProviderError
from lumtracker.refresh import service
from lumtracker.refresh.jobs import (
    RefreshJob,
    RefreshJobManager,
    RefreshProgress,
    RefreshRunning,
    RefreshState,
)
from lumtracker.refresh.service import RefreshScope
from lumtracker.sources.service import disabled_providers

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api", tags=["refresh"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class RefreshRequest(BaseModel):
    """Start a bulk refresh."""

    scope: RefreshScope = RefreshScope.MANGA


class RefreshJobOut(BaseModel):
    """A bulk refresh run: state and live counters."""

    id: str
    scope: RefreshScope
    state: RefreshState
    total: int
    processed: int
    updated: int
    unchanged: int
    failed: int
    #: The first few failures, as ``"<title>: <reason>"``.
    errors: list[str]
    #: The first few non-fatal problems (a source that did not answer for an item).
    warnings: list[str]
    more_warnings: int
    #: Set when the run itself failed (not when single items did).
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None

    @classmethod
    def of(cls, job: RefreshJob) -> RefreshJobOut:
        p = job.progress
        return cls(
            id=job.id,
            scope=job.scope,
            state=job.state,
            total=p.total,
            processed=p.processed,
            updated=p.updated,
            unchanged=p.unchanged,
            failed=p.failed,
            errors=list(p.errors),
            warnings=list(p.warnings),
            more_warnings=p.more_warnings,
            error=job.error,
            created_at=job.created_at,
            started_at=job.started_at,
            finished_at=job.finished_at,
        )


class RefreshStatus(BaseModel):
    """Whether a refresh is running and the caller's latest run."""

    #: A run is in progress (possibly someone else's): a new one cannot start.
    running: bool
    job: RefreshJobOut | None


def _manager(request: Request) -> RefreshJobManager:
    manager: RefreshJobManager = request.app.state.refresh_jobs
    return manager


@router.get("/library/refresh", response_model=RefreshStatus)
async def refresh_status(request: Request, user: CurrentUser) -> RefreshStatus:
    """Progress of the caller's latest source data refresh (poll while it runs)."""
    manager = _manager(request)
    job = manager.latest_for(user.id)
    return RefreshStatus(
        running=manager.active() is not None, job=RefreshJobOut.of(job) if job else None
    )


@router.post("/library/refresh", response_model=RefreshJobOut, status_code=202)
async def start_refresh(
    body: RefreshRequest, request: Request, session: DbSession, user: CurrentUser
) -> RefreshJobOut:
    """Re-fetch source data for part of the caller's library, ignoring TTLs and caches.

    Runs in the background, one item at a time; only one run may be active at once (409).
    The caller's disabled sources are skipped. Poll ``GET /api/library/refresh``.
    """
    manager = _manager(request)
    if manager.active() is not None:
        raise HTTPException(409, "A source data refresh is already running")
    state = request.app.state
    aggregation: AggregationService = state.aggregation
    factory = state.session_factory
    user_id = user.id
    exclude = await disabled_providers(session, user_id)
    ids = await service.select_media_ids(session, user_id, body.scope)
    titles = dict(
        (await session.execute(select(Media.id, Media.title).where(Media.id.in_(ids)))).all()
    )

    async def work(progress: RefreshProgress) -> None:
        progress.total = len(ids)
        for media_id in ids:
            async with factory() as item_session:
                try:
                    outcome = await service.refresh_item(
                        item_session, aggregation, media_id, exclude=exclude
                    )
                    await item_session.commit()
                except Exception as exc:
                    await item_session.rollback()
                    logger.warning("forced refresh of media %s failed: %s", media_id, exc)
                    progress.error(f"{titles[media_id]}: {exc}")
                else:
                    if outcome.changed:
                        progress.updated += 1
                    else:
                        progress.unchanged += 1
                    for warning in outcome.warnings:
                        progress.warn(f"{titles[media_id]}: {warning}")
            progress.processed += 1

    try:
        job = manager.start(user_id, body.scope, work)
    except RefreshRunning as exc:  # pragma: no cover  (checked above; single event loop)
        raise HTTPException(409, str(exc)) from exc
    return RefreshJobOut.of(job)


@router.post("/media/{media_id}/refresh", response_model=MediaDetailOut)
async def refresh_media(
    media_id: int,
    request: Request,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> MediaDetailOut:
    """Force-refresh one media item from its sources (no TTLs, no caches) and return it.

    Books added by hand have no provider to ask, so they answer ``409``.
    """
    media = await session.get(Media, media_id)
    if media is not None and media.source is MediaSource.MANUAL:
        raise HTTPException(409, "A book added by hand has no provider data to refresh")
    aggregation: AggregationService = request.app.state.aggregation
    try:
        await service.refresh_item(
            session, aggregation, media_id, exclude=await disabled_providers(session, user.id)
        )
        await session.commit()
    except LookupError:
        raise HTTPException(404, "Media not found") from None
    except NotFound as exc:
        await session.rollback()
        raise HTTPException(502, f"No source could supply this item: {exc}") from exc
    except (ProviderError, TimeoutError) as exc:
        await session.rollback()
        raise HTTPException(502, f"Refresh failed: {exc}") from exc
    return await load_media_detail(session, media_id, user.id, language)
