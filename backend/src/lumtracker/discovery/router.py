"""``GET /api/discover``: seasonal chart, trending, popular and "because you liked X"."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.discovery.service import (
    BecauseSource,
    DiscoverReport,
    DiscoveryCache,
    DiscoveryService,
    SourceNotFound,
)
from lumtracker.models import MediaType, User
from lumtracker.modules import ModuleScope, narrow
from lumtracker.preferences.deps import TitlePreference
from lumtracker.preferences.service import localized_titles
from lumtracker.providers import DiscoveryKind, Season, season_of
from lumtracker.search.router import ProviderOut, ResultOut, results_out
from lumtracker.sources.service import disabled_providers
from lumtracker.titles import TitleLanguage

router = APIRouter(prefix="/api/discover", tags=["discover"])


class DiscoverKind(StrEnum):
    """What to list: a provider list, or recommendations similar to one work."""

    SEASONAL = "seasonal"
    TRENDING = "trending"
    POPULAR = "popular"
    BECAUSE = "because"


class BecauseOut(BaseModel):
    """The work recommendations were computed from."""

    media_id: int
    #: In the caller's ``title_language``.
    title: str
    media_type: MediaType

    @classmethod
    def of(cls, source: BecauseSource, title: str | None = None) -> Self:
        return cls(
            media_id=source.media_id, title=title or source.title, media_type=source.media_type
        )


class DiscoverOut(BaseModel):
    """Discovery response: results (never in the library) plus per-provider status."""

    kind: DiscoverKind
    #: Seasonal only: the season and year that were listed (defaults to the current one).
    season: Season | None
    year: int | None
    because: BecauseOut | None
    results: list[ResultOut]
    providers: list[ProviderOut]
    #: Explains an empty list that is not an error (every capable source turned off).
    message: str | None = None

    @classmethod
    async def build(
        cls,
        session: AsyncSession,
        language: TitleLanguage,
        kind: DiscoverKind,
        report: DiscoverReport,
        season: Season | None,
        year: int | None,
    ) -> Self:
        because = None
        if report.because:
            shown = await localized_titles(session, [report.because.media_id], language)
            because = BecauseOut.of(report.because, shown.get(report.because.media_id))
        return cls(
            kind=kind,
            season=season,
            year=year,
            because=because,
            results=await results_out(session, report.items, language),
            providers=[ProviderOut.of(p) for p in report.providers],
            message=report.message,
        )


@router.get("", response_model=DiscoverOut)
async def discover(
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    language: TitlePreference,
    scope: ModuleScope,
    kind: Annotated[DiscoverKind, Query(description="Which list to build")],
    type: Annotated[MediaType | None, Query(description="Restrict to one media type")] = None,  # noqa: A002
    season: Annotated[Season | None, Query(description="Seasonal only; default: current")] = None,
    year: Annotated[int | None, Query(ge=1900, le=2200, description="Seasonal only")] = None,
    entry_id: Annotated[int | None, Query(description="Because: your library entry")] = None,
    media_id: Annotated[int | None, Query(description="Because: a media id")] = None,
    limit: Annotated[int, Query(ge=1, le=50)] = 20,
) -> DiscoverOut:
    """Works to look at next, minus everything already in the library or its franchises.

    ``seasonal`` / ``trending`` / ``popular`` ask every provider that offers the list;
    ``because`` needs ``entry_id`` or ``media_id`` and asks providers for recommendations
    similar to that work. A failing provider only degrades its own entry in ``providers``.
    """
    state = request.app.state
    if getattr(state, "discovery_cache", None) is None:
        state.discovery_cache = DiscoveryCache(state.settings.aggregation.discovery_cache_seconds)
    service = DiscoveryService(state.providers, state.settings.aggregation, state.discovery_cache)
    off = await disabled_providers(session, user.id)

    if kind is DiscoverKind.BECAUSE:
        if (entry_id is None) == (media_id is None):
            raise HTTPException(422, "Give exactly one of entry_id or media_id for kind=because")
        try:
            report = await service.because(
                session,
                user.id,
                entry_id=entry_id,
                media_id=media_id,
                limit=limit,
                disabled=off,
                scope=scope,
            )
        except SourceNotFound:
            raise HTTPException(404, "No such library entry or media") from None
        return await DiscoverOut.build(session, language, kind, report, None, None)

    if entry_id is not None or media_id is not None:
        raise HTTPException(422, "entry_id and media_id are only used with kind=because")
    list_kind = DiscoveryKind(kind.value)
    if list_kind is DiscoveryKind.SEASONAL:
        today = datetime.now(UTC).date()
        season = season or season_of(today)
        year = year or today.year
    elif season is not None or year is not None:
        raise HTTPException(422, "season and year are only used with kind=seasonal")
    report = await service.discover(
        session,
        user.id,
        list_kind,
        narrow(scope, type),
        season=season,
        year=year,
        limit=limit,
        disabled=off,
    )
    return await DiscoverOut.build(session, language, kind, report, season, year)
