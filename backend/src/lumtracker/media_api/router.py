"""``GET /api/media/{id}``: full detail of one media item."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Self

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.library.released import latest_chapter_of
from lumtracker.library.router import MediaSummary
from lumtracker.media_api.book_edit import BookPatch, patch_book
from lumtracker.media_api.manual import ManualBookIn, ManualMediaOut, create_manual_book
from lumtracker.media_api.manual_series import (
    ManualSeriesIn,
    ManualSeriesPatch,
    create_manual_series,
    patch_manual_series,
)
from lumtracker.media_seasons import SeasonNamesIn, season_names_for, set_season_names
from lumtracker.models import (
    CreatorKind,
    CreditRole,
    ImageKind,
    LibraryEntry,
    Media,
    MediaFormat,
    MediaRelation,
    MediaSource,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
    User,
)
from lumtracker.preferences.deps import TitlePreference
from lumtracker.providers import NotFound, ProviderError
from lumtracker.refresh import service as refresh_service
from lumtracker.sources.service import disabled_providers
from lumtracker.titles import TitleLanguage, display_title

router = APIRouter(prefix="/api/media", tags=["media"])


class TitleOut(BaseModel):
    kind: TitleKind
    title: str
    language: str | None


class TagOut(BaseModel):
    name: str
    category: str | None
    rank: int | None
    is_adult: bool


class CreditOut(BaseModel):
    name: str
    kind: CreatorKind
    role: CreditRole
    is_main: bool


class ImageOut(BaseModel):
    kind: ImageKind
    url: str
    width: int | None
    height: int | None


class ExternalIdOut(BaseModel):
    provider: str
    external_id: str
    url: str | None


class UnitOut(BaseModel):
    id: int
    kind: UnitKind
    season_number: int
    number: float
    title: str | None
    released_at: datetime | None
    duration_minutes: int | None


class RelationOut(BaseModel):
    relation_type: RelationType
    media: MediaSummary


class MediaDetailOut(BaseModel):
    """Everything LumTracker stores about one work."""

    id: int
    media_type: MediaType
    format: MediaFormat | None
    release_status: ReleaseStatus
    #: The title to show: the caller's ``title_language`` applied (see ``docs/titles.md``).
    title: str
    #: The title as stored (the provider's main title), whatever the preference.
    original_title: str
    description: str | None
    start_date: date | None
    end_date: date | None
    season: str | None
    season_year: int | None
    unit_count: int | None
    #: Highest chapter number a provider reports as released (manga only, decimals kept), the
    #: provider that said so and when it came out; ``null`` when none is known.
    latest_chapter: float | None
    latest_chapter_source: str | None
    latest_chapter_at: datetime | None
    volume_count: int | None
    unit_duration_minutes: int | None
    #: Book fields (``null`` for other media): see ``docs/books.md``.
    subtitle: str | None
    publisher: str | None
    language: str | None
    edition: str | None
    #: ``manual`` for a book added by hand (no provider; never refreshed), else ``null``.
    source: MediaSource | None
    country_of_origin: str | None
    is_adult: bool
    average_score: float | None
    metadata_refreshed_at: datetime | None
    units_refreshed_at: datetime | None
    titles: list[TitleOut]
    genres: list[str]
    tags: list[TagOut]
    credits: list[CreditOut]
    images: list[ImageOut]
    external_ids: list[ExternalIdOut]
    units: list[UnitOut]
    relations: list[RelationOut]
    #: The signed-in user's library entry for this work, if any.
    library_entry_id: int | None
    #: Season number to name, for the seasons that have one (``docs/manual-series.md``).
    season_names: dict[int, str] = Field(default_factory=dict)
    #: Book fields a user edited by hand; a provider refresh keeps them (``docs/books.md``).
    pinned_fields: list[str] = Field(default_factory=list)

    @classmethod
    def of(
        cls,
        m: Media,
        library_entry_id: int | None,
        language: TitleLanguage,
        season_names: dict[int, str] | None = None,
    ) -> Self:
        return cls(
            id=m.id,
            media_type=m.media_type,
            format=m.format,
            release_status=m.release_status,
            title=display_title(m.titles, m.title, language),
            original_title=m.title,
            description=m.description,
            start_date=m.start_date,
            end_date=m.end_date,
            season=m.season,
            season_year=m.season_year,
            unit_count=m.unit_count,
            latest_chapter=latest_chapter_of(m),
            latest_chapter_source=m.latest_chapter_source
            if m.media_type is MediaType.MANGA
            else None,
            latest_chapter_at=m.latest_chapter_at if m.media_type is MediaType.MANGA else None,
            volume_count=m.volume_count,
            unit_duration_minutes=m.unit_duration_minutes,
            subtitle=m.subtitle,
            publisher=m.publisher,
            language=m.language,
            edition=m.edition,
            source=m.source,
            country_of_origin=m.country_of_origin,
            is_adult=m.is_adult,
            average_score=m.average_score,
            metadata_refreshed_at=m.metadata_refreshed_at,
            units_refreshed_at=m.units_refreshed_at,
            titles=[TitleOut(kind=t.kind, title=t.title, language=t.language) for t in m.titles],
            genres=sorted(g.name for g in m.genres),
            tags=[
                TagOut(
                    name=link.tag.name,
                    category=link.tag.category,
                    rank=link.rank,
                    is_adult=link.tag.is_adult,
                )
                for link in sorted(m.tag_links, key=lambda x: (-(x.rank or 0), x.tag.name))
            ],
            credits=[
                CreditOut(name=c.creator.name, kind=c.creator.kind, role=c.role, is_main=c.is_main)
                for c in m.credits
            ],
            images=[
                ImageOut(kind=i.kind, url=i.url, width=i.width, height=i.height) for i in m.images
            ],
            external_ids=[
                ExternalIdOut(provider=e.provider, external_id=e.external_id, url=e.url)
                for e in m.external_ids
            ],
            units=[
                UnitOut(
                    id=u.id,
                    kind=u.kind,
                    season_number=u.season_number,
                    number=u.number,
                    title=u.title,
                    released_at=u.released_at,
                    duration_minutes=u.duration_minutes,
                )
                for u in m.units
            ],
            relations=[
                RelationOut(
                    relation_type=r.relation_type, media=MediaSummary.of(r.target, language)
                )
                for r in m.relations
            ],
            library_entry_id=library_entry_id,
            season_names=dict(season_names or {}),
            pinned_fields=list(m.pinned_fields or []),
        )


async def load_media_detail(
    session: AsyncSession, media_id: int, user_id: int, language: TitleLanguage
) -> MediaDetailOut:
    """The detail view of ``media_id`` for ``user_id`` (404 when it does not exist)."""
    media = await session.scalar(
        select(Media)
        .where(Media.id == media_id)
        .options(
            selectinload(Media.units),
            selectinload(Media.relations).selectinload(MediaRelation.target),
        )
        .execution_options(populate_existing=True)
    )
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")
    entry_id = await session.scalar(
        select(LibraryEntry.id).where(
            LibraryEntry.user_id == user_id, LibraryEntry.media_id == media_id
        )
    )
    names = await season_names_for(session, [media_id])
    return MediaDetailOut.of(media, entry_id, language, names.get(media_id))


@router.get("/{media_id}", response_model=MediaDetailOut)
async def get_media(
    media_id: int,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    language: TitlePreference,
) -> MediaDetailOut:
    """Titles, genres, images, external ids, units and relations of one media item.

    ``title`` follows the caller's title language; ``titles`` lists every stored title with its
    kind so the UI can show the alternates.
    """
    return await load_media_detail(session, media_id, user.id, language)


@router.post("/manual", response_model=ManualMediaOut, status_code=201)
async def create_manual(
    body: ManualBookIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
) -> ManualMediaOut | JSONResponse:
    """Create a book no provider knows (``source = manual``); add it to a library separately.

    ``409`` with ``error.details.media_id`` when one of the ISBNs already belongs to a book. A cover
    that cannot be downloaded is a warning in the response, not an error. Other media types
    answer ``422`` for now. Add the book with ``POST /api/library`` and its ``id``.
    """
    images = request.app.state.images
    return await create_manual_book(session, images, body)


@router.post("/manual/series", response_model=ManualMediaOut, status_code=201)
async def create_manual_series_route(
    body: ManualSeriesIn,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
) -> ManualMediaOut | JSONResponse:
    """Create an anime or series no provider lists (``source = manual``), with its episodes out.

    ``409`` with ``error.details.media_id`` when a manual series of the same type and title
    (case-insensitive) exists. A cover that cannot be downloaded is a warning. Episodes are
    counted as released; see ``docs/manual-series.md``.
    """
    images = request.app.state.images
    return await create_manual_series(session, images, body)


@router.put("/{media_id}/season-names", response_model=MediaDetailOut)
async def put_season_names(
    media_id: int,
    body: SeasonNamesIn,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    language: TitlePreference,
) -> MediaDetailOut:
    """Set or clear the user's name of each listed season of an anime or series.

    Any anime or series (provider or manual). A blank or ``null`` name clears it. Names only:
    episodes are never changed. ``404`` for an unknown media, ``422`` for another media type or a
    bad season number. ``season_names`` in the answer lists the names that are set.
    """
    await set_season_names(session, media_id, body)
    return await load_media_detail(session, media_id, user.id, language)


@router.patch("/{media_id}/manual-series", response_model=MediaDetailOut)
async def patch_manual_series_route(
    media_id: int,
    body: ManualSeriesPatch,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    language: TitlePreference,
) -> MediaDetailOut:
    """Set the announced total, the release status or the episodes out per season.

    Omitted fields are unchanged. Episodes are added, never removed (``422``). ``404`` for an
    unknown media, ``422`` when it is not a manual anime or series.
    """
    await patch_manual_series(session, media_id, body)
    return await load_media_detail(session, media_id, user.id, language)


@router.patch("/{media_id}/book", response_model=MediaDetailOut)
async def patch_book_route(
    media_id: int,
    body: BookPatch,
    request: Request,
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
    language: TitlePreference,
) -> MediaDetailOut | JSONResponse:
    """Edit the metadata of a book, manual or provider-sourced (see ``docs/books.md``).

    Omitted fields are unchanged; ``null`` or blank clears a clearable field. A field the request
    changes is pinned, so the provider refresh keeps it. ``reset`` hands fields back to the
    providers and refreshes a provider-sourced book now (a failed refresh is a ``502``, and the
    fields stay handed back). ``404`` unknown media, ``422`` not a book (or a reset on a book
    added by hand), ``409`` an ISBN another book owns (with its id), ``422`` a cover that cannot be
    cached.
    """
    outcome = await patch_book(session, request.app.state.images, media_id, body)
    if isinstance(outcome, JSONResponse):
        return outcome
    if outcome:
        try:
            await refresh_service.refresh_item(
                session,
                request.app.state.aggregation,
                media_id,
                exclude=await disabled_providers(session, user.id),
            )
            await session.commit()
        except LookupError:
            raise HTTPException(status_code=404, detail="Media not found") from None
        except (NotFound, ProviderError, TimeoutError) as exc:
            await session.rollback()
            raise HTTPException(
                status_code=502,
                detail=f"The fields were handed back to the providers, but the refresh failed: "
                f"{exc}. Retry with POST /api/media/{media_id}/refresh.",
            ) from exc
    return await load_media_detail(session, media_id, user.id, language)
