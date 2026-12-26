"""Series and anime that no provider lists: create one by hand, add episodes as they air.

Issue #107. The rules follow manual books (``media_api/manual.py``, issue #88): the row has
``source = manual`` and is never refreshed from a provider (see ``AggregationService.refresh``),
a duplicate title is a ``409`` and a cover that cannot be cached is a warning.

Episodes out are stored as ``MediaUnit`` rows (kind episode, ``released_at`` null), so the
released rules in ``library/released.py`` count them; no counting logic lives here. Rows are
never deleted, because progress is attached to them.
"""

from __future__ import annotations

from datetime import date, datetime
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.images import ImageCache
from lumtracker.errors import error_response
from lumtracker.media_api.manual import ManualMediaOut, cache_cover
from lumtracker.media_seasons import (
    MAX_SEASON_NAME,
    MAX_SEASON_NUMBER,
    apply_season_names,
    clean_season_name,
)
from lumtracker.models import (
    Media,
    MediaSeason,
    MediaSource,
    MediaType,
    MediaUnit,
    ReleaseStatus,
    UnitKind,
)
from lumtracker.models.types import utcnow

#: The media types a series can be added as.
SERIES_TYPES = (MediaType.ANIME, MediaType.SERIES)
MAX_EPISODES = 2000


class SeasonIn(BaseModel):
    """Episodes out for one season (season numbers start at 1; specials are not added here).

    ``name`` is the season's optional name (an arc, say). Blank or ``null`` means no name. In a
    PATCH, an omitted ``name`` leaves the stored name alone, and ``""`` or ``null`` clears it.
    """

    number: int = Field(ge=1, le=MAX_SEASON_NUMBER)
    episodes: int = Field(ge=1, le=MAX_EPISODES)
    name: str | None = Field(default=None, max_length=MAX_SEASON_NAME)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, value: object) -> object:
        if value is None or isinstance(value, str):
            return clean_season_name(value)
        return value


def _unique_seasons(seasons: list[SeasonIn]) -> list[SeasonIn]:
    numbers = [s.number for s in seasons]
    if len(numbers) != len(set(numbers)):
        raise ValueError("Each season can be listed only once")
    return seasons


def _http_url(value: str | None) -> str | None:
    if value is None:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("The cover must be an http or https image URL")
    return value


def _not_unreleased(value: ReleaseStatus) -> ReleaseStatus:
    if value is ReleaseStatus.NOT_YET_RELEASED:
        raise ValueError("A manual series cannot be not_yet_released")
    return value


class ManualSeriesIn(BaseModel):
    """What the user typed for a series. Blank strings are treated as not given."""

    media_type: MediaType = MediaType.ANIME
    title: str = Field(max_length=512)
    year: int | None = Field(default=None, ge=1, le=9999)
    description: str | None = Field(default=None, max_length=20000)
    cover_url: str | None = Field(default=None, max_length=1024)
    release_status: ReleaseStatus = ReleaseStatus.RELEASING
    #: The announced total (``None`` = unknown, as for a fan edit that keeps adding episodes).
    announced_total: int | None = Field(default=None, ge=1)
    seasons: list[SeasonIn] = Field(default_factory=list)

    @field_validator("title", mode="before")
    @classmethod
    def _title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        if not value:
            raise ValueError("A series needs a title")
        return value

    @field_validator("description", "cover_url", mode="before")
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("media_type")
    @classmethod
    def _series_type(cls, value: MediaType) -> MediaType:
        if value not in SERIES_TYPES:
            raise ValueError("media_type must be anime or series for a manual series")
        return value

    @field_validator("release_status")
    @classmethod
    def _status(cls, value: ReleaseStatus) -> ReleaseStatus:
        return _not_unreleased(value)

    @field_validator("cover_url")
    @classmethod
    def _cover(cls, value: str | None) -> str | None:
        return _http_url(value)

    @field_validator("seasons")
    @classmethod
    def _seasons(cls, value: list[SeasonIn]) -> list[SeasonIn]:
        return _unique_seasons(value)


class ManualSeriesPatch(BaseModel):
    """Changes to a manual series. Use ``model_fields_set``: an omitted field is left alone.

    ``announced_total`` may be ``null`` (unknown). ``release_status`` and ``seasons`` cannot be
    ``null``; ``seasons`` sets the episodes out for each listed season and never removes rows.
    """

    announced_total: int | None = Field(default=None, ge=1)
    release_status: ReleaseStatus | None = None
    seasons: list[SeasonIn] | None = None

    @field_validator("release_status")
    @classmethod
    def _status(cls, value: ReleaseStatus | None) -> ReleaseStatus | None:
        if value is None:
            raise ValueError("release_status cannot be null")
        return _not_unreleased(value)

    @field_validator("seasons")
    @classmethod
    def _seasons(cls, value: list[SeasonIn] | None) -> list[SeasonIn] | None:
        if value is None:
            raise ValueError("seasons cannot be null")
        return _unique_seasons(value)


def _episode(media_id: int | None, season_number: int, number: int, now: datetime) -> MediaUnit:
    """One episode out: counted as released (``released_at`` null), not yet announced."""
    return MediaUnit(
        media_id=media_id,
        kind=UnitKind.EPISODE,
        season_number=season_number,
        number=float(number),
        released_at=None,
        first_seen_at=now,
        announced_at=None,
    )


async def _find_duplicate(session: AsyncSession, body: ManualSeriesIn) -> Media | None:
    return await session.scalar(
        select(Media)
        .where(
            Media.source == MediaSource.MANUAL,
            Media.media_type == body.media_type,
            func.lower(Media.title) == body.title.lower(),
        )
        .limit(1)
    )


def _duplicate(found: Media) -> JSONResponse:
    """``409`` in the standard error envelope, with the existing series' id in ``details``."""
    return error_response(
        409,
        "conflict",
        "A manual series with this title already exists",
        details={"media_id": found.id, "title": found.title},
    )


async def create_manual_series(
    session: AsyncSession, images: ImageCache | None, body: ManualSeriesIn
) -> ManualMediaOut | JSONResponse:
    """Create the series, or ``409`` when one with the same title and type exists."""
    found = await _find_duplicate(session, body)
    if found is not None:
        return _duplicate(found)

    warnings: list[str] = []
    now = utcnow()
    media = Media(
        media_type=body.media_type,
        release_status=body.release_status,
        title=body.title,
        description=body.description,
        start_date=date(body.year, 1, 1) if body.year is not None else None,
        unit_count=body.announced_total,
        source=MediaSource.MANUAL,
    )
    media.units = [
        _episode(None, season.number, number, now)
        for season in body.seasons
        for number in range(1, season.episodes + 1)
    ]
    if body.cover_url:
        cover = await cache_cover(images, body.cover_url, warnings, what="series")
        if cover is not None:
            media.images = [cover]
    session.add(media)
    await session.flush()
    media_id = media.id
    for season in body.seasons:
        if season.name is not None:
            session.add(
                MediaSeason(media_id=media_id, season_number=season.number, name=season.name)
            )
    await session.commit()
    return ManualMediaOut(
        id=media_id, media_type=body.media_type, title=body.title, warnings=warnings
    )


async def _episodes_per_season(session: AsyncSession, media_id: int) -> dict[int, int]:
    """Highest episode number stored per season (episodes are numbered 1..n, never removed)."""
    rows = await session.execute(
        select(MediaUnit.season_number, func.max(MediaUnit.number))
        .where(MediaUnit.media_id == media_id, MediaUnit.kind == UnitKind.EPISODE)
        .group_by(MediaUnit.season_number)
    )
    return {season: int(highest) for season, highest in rows.all()}


async def patch_manual_series(
    session: AsyncSession, media_id: int, body: ManualSeriesPatch
) -> None:
    """Apply ``body`` to a manual series (404 unknown, 422 not a manual series, 422 fewer episodes).

    Every check runs before anything is written, so a refused request changes nothing.
    """
    media = await session.get(Media, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")
    if media.source is not MediaSource.MANUAL or media.media_type not in SERIES_TYPES:
        raise HTTPException(
            status_code=422,
            detail="Only manual anime and series can be changed this way",
        )

    stored = await _episodes_per_season(session, media_id)
    requested = body.seasons or []
    for season in requested:
        if season.episodes < stored.get(season.number, 0):
            raise HTTPException(status_code=422, detail="Episodes cannot be removed")

    fields = body.model_fields_set
    if "announced_total" in fields:
        media.unit_count = body.announced_total
    if "release_status" in fields and body.release_status is not None:
        media.release_status = body.release_status
    now = utcnow()
    for season in requested:
        # Numbers above the stored maximum only, so no row is ever written twice.
        for number in range(stored.get(season.number, 0) + 1, season.episodes + 1):
            session.add(_episode(media_id, season.number, number, now))
    # Names never touch episode rows. Only a season whose ``name`` was sent is changed.
    await apply_season_names(
        session,
        media_id,
        [(s.number, s.name) for s in requested if "name" in s.model_fields_set],
    )
    await session.commit()
