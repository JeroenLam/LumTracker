"""HTTP API: franchises of a work and the franchise-grouped library."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.franchise import service
from lumtracker.library import service as library_service
from lumtracker.library.released import units_out_for
from lumtracker.library.router import EntryOut, MediaSummary, attach_derived
from lumtracker.library.service import LibraryFilter, SortKey
from lumtracker.models import LibraryStatus, Media, MediaType, User
from lumtracker.modules import ModuleScope, narrow
from lumtracker.preferences.deps import TitlePreference
from lumtracker.preferences.service import localized_titles

router = APIRouter(prefix="/api", tags=["franchise"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class PartProgressOut(BaseModel):
    """The signed-in user's library state for one part."""

    entry_id: int
    status: LibraryStatus
    score: int | None
    progress: int
    progress_volumes: int | None


class FranchisePartOut(BaseModel):
    """One work of a franchise."""

    #: 1-based place in the watch/read order.
    position: int
    media: MediaSummary
    #: The media the franchise was requested for.
    is_current: bool
    #: ``null`` when the user does not track this part.
    library: PartProgressOut | None


class FranchiseOut(BaseModel):
    """A franchise in watch/read order, with the user's progress per part."""

    title: str
    parts: list[FranchisePartOut]
    #: Works in the franchise; larger than ``parts`` when ``truncated``.
    size: int
    #: The franchise exceeds the size cap and only the nearest works are listed.
    truncated: bool
    #: Parts the user tracks as completed.
    completed_parts: int


class FranchiseGroupOut(BaseModel):
    """A user's library entries of one franchise, in watch/read order."""

    #: Stable id of the franchise (the smallest media id in it).
    key: int
    title: str
    #: Works in the franchise, tracked or not.
    size: int
    entries: list[EntryOut]


class FranchisePage(BaseModel):
    """A page of franchise groups."""

    items: list[FranchiseGroupOut]
    #: Number of groups matching the filters (not entries).
    total: int
    limit: int
    offset: int


@router.get("/media/{media_id}/franchise", response_model=FranchiseOut)
async def get_franchise(
    media_id: int, session: DbSession, user: CurrentUser, language: TitlePreference
) -> FranchiseOut:
    """All works connected to this one (sequels, side stories, adaptations, ...) in order.

    A work without stored relations is a franchise of one. Each part carries the signed-in
    user's library status and progress.
    """
    if await session.get(Media, media_id) is None:
        raise HTTPException(status_code=404, detail="Media not found")
    franchise = await service.franchise_of(session, media_id)
    medias = {
        m.id: m for m in (await session.scalars(select(Media).where(Media.id.in_(franchise.parts))))
    }
    entries = await service.user_entries_by_media(session, user.id, franchise.parts)
    outs = await units_out_for(session, medias.values())
    parts: list[FranchisePartOut] = []
    for position, mid in enumerate(franchise.parts, start=1):
        entry = entries.get(mid)
        summary = MediaSummary.of(medias[mid], language)
        summary.units_out = outs.get(mid)
        parts.append(
            FranchisePartOut(
                position=position,
                media=summary,
                is_current=mid == media_id,
                library=PartProgressOut(
                    entry_id=entry.id,
                    status=entry.status,
                    score=entry.score,
                    progress=entry.progress,
                    progress_volumes=entry.progress_volumes,
                )
                if entry
                else None,
            )
        )
    return FranchiseOut(
        title=parts[0].media.title,
        parts=parts,
        size=franchise.size,
        truncated=franchise.truncated,
        completed_parts=sum(
            1 for p in parts if p.library and p.library.status == LibraryStatus.COMPLETED
        ),
    )


@router.get("/library/franchises", response_model=FranchisePage)
async def list_library_franchises(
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
) -> FranchisePage:
    """The library grouped by franchise; ``limit``/``offset`` count groups, not entries.

    Same filters and sort keys as ``GET /api/library`` (``sort=title`` uses the displayed
    title; the group title is the first part's displayed title). A group appears where its first
    matching entry would in the plain listing; entries inside a group follow franchise
    order. Works with no relations are groups of one.
    """
    desc = descending if descending is not None else sort != SortKey.TITLE
    entries, _ = await library_service.list_entries(
        session,
        user.id,
        LibraryFilter(
            narrow(scope, media_type),
            status,
            genre,
            q,
            sort,
            desc,
            None,
            0,
            language,
            hide_completed,
        ),
    )
    groups = await service.group_entries(session, entries)
    page = groups[offset : offset + limit]
    shown = await localized_titles(session, [g.title_media_id for g in page], language)
    items = [
        FranchiseGroupOut(
            key=g.key,
            title=shown.get(g.title_media_id, g.title),
            size=g.size,
            entries=[EntryOut.of(e, language) for e in g.entries],
        )
        for g in page
    ]
    await attach_derived(session, [e for g in items for e in g.entries])
    return FranchisePage(
        items=items,
        total=len(groups),
        limit=limit,
        offset=offset,
    )
