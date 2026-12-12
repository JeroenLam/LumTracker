"""``GET /api/media/{id}/watch``: where a work can be streamed, rented or bought."""

from __future__ import annotations

import asyncio
from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import ExternalId, Media, User
from lumtracker.preferences.service import get_watch_region
from lumtracker.providers import NotFound, ProviderError, WatchAvailability, WatchProvider
from lumtracker.sources.service import disabled_providers
from lumtracker.watch.regions import REGIONS, normalize_region

router = APIRouter(prefix="/api", tags=["streaming"])

#: The only provider that serves streaming availability today.
SOURCE = "tmdb"


class WatchProviderOut(BaseModel):
    """One service a work is available on."""

    id: int
    name: str
    logo_url: str | None

    @classmethod
    def of(cls, provider: WatchProvider) -> Self:
        return cls(id=provider.id, name=provider.name, logo_url=provider.logo_url)


class WatchOut(BaseModel):
    """Availability in one region. Empty lists with a ``reason`` mean "nothing to show"."""

    #: The region the answer is for; ``null`` when none was given and none is saved.
    region: str | None
    #: Page listing every option in the region.
    link: str | None = None
    #: Subscription streaming.
    flatrate: list[WatchProviderOut] = []
    rent: list[WatchProviderOut] = []
    buy: list[WatchProviderOut] = []
    free: list[WatchProviderOut] = []
    ads: list[WatchProviderOut] = []
    #: Credit that must be displayed with the data (JustWatch).
    attribution: str | None = None
    #: Why nothing could be looked up (not an error); ``null`` when the lookup ran.
    reason: str | None = None


class RegionOut(BaseModel):
    """A country "where to watch" can be asked for."""

    code: str
    name: str


@router.get("/watch/regions", response_model=list[RegionOut])
async def list_regions() -> list[RegionOut]:
    """The supported regions (ISO 3166-1 alpha-2), sorted by name, for a region picker."""
    return [RegionOut(code=c, name=n) for c, n in sorted(REGIONS.items(), key=lambda i: i[1])]


def _group(items: tuple[WatchProvider, ...]) -> list[WatchProviderOut]:
    return [WatchProviderOut.of(i) for i in items]


@router.get("/media/{media_id}/watch", response_model=WatchOut)
async def get_watch(
    media_id: int,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    region: Annotated[
        str | None,
        Query(description="ISO 3166-1 alpha-2 country; default: the saved watch_region"),
    ] = None,
) -> WatchOut:
    """Where to watch a movie or series, from TMDB's JustWatch data.

    Works without a TMDB id, a missing API key, a disabled source or no chosen region answer
    200 with empty lists and a ``reason``. A TMDB outage answers 502 (504 on a timeout).
    """
    if await session.get(Media, media_id) is None:
        raise HTTPException(status_code=404, detail="Media not found")
    code: str | None
    if region is not None:
        code = normalize_region(region)
        if code is None:
            raise HTTPException(status_code=422, detail="Unknown region code")
    else:
        code = await get_watch_region(session, user.id)

    def nothing(reason: str) -> WatchOut:
        return WatchOut(region=code, reason=reason)

    tmdb_id = await session.scalar(
        select(ExternalId.external_id).where(
            ExternalId.media_id == media_id, ExternalId.provider == SOURCE
        )
    )
    if tmdb_id is None:
        return nothing("no TMDB id")
    if code is None:
        return nothing("region not set")
    if SOURCE in await disabled_providers(session, user.id):
        return nothing("source disabled")
    registry = request.app.state.providers
    entry = next((e for e in registry.status() if e["name"] == SOURCE), None)
    if entry is None or not registry.is_enabled(SOURCE):
        error = entry["error"] if entry else None
        return nothing(str(error) if error else "TMDB is turned off in the server configuration")
    provider = registry.get(SOURCE)
    if not provider.capabilities.has_watch_providers:
        return nothing("this source does not offer watch providers")
    media = await session.get(Media, media_id)
    assert media is not None  # noqa: S101  (checked above)
    if not provider.supports(media.media_type):
        return nothing("watch providers are only available for movies and series")

    timeout = request.app.state.settings.aggregation.provider_timeout
    try:
        found: WatchAvailability = await asyncio.wait_for(
            provider.watch_providers(tmdb_id, media.media_type, code), timeout
        )
    except NotFound:
        return nothing("not found at TMDB")
    except TimeoutError as exc:
        raise HTTPException(status_code=504, detail="TMDB timed out") from exc
    except ProviderError as exc:
        raise HTTPException(status_code=502, detail=f"TMDB failed: {exc}") from exc
    return WatchOut(
        region=found.region,
        link=found.link,
        flatrate=_group(found.flatrate),
        rent=_group(found.rent),
        buy=_group(found.buy),
        free=_group(found.free),
        ads=_group(found.ads),
        attribution=found.attribution,
    )
