"""Season names of a media item (``media_season``, issues #111 and its addendum).

A name is a user's label for a season (an arc, say) and is stored only when it is not blank. It
works for every anime and series, provider or hand-made. Renaming never touches episode rows.

Precedence when a name is shown: a source's own season name (none is stored today, see
:func:`resolve_season_name`) > the user's name > nothing (the UI then shows "Season N").

Every reader goes through :func:`season_names_for`, which loads the names of many media in one
query, so list endpoints do not issue a query per row.
"""

from __future__ import annotations

from collections.abc import Iterable

from fastapi import HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import Media, MediaSeason, MediaType

#: The longest season name stored (``media_season.name``).
MAX_SEASON_NAME = 256
#: The highest season number a name can be set on (the same bound as the manual series).
MAX_SEASON_NUMBER = 99
#: The media types whose seasons can be named.
NAMEABLE_TYPES = (MediaType.ANIME, MediaType.SERIES)


def clean_season_name(value: str | None) -> str | None:
    """Trim a season name; ``None`` or blank means "no name" (nothing is stored)."""
    if value is None:
        return None
    return value.strip() or None


def resolve_season_name(source_name: str | None, user_name: str | None) -> str | None:
    """The name to show: the source's name first, then the user's, else ``None``.

    No provider stores season names yet, so callers pass ``None`` as ``source_name``. The order is
    fixed now so a source name, once stored, wins without a change to the readers.
    """
    return clean_season_name(source_name) or clean_season_name(user_name)


class SeasonNameIn(BaseModel):
    """One season's name. Blank or ``null`` clears the stored name."""

    number: int = Field(ge=1, le=MAX_SEASON_NUMBER)
    name: str | None = Field(default=None, max_length=MAX_SEASON_NAME)

    @field_validator("name", mode="before")
    @classmethod
    def _name(cls, value: object) -> object:
        if value is None or isinstance(value, str):
            return clean_season_name(value)
        return value


class SeasonNamesIn(BaseModel):
    """Body of ``PUT /api/media/{id}/season-names``: names only, never episodes."""

    seasons: list[SeasonNameIn]

    @field_validator("seasons")
    @classmethod
    def _unique(cls, value: list[SeasonNameIn]) -> list[SeasonNameIn]:
        numbers = [s.number for s in value]
        if len(numbers) != len(set(numbers)):
            raise ValueError("Each season can be listed only once")
        return value


async def season_names_for(
    session: AsyncSession, media_ids: Iterable[int]
) -> dict[int, dict[int, str]]:
    """``{media_id: {season_number: name}}`` for the media that have named seasons.

    One query for any number of media; media without names are absent from the result.
    """
    ids = set(media_ids)
    if not ids:
        return {}
    rows = await session.execute(
        select(MediaSeason.media_id, MediaSeason.season_number, MediaSeason.name).where(
            MediaSeason.media_id.in_(ids)
        )
    )
    out: dict[int, dict[int, str]] = {}
    for media_id, season_number, name in rows.all():
        out.setdefault(media_id, {})[season_number] = name
    return out


async def apply_season_names(
    session: AsyncSession, media_id: int, changes: Iterable[tuple[int, str | None]]
) -> None:
    """Set (or clear, for ``None``) the name of each ``(season_number, name)``. Does not commit.

    Only ``media_season`` rows change; a rename never touches an episode.
    """
    pairs = list(changes)
    if not pairs:
        return
    numbers = [number for number, _ in pairs]
    rows = await session.scalars(
        select(MediaSeason).where(
            MediaSeason.media_id == media_id, MediaSeason.season_number.in_(numbers)
        )
    )
    existing = {row.season_number: row for row in rows}
    for number, name in pairs:
        row = existing.get(number)
        if name is None:
            if row is not None:
                await session.delete(row)
        elif row is not None:
            row.name = name
        else:
            session.add(MediaSeason(media_id=media_id, season_number=number, name=name))


async def set_season_names(session: AsyncSession, media_id: int, body: SeasonNamesIn) -> None:
    """Apply ``body`` to a media item (404 unknown, 422 not an anime or series). Commits."""
    media = await session.get(Media, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")
    if media.media_type not in NAMEABLE_TYPES:
        raise HTTPException(status_code=422, detail="Only anime and series have season names")
    await apply_season_names(session, media_id, [(s.number, s.name) for s in body.seasons])
    await session.commit()
