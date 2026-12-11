"""HTTP API: release calendar and new-units feed."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.calendar import service
from lumtracker.db import get_session
from lumtracker.library.router import MediaSummary
from lumtracker.models import UnitKind, User

router = APIRouter(prefix="/api", tags=["calendar"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class CalendarItem(BaseModel):
    """One unit releasing in the requested range."""

    unit_id: int
    media: MediaSummary
    kind: UnitKind
    season_number: int
    number: float
    title: str | None
    released_at: datetime
    consumed: bool


class CalendarOut(BaseModel):
    start: date
    end: date
    items: list[CalendarItem]


class FeedGroupOut(BaseModel):
    """New units of one media item and kind, collapsed into a number range."""

    media: MediaSummary
    kind: UnitKind
    count: int
    first_number: float
    last_number: float
    announced_at: datetime


class FeedOut(BaseModel):
    groups: list[FeedGroupOut]
    total_units: int
    #: Newest announcement among all matches; store it as the new "last visit" marker.
    latest: datetime | None


@router.get("/calendar", response_model=CalendarOut)
async def get_calendar(
    session: DbSession,
    user: CurrentUser,
    start: Annotated[date, Query(description="First day (UTC), inclusive")],
    end: Annotated[date, Query(description="Last day (UTC), inclusive")],
) -> CalendarOut:
    """Units of library media releasing between ``start`` and ``end`` (max 62 days)."""
    try:
        rows = await service.releases(session, user.id, start, end)
    except service.CalendarError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    items = [
        CalendarItem(
            unit_id=r.unit.id,
            media=MediaSummary.of(r.media),
            kind=r.unit.kind,
            season_number=r.unit.season_number,
            number=r.unit.number,
            title=r.unit.title,
            released_at=r.unit.released_at,  # type: ignore[arg-type]  # filtered non-null
            consumed=r.consumed,
        )
        for r in rows
    ]
    return CalendarOut(start=start, end=end, items=items)


@router.get("/feed/new", response_model=FeedOut)
async def get_new_feed(
    session: DbSession,
    user: CurrentUser,
    since: Annotated[datetime, Query(description="Only units announced after this instant")],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> FeedOut:
    """Units announced after ``since`` for library media, grouped per media and kind."""
    feed = await service.new_units(session, user.id, since, limit)
    return FeedOut(
        groups=[
            FeedGroupOut(
                media=MediaSummary.of(g.media),
                kind=g.kind,
                count=g.count,
                first_number=g.first_number,
                last_number=g.last_number,
                announced_at=g.announced_at,
            )
            for g in feed.groups
        ],
        total_units=feed.total_units,
        latest=feed.latest,
    )
