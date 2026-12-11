"""HTTP API for the signed-in user's library."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated, Any, Self

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.service import AggregationService
from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.library import service
from lumtracker.library.service import LibraryError, LibraryFilter, SortKey
from lumtracker.models import (
    ImageKind,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaFormat,
    MediaType,
    ReleaseStatus,
    UnitKind,
    User,
)
from lumtracker.providers import NotFound, ProviderConfigError, ProviderError, UnsupportedMediaType

router = APIRouter(prefix="/api/library", tags=["library"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]

_ERROR_STATUS = {
    "media_not_found": 404,
    "unit_not_found": 404,
    "already_in_library": 409,
}


def _http(exc: LibraryError) -> HTTPException:
    return HTTPException(status_code=_ERROR_STATUS.get(exc.code, 400), detail=exc.message)


# --- schemas -----------------------------------------------------------------------------


class MediaSummary(BaseModel):
    """The slice of a media item shown in library listings."""

    id: int
    media_type: MediaType
    format: MediaFormat | None
    title: str
    release_status: ReleaseStatus
    unit_count: int | None
    volume_count: int | None
    cover_url: str | None
    genres: list[str]

    @classmethod
    def of(cls, media: Media) -> Self:
        covers = {i.kind: i for i in media.images}
        cover = covers.get(ImageKind.COVER) or covers.get(ImageKind.POSTER)
        return cls(
            id=media.id,
            media_type=media.media_type,
            format=media.format,
            title=media.title,
            release_status=media.release_status,
            unit_count=media.unit_count,
            volume_count=media.volume_count,
            cover_url=cover.url if cover else None,
            genres=sorted(g.name for g in media.genres),
        )


class EntryOut(BaseModel):
    """A library entry with its media summary."""

    id: int
    media: MediaSummary
    status: LibraryStatus
    score: int | None
    progress: int
    progress_volumes: int | None
    repeat_count: int
    started_on: date | None
    completed_on: date | None
    notes: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, entry: LibraryEntry) -> Self:
        return cls(
            id=entry.id,
            media=MediaSummary.of(entry.media),
            status=entry.status,
            score=entry.score,
            progress=entry.progress,
            progress_volumes=entry.progress_volumes,
            repeat_count=entry.repeat_count,
            started_on=entry.started_on,
            completed_on=entry.completed_on,
            notes=entry.notes,
            created_at=entry.created_at,
            updated_at=entry.updated_at,
        )


class EntryDetail(EntryOut):
    """An entry plus the ids of the individual units marked consumed."""

    completed_unit_ids: list[int]


class Page(BaseModel):
    """A page of library entries."""

    items: list[EntryOut]
    total: int
    limit: int
    offset: int


class EntryFields(BaseModel):
    """Fields a user may set on an entry."""

    status: LibraryStatus | None = None
    score: int | None = Field(default=None, ge=0, le=100, description="0-100")
    progress: int | None = Field(default=None, ge=0)
    progress_volumes: int | None = Field(default=None, ge=0)
    repeat_count: int | None = Field(default=None, ge=0)
    started_on: date | None = None
    completed_on: date | None = None
    notes: str | None = Field(default=None, max_length=10_000)

    def changes(self) -> dict[str, Any]:
        """Only the fields the client sent; null clears the nullable ones."""
        sent = self.model_dump(exclude_unset=True)
        # status / progress / repeat_count are never NULL in the database.
        return {k: v for k, v in sent.items() if v is not None or k not in _NOT_NULLABLE}


_NOT_NULLABLE = {"status", "progress", "repeat_count"}


class AddEntry(EntryFields):
    """Add a media item to the library.

    Give either ``media_id`` (an item LumTracker already has) or an external reference
    (``provider`` + ``external_id`` + ``media_type``), which is materialised first. Exactly
    one of the two forms must be used.
    """

    media_id: int | None = None
    provider: str | None = Field(default=None, min_length=1, max_length=32)
    external_id: str | None = Field(default=None, min_length=1, max_length=128)
    media_type: MediaType | None = None

    @model_validator(mode="after")
    def _exactly_one_reference(self) -> Self:
        external = (self.provider, self.external_id, self.media_type)
        if self.media_id is not None:
            if any(v is not None for v in external):
                raise ValueError("give either media_id or an external reference, not both")
        elif any(v is None for v in external):
            raise ValueError("give media_id, or all of provider, external_id and media_type")
        return self

    def changes(self) -> dict[str, Any]:
        """Entry fields only (the reference fields are not entry columns)."""
        return {
            k: v
            for k, v in super().changes().items()
            if k not in ("media_id", "provider", "external_id", "media_type")
        }


class MarkUnits(BaseModel):
    """Mark units consumed or not, by id or by "everything up to number N"."""

    unit_ids: list[int] | None = Field(default=None, max_length=5000)
    through_number: float | None = Field(default=None, ge=0)
    kind: UnitKind | None = None
    completed: bool = True


class MarkResult(BaseModel):
    """Outcome of a bulk unit marking."""

    changed: int
    entry: EntryDetail


class StatsOut(BaseModel):
    """Aggregate library numbers."""

    total: int
    by_status: dict[str, int]
    by_type: dict[str, int]
    mean_score: float | None
    units_consumed: dict[str, int]
    minutes_watched: int


# --- endpoints ---------------------------------------------------------------------------


async def _detail(session: AsyncSession, entry: LibraryEntry) -> EntryDetail:
    ids = await service.unit_progress_ids(session, entry)
    return EntryDetail(**EntryOut.of(entry).model_dump(), completed_unit_ids=ids)


async def _owned(session: AsyncSession, user: User, entry_id: int) -> LibraryEntry:
    entry = await service.get_entry(session, user.id, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Library entry not found")
    return entry


@router.get("", response_model=Page)
async def list_library(
    session: DbSession,
    user: CurrentUser,
    media_type: MediaType | None = None,
    status: LibraryStatus | None = None,
    genre: Annotated[str | None, Query(max_length=64)] = None,
    q: Annotated[str | None, Query(max_length=200, description="Title search")] = None,
    sort: SortKey = SortKey.UPDATED,
    descending: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page:
    """List the library with filtering, title search, sorting and pagination."""
    # Titles read naturally ascending; dates, scores and progress newest/highest first.
    desc = descending if descending is not None else sort != SortKey.TITLE
    entries, total = await service.list_entries(
        session,
        user.id,
        LibraryFilter(media_type, status, genre, q, sort, desc, limit, offset),
    )
    return Page(items=[EntryOut.of(e) for e in entries], total=total, limit=limit, offset=offset)


@router.get("/stats", response_model=StatsOut)
async def library_stats(session: DbSession, user: CurrentUser) -> StatsOut:
    """Counts per status and type, mean score and consumption totals."""
    s = await service.stats(session, user.id)
    return StatsOut(
        total=s.total,
        by_status=s.by_status,
        by_type=s.by_type,
        mean_score=s.mean_score,
        units_consumed=s.units_consumed,
        minutes_watched=s.minutes_watched,
    )


async def _materialize(request: Request, session: AsyncSession, body: AddEntry) -> int:
    """Create (or reuse) the ``Media`` for an external reference; returns its id."""
    assert body.provider and body.external_id and body.media_type  # noqa: S101  (validated)
    aggregation: AggregationService = request.app.state.aggregation
    try:
        result = await aggregation.materialize(
            session, body.provider.lower(), body.external_id, body.media_type
        )
        await session.commit()  # keep the fetched metadata even if the entry is rejected
    except NotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=f"Not found at {body.provider}") from exc
    except (ProviderConfigError, UnsupportedMediaType) as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        await session.rollback()
        raise HTTPException(status_code=504, detail=f"{body.provider} timed out") from exc
    except ProviderError as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=f"{body.provider} failed: {exc}") from exc
    return result.media.id


@router.post("", response_model=EntryDetail, status_code=201)
async def add_to_library(
    body: AddEntry, request: Request, session: DbSession, user: CurrentUser
) -> EntryDetail:
    """Add a media item to the library, by local id or by provider reference."""
    media_id = body.media_id
    if media_id is None:
        assert body.provider and body.external_id and body.media_type  # noqa: S101  (validated)
        media_id = await _materialize(request, session, body)
    try:
        entry = await service.add_entry(session, user.id, media_id, body.changes())
    except LibraryError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return await _detail(session, entry)


@router.get("/{entry_id}", response_model=EntryDetail)
async def get_entry(entry_id: int, session: DbSession, user: CurrentUser) -> EntryDetail:
    """One entry, including which units are marked consumed."""
    return await _detail(session, await _owned(session, user, entry_id))


@router.patch("/{entry_id}", response_model=EntryDetail)
async def update_entry(
    entry_id: int, body: EntryFields, session: DbSession, user: CurrentUser
) -> EntryDetail:
    """Edit status, score, progress, dates or notes."""
    entry = await _owned(session, user, entry_id)
    try:
        service.apply_changes(entry, entry.media, body.changes())
        await service.sync_single_unit(session, entry)
    except LibraryError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return await _detail(session, entry)


@router.delete("/{entry_id}", status_code=204)
async def remove_entry(entry_id: int, session: DbSession, user: CurrentUser) -> Response:
    """Remove an item from the library (the media itself is kept)."""
    await service.delete_entry(session, await _owned(session, user, entry_id))
    await session.commit()
    return Response(status_code=204)


@router.post("/{entry_id}/units", response_model=MarkResult)
async def mark_units(
    entry_id: int, body: MarkUnits, session: DbSession, user: CurrentUser
) -> MarkResult:
    """Bulk mark episodes/chapters/volumes as consumed (or un-consume them)."""
    entry = await _owned(session, user, entry_id)
    try:
        changed = await service.mark_units(
            session,
            entry,
            unit_ids=body.unit_ids,
            through_number=body.through_number,
            kind=body.kind,
            completed=body.completed,
        )
    except LibraryError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return MarkResult(changed=changed, entry=await _detail(session, entry))
