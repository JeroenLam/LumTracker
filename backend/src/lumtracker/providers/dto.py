"""Provider-neutral data transfer objects.

Every provider maps its own API onto these shapes. They reuse the domain enums so the
aggregation step (#11) can turn them into ``Media`` rows without per-provider knowledge.
All DTOs are immutable.
"""

from __future__ import annotations

from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field

from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class TitleDTO(_Frozen):
    """A title or alias."""

    kind: TitleKind
    title: str = Field(min_length=1)
    language: str | None = None


class ImageDTO(_Frozen):
    """An artwork URL."""

    kind: ImageKind
    url: str
    width: int | None = None
    height: int | None = None


class TagDTO(_Frozen):
    """A descriptive tag with relevance 0-100."""

    name: str = Field(min_length=1)
    category: str | None = None
    rank: int | None = Field(default=None, ge=0, le=100)
    is_adult: bool = False


class CreditDTO(_Frozen):
    """A creator's role on the work."""

    name: str = Field(min_length=1)
    kind: CreatorKind
    role: CreditRole
    is_main: bool = False


class RelationDTO(_Frozen):
    """A relation to another work, identified by *this provider's* id for it."""

    external_id: str
    relation_type: RelationType
    media_type: MediaType | None = None
    title: str | None = None


def alternate_titles(
    *, romaji: str | None = None, english: str | None = None, native: str | None = None
) -> tuple[TitleDTO, ...]:
    """The non-blank, distinct-per-kind titles among the arguments, as ``TitleDTO`` s.

    Providers use this to fill :attr:`SearchResult.titles`. Surrounding whitespace is trimmed.
    """
    out: list[TitleDTO] = []
    for kind, text in (
        (TitleKind.ENGLISH, english),
        (TitleKind.ROMAJI, romaji),
        (TitleKind.NATIVE, native),
    ):
        cleaned = text.strip() if isinstance(text, str) else ""
        if cleaned:
            out.append(TitleDTO(kind=kind, title=cleaned))
    return tuple(out)


class SearchResult(_Frozen):
    """A lightweight search hit; enough to render a result card and to fetch details."""

    provider: str
    external_id: str
    media_type: MediaType
    title: str = Field(min_length=1)
    #: Alternate titles the provider returned with the hit (english / romaji / native), so a
    #: user's title language applies before the work is added. Empty when it sent none.
    titles: tuple[TitleDTO, ...] = ()
    format: MediaFormat | None = None
    year: int | None = None
    cover_url: str | None = None
    description: str | None = None
    url: str | None = None
    #: Author names, main author first (books). Tells editions of different works apart.
    authors: tuple[str, ...] = ()
    #: ISBN-10 / ISBN-13 numbers the hit is known under (books), digits only, upper-case.
    isbns: tuple[str, ...] = ()
    #: Ids this hit is known under in other namespaces (``{"mal": "5114"}``). Two hits that
    #: share one are the same work, whatever their titles say.
    cross_references: dict[str, str] = Field(default_factory=dict)


class MediaDetails(_Frozen):
    """Everything a provider knows about one work."""

    provider: str
    external_id: str
    media_type: MediaType
    title: str = Field(min_length=1)
    format: MediaFormat | None = None
    release_status: ReleaseStatus | None = None
    titles: tuple[TitleDTO, ...] = ()
    description: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    season: str | None = None
    season_year: int | None = None
    unit_count: int | None = Field(default=None, ge=0)
    volume_count: int | None = Field(default=None, ge=0)
    unit_duration_minutes: int | None = Field(default=None, ge=0)
    country_of_origin: str | None = None
    #: Book fields (stored on ``Media.subtitle`` / ``publisher`` / ``language`` / ``edition``).
    subtitle: str | None = None
    publisher: str | None = None
    language: str | None = None
    edition: str | None = None
    is_adult: bool = False
    average_score: float | None = Field(default=None, ge=0, le=100)  # normalised to 0-100
    genres: tuple[str, ...] = ()
    tags: tuple[TagDTO, ...] = ()
    credits: tuple[CreditDTO, ...] = ()
    images: tuple[ImageDTO, ...] = ()
    relations: tuple[RelationDTO, ...] = ()
    #: Ids at *other* providers that this source knows about, e.g. ``{"mal": "52991"}``.
    #: This is what makes cross-provider matching reliable.
    cross_references: dict[str, str] = Field(default_factory=dict)
    url: str | None = None


class UnitInfo(_Frozen):
    """One episode/chapter/volume."""

    kind: UnitKind
    number: float = Field(ge=0)
    season_number: int = Field(default=0, ge=0)
    title: str | None = None
    released_at: datetime | None = None
    duration_minutes: int | None = Field(default=None, ge=0)


class ChapterRelease(_Frozen):
    """One released chapter (a number and, when known, when it came out)."""

    number: float = Field(gt=0)
    released_at: datetime | None = None


class LatestChapter(_Frozen):
    """The newest chapter a source knows to be out, for works whose total is not announced.

    ``number`` is the highest chapter *number* seen (never a row count: releases are per
    scanlation group, so duplicates and gaps are common). Decimals such as ``12.5`` are kept
    here; ``library/released.py`` only counts the whole part. ``releases`` lists the newest
    distinct chapters (one entry per number, newest first) when the source has dates.
    """

    provider: str
    number: float = Field(ge=1)
    released_at: datetime | None = None
    releases: tuple[ChapterRelease, ...] = ()
