"""HTTP API for the signed-in user's library."""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date, datetime
from typing import Annotated, Any, Self

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Request, Response
from pydantic import BaseModel, Field, model_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.service import AggregationService
from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.library import relink, service
from lumtracker.library.released import latest_chapter_of, next_releases_for, units_out_for
from lumtracker.library.service import LibraryError, LibraryFilter, SortKey
from lumtracker.models import (
    CreditRole,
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
from lumtracker.modules import ModuleScope, narrow
from lumtracker.preferences.deps import TitlePreference
from lumtracker.providers import NotFound, ProviderConfigError, ProviderError, UnsupportedMediaType
from lumtracker.titles import TitleLanguage, display_title

router = APIRouter(prefix="/api/library", tags=["library"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]

_ERROR_STATUS = {
    "media_not_found": 404,
    "unit_not_found": 404,
    "already_in_library": 409,
    "target_in_library": 409,
    "season_not_found": 404,
}


def _http(exc: LibraryError) -> HTTPException:
    return HTTPException(status_code=_ERROR_STATUS.get(exc.code, 400), detail=exc.message)


# --- schemas -----------------------------------------------------------------------------


class NextReleaseOut(BaseModel):
    """The earliest future-dated unit of a media item (``docs/library.md``)."""

    released_at: datetime = Field(description="When it comes out (UTC)")
    unit_number: float
    season_number: int = Field(description="0 when the media has no real seasons")


class MediaSummary(BaseModel):
    """The slice of a media item shown in library listings."""

    id: int
    media_type: MediaType
    format: MediaFormat | None
    #: The title to show: the caller's ``title_language`` applied (see ``docs/titles.md``).
    title: str
    #: The title as stored (the provider's main title), whatever the preference.
    original_title: str
    release_status: ReleaseStatus
    #: Announced total (may be ahead of what is out, or unknown).
    unit_count: int | None
    #: Units that are out now: what progress and bars are measured against
    #: (``docs/library.md``). ``null`` when not computed or unknown; use ``unit_count`` then.
    units_out: int | None = None
    #: Highest chapter number a provider reports as released (manga only, decimals kept), with
    #: the provider that said so (``mangaupdates`` / ``mangadex``) and when it came out.
    latest_chapter: float | None = None
    latest_chapter_source: str | None = None
    latest_chapter_at: datetime | None = None
    #: Still being released (``release_status`` is ``releasing``).
    airing: bool = False
    #: Earliest future-dated unit; only filled where entries are listed (``attach_derived``).
    next_release: NextReleaseOut | None = None
    volume_count: int | None
    cover_url: str | None
    genres: list[str]
    #: Release year: the start date's year, else the season year; null when unknown.
    year: int | None = None
    #: Author names (the ``author`` credits, in order); empty when none. Shown for books.
    authors: list[str] = Field(default_factory=list)
    #: Publisher name (books); null otherwise.
    publisher: str | None = None

    @classmethod
    def of(cls, media: Media, language: TitleLanguage) -> Self:
        covers = {i.kind: i for i in media.images}
        cover = covers.get(ImageKind.COVER) or covers.get(ImageKind.POSTER)
        latest = latest_chapter_of(media) is not None
        return cls(
            id=media.id,
            media_type=media.media_type,
            format=media.format,
            title=display_title(media.titles, media.title, language),
            original_title=media.title,
            release_status=media.release_status,
            unit_count=media.unit_count,
            latest_chapter=latest_chapter_of(media),
            latest_chapter_source=media.latest_chapter_source if latest else None,
            latest_chapter_at=media.latest_chapter_at if latest else None,
            airing=media.release_status is ReleaseStatus.RELEASING,
            volume_count=media.volume_count,
            cover_url=cover.url if cover else None,
            genres=sorted(g.name for g in media.genres),
            year=media.start_date.year if media.start_date else media.season_year,
            authors=[c.creator.name for c in media.credits if c.role == CreditRole.AUTHOR],
            publisher=media.publisher,
        )


class SeasonSummaryOut(BaseModel):
    """One season of a series: size, the user's progress, score and first-release year."""

    season_number: int = Field(description="0 is the specials")
    unit_count: int
    completed_count: int
    state: service.SeasonState
    score: int | None = Field(description="The user's season score, 0-100")
    year: int | None = Field(description="Year of the earliest known release in the season")
    season_name: str | None = Field(
        default=None, description="The season's name (manual series), or null"
    )

    @classmethod
    def of(cls, s: service.SeasonSummary) -> Self:
        return cls(
            season_number=s.season_number,
            unit_count=s.unit_count,
            completed_count=s.completed_count,
            state=s.state,
            score=s.score,
            year=s.year,
            season_name=s.season_name,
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
    #: Per-season summary for series with real seasons (specials last); empty otherwise.
    seasons: list[SeasonSummaryOut] = Field(default_factory=list)
    #: Units out now minus the user's completed ones (never negative); ``null`` when the
    #: number of released units is unknown.
    behind: int | None = None

    @classmethod
    def of(cls, entry: LibraryEntry, language: TitleLanguage) -> Self:
        return cls(
            id=entry.id,
            media=MediaSummary.of(entry.media, language),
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


class SeasonScoreOut(BaseModel):
    """The user's own score of one season (0 = specials), on the canonical 0-100 scale."""

    season_number: int
    score: int


class SeasonScoreIn(BaseModel):
    """Body of ``PUT /{entry_id}/seasons/{season_number}/score``."""

    score: int = Field(ge=0, le=100, description="0-100")


class EntryDetail(EntryOut):
    """An entry plus the ids of the individual units marked consumed and its season scores."""

    completed_unit_ids: list[int]
    #: Per-season scores, independent of the overall ``score``.
    season_scores: list[SeasonScoreOut] = Field(default_factory=list)


class MarkSeason(BaseModel):
    """Body of ``POST /{entry_id}/seasons/{season_number}/units``."""

    completed: bool = True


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


class RelinkRequest(BaseModel):
    """Re-link an entry to another work: a known ``media_id`` or a provider reference.

    Exactly one form must be used. ``dry_run`` only reports what would happen; ``merge``
    is required when the user already tracks the target.
    """

    media_id: int | None = None
    provider: str | None = Field(default=None, min_length=1, max_length=32)
    external_id: str | None = Field(default=None, min_length=1, max_length=128)
    media_type: MediaType | None = None
    merge: bool = False
    dry_run: bool = False

    @model_validator(mode="after")
    def _exactly_one_reference(self) -> Self:
        external = (self.provider, self.external_id, self.media_type)
        if self.media_id is not None:
            if any(v is not None for v in external):
                raise ValueError("give either media_id or an external reference, not both")
        elif any(v is None for v in external):
            raise ValueError("give media_id, or all of provider, external_id and media_type")
        return self


class UnmappedUnitOut(BaseModel):
    """A consumed unit that has no counterpart on the new work."""

    kind: UnitKind
    season_number: int
    number: float
    title: str | None


class RelinkOut(BaseModel):
    """Outcome (or, for ``dry_run``, the preview) of a re-link."""

    dry_run: bool
    #: The user already tracks the target, so ``merge`` is needed to proceed.
    requires_merge: bool
    merged: bool
    source_media_id: int
    target: MediaSummary
    #: The user's pre-existing entry for the target, if any.
    target_entry_id: int | None
    units_mapped: int
    unmapped_units: list[UnmappedUnitOut]
    progress_before: int
    progress_after: int
    progress_clamped: bool
    #: The resulting entry; ``null`` for a dry run.
    entry: EntryDetail | None


class StatsOut(BaseModel):
    """Aggregate library numbers."""

    total: int
    by_status: dict[str, int]
    by_type: dict[str, int]
    mean_score: float | None
    units_consumed: dict[str, int]
    minutes_watched: int


# --- endpoints ---------------------------------------------------------------------------


async def _detail(
    session: AsyncSession, entry: LibraryEntry, language: TitleLanguage
) -> EntryDetail:
    ids = await service.unit_progress_ids(session, entry)
    scores = [
        SeasonScoreOut(season_number=r.season_number, score=r.score)
        for r in await service.season_scores(session, entry)
    ]
    out = EntryOut.of(entry, language)
    await attach_derived(session, [out])
    return EntryDetail(
        **out.model_dump(),
        completed_unit_ids=ids,
        season_scores=scores,
    )


async def attach_derived(session: AsyncSession, items: Sequence[EntryOut]) -> None:
    """Fill ``seasons``, ``behind``, ``media.units_out`` and ``media.next_release``.

    A constant number of batched queries, whatever the number of entries.
    """
    if not items:
        return
    rows = (
        await session.scalars(
            select(LibraryEntry).where(LibraryEntry.id.in_([i.id for i in items]))
        )
    ).unique()
    entries = rows.all()
    summaries = await service.season_summaries(session, entries)
    medias = {e.media_id: e.media for e in entries}.values()
    outs = await units_out_for(session, medias)
    upcoming = await next_releases_for(session, medias)
    for item in items:
        seasons = summaries.get(item.id, [])
        item.seasons = [SeasonSummaryOut.of(s) for s in seasons]
        out = outs.get(item.media.id)
        item.media.units_out = out
        nxt = upcoming.get(item.media.id)
        item.media.next_release = (
            NextReleaseOut(
                released_at=nxt.released_at,
                unit_number=nxt.unit_number,
                season_number=nxt.season_number,
            )
            if nxt
            else None
        )
        # Seasoned media count per-unit progress (specials ignored); the rest the counter.
        done = (
            sum(s.completed_count for s in seasons if s.season_number > 0)
            if seasons
            else item.progress
        )
        item.behind = None if out is None else max(0, out - done)


async def _owned(session: AsyncSession, user: User, entry_id: int) -> LibraryEntry:
    entry = await service.get_entry(session, user.id, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail="Library entry not found")
    return entry


@router.get("", response_model=Page)
async def list_library(
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
    scope: ModuleScope,
    media_type: MediaType | None = None,
    status: LibraryStatus | None = None,
    hide_completed: Annotated[
        bool, Query(description="Leave out completed entries (ignored when status is set)")
    ] = False,
    genre: Annotated[str | None, Query(max_length=64)] = None,
    q: Annotated[str | None, Query(max_length=200, description="Title search")] = None,
    sort: SortKey = SortKey.UPDATED,
    descending: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> Page:
    """List the library with filtering, title search, sorting and pagination.

    Titles are shown in the caller's ``title_language``; ``sort=title`` orders by that title.
    """
    # Titles read naturally ascending; dates, scores and progress newest/highest first.
    desc = descending if descending is not None else sort != SortKey.TITLE
    entries, total = await service.list_entries(
        session,
        user.id,
        LibraryFilter(
            narrow(scope, media_type),
            status,
            genre,
            q,
            sort,
            desc,
            limit,
            offset,
            language,
            hide_completed,
        ),
    )
    items = [EntryOut.of(e, language) for e in entries]
    await attach_derived(session, items)
    return Page(items=items, total=total, limit=limit, offset=offset)


@router.get("/stats", response_model=StatsOut)
async def library_stats(
    session: DbSession,
    user: CurrentUser,
    scope: ModuleScope,
    media_type: Annotated[
        MediaType | None,
        Query(alias="type", description="Count the statuses (and total) of this type only."),
    ] = None,
    status: Annotated[
        LibraryStatus | None,
        Query(description="Count the per-type numbers (`by_type`) of this status only."),
    ] = None,
) -> StatsOut:
    """Counts per status and type, mean score and consumption totals."""
    s = await service.stats(session, user.id, media_type, status, scope)
    return StatsOut(
        total=s.total,
        by_status=s.by_status,
        by_type=s.by_type,
        mean_score=s.mean_score,
        units_consumed=s.units_consumed,
        minutes_watched=s.minutes_watched,
    )


async def _materialize_ref(
    request: Request,
    session: AsyncSession,
    provider: str,
    external_id: str,
    media_type: MediaType,
    *,
    commit: bool,
) -> int:
    """Create (or reuse) the ``Media`` for an external reference; returns its id.

    With ``commit`` the fetched metadata is kept even if the caller's next step is rejected;
    without it the caller owns the transaction.
    """
    aggregation: AggregationService = request.app.state.aggregation
    try:
        result = await aggregation.materialize(session, provider.lower(), external_id, media_type)
        if commit:
            await session.commit()
    except NotFound as exc:
        await session.rollback()
        raise HTTPException(status_code=404, detail=f"Not found at {provider}") from exc
    except (ProviderConfigError, UnsupportedMediaType) as exc:
        await session.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except TimeoutError as exc:
        await session.rollback()
        raise HTTPException(status_code=504, detail=f"{provider} timed out") from exc
    except ProviderError as exc:
        await session.rollback()
        raise HTTPException(status_code=502, detail=f"{provider} failed: {exc}") from exc
    return result.media.id


async def _materialize(request: Request, session: AsyncSession, body: AddEntry) -> int:
    assert body.provider and body.external_id and body.media_type  # noqa: S101  (validated)
    return await _materialize_ref(
        request, session, body.provider, body.external_id, body.media_type, commit=True
    )


@router.post("", response_model=EntryDetail, status_code=201)
async def add_to_library(
    body: AddEntry,
    request: Request,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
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
    return await _detail(session, entry, language)


@router.get("/{entry_id}", response_model=EntryDetail)
async def get_entry(
    entry_id: int, session: DbSession, user: CurrentUser, language: TitlePreference
) -> EntryDetail:
    """One entry, including which units are marked consumed."""
    return await _detail(session, await _owned(session, user, entry_id), language)


@router.patch("/{entry_id}", response_model=EntryDetail)
async def update_entry(
    entry_id: int,
    body: EntryFields,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> EntryDetail:
    """Edit status, score, progress, dates or notes."""
    entry = await _owned(session, user, entry_id)
    try:
        out = (await units_out_for(session, [entry.media]))[entry.media_id]
        service.apply_changes(entry, entry.media, body.changes(), units_out=out)
        await service.sync_single_unit(session, entry)
    except LibraryError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return await _detail(session, entry, language)


@router.delete("/{entry_id}", status_code=204)
async def remove_entry(entry_id: int, session: DbSession, user: CurrentUser) -> Response:
    """Remove an item from the library (the media itself is kept)."""
    await service.delete_entry(session, await _owned(session, user, entry_id))
    await session.commit()
    return Response(status_code=204)


@router.put("/{entry_id}/seasons/{season_number}/score", response_model=EntryDetail)
async def set_season_score(
    entry_id: int,
    season_number: Annotated[int, Path(ge=0)],
    body: SeasonScoreIn,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> EntryDetail:
    """Rate one season (0 = specials); the overall entry score is untouched."""
    entry = await _owned(session, user, entry_id)
    try:
        await service.set_season_score(session, entry, season_number, body.score)
    except LibraryError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return await _detail(session, entry, language)


@router.delete("/{entry_id}/seasons/{season_number}/score", status_code=204)
async def clear_season_score(
    entry_id: int, season_number: Annotated[int, Path(ge=0)], session: DbSession, user: CurrentUser
) -> Response:
    """Remove the score of one season (idempotent)."""
    entry = await _owned(session, user, entry_id)
    await service.clear_season_score(session, entry, season_number)
    await session.commit()
    return Response(status_code=204)


@router.post("/{entry_id}/seasons/{season_number}/units", response_model=MarkResult)
async def mark_season(
    entry_id: int,
    season_number: Annotated[int, Path(ge=0)],
    body: MarkSeason,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> MarkResult:
    """Mark a whole season (0 = specials) watched, or un-watched with ``completed: false``."""
    entry = await _owned(session, user, entry_id)
    try:
        changed = await service.mark_season(session, entry, season_number, completed=body.completed)
    except LibraryError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return MarkResult(changed=changed, entry=await _detail(session, entry, language))


@router.post("/{entry_id}/units", response_model=MarkResult)
async def mark_units(
    entry_id: int, body: MarkUnits, session: DbSession, user: CurrentUser, language: TitlePreference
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
    return MarkResult(changed=changed, entry=await _detail(session, entry, language))


@router.post("/{entry_id}/relink", response_model=RelinkOut)
async def relink_entry(
    entry_id: int,
    body: RelinkRequest,
    request: Request,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> RelinkOut:
    """Fix a wrong match: point the entry at a different work, keeping the user's data.

    The target is materialised (if given by provider reference), the entry's progress is
    remapped by unit identity, and units that cannot be mapped are listed in the response.
    If the user already tracks the target the call answers ``409`` unless ``merge`` is set.
    With ``dry_run`` nothing is changed and the response describes the outcome. All of it
    happens in a single transaction.
    """
    entry = await _owned(session, user, entry_id)
    if body.media_id is not None:
        target = await session.get(Media, body.media_id)
        if target is None:
            raise HTTPException(status_code=404, detail="Media not found")
        target_id = target.id
    else:
        assert body.provider and body.external_id and body.media_type  # noqa: S101  (validated)
        target_id = await _materialize_ref(
            request, session, body.provider, body.external_id, body.media_type, commit=False
        )
        target = await session.get(Media, target_id)
        assert target is not None  # noqa: S101
    requires_merge = await relink.find_conflict(session, entry, target_id) is not None
    try:
        report = await relink.relink_entry(
            session, entry, target, merge=body.merge or (body.dry_run and requires_merge)
        )
    except LibraryError as exc:
        await session.rollback()
        raise _http(exc) from exc
    summary = MediaSummary.of(target, language)
    summary.units_out = (await units_out_for(session, [target]))[target.id]
    detail = None if body.dry_run else await _detail(session, report.entry, language)
    out = RelinkOut(
        dry_run=body.dry_run,
        requires_merge=requires_merge,
        merged=report.merged,
        source_media_id=report.source_media_id,
        target=summary,
        target_entry_id=report.target_entry_id,
        units_mapped=report.units_mapped,
        unmapped_units=[
            UnmappedUnitOut(
                kind=u.kind, season_number=u.season_number, number=u.number, title=u.title
            )
            for u in report.unmapped_units
        ],
        progress_before=report.progress_before,
        progress_after=report.progress_after,
        progress_clamped=report.progress_clamped,
        entry=detail,
    )
    if body.dry_run:
        await session.rollback()
    else:
        await session.commit()
    return out
