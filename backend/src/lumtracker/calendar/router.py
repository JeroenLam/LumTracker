"""HTTP API: release calendar and new-units feed."""

from __future__ import annotations

from datetime import date, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user, public
from lumtracker.calendar import feed, service
from lumtracker.db import get_session
from lumtracker.library.router import MediaSummary
from lumtracker.models import CalendarFeedToken, UnitKind, User
from lumtracker.modules import ModuleScope
from lumtracker.preferences.deps import TitlePreference
from lumtracker.preferences.service import get_title_language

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
    language: TitlePreference,
    scope: ModuleScope,
    start: Annotated[date, Query(description="First day (UTC), inclusive")],
    end: Annotated[date, Query(description="Last day (UTC), inclusive")],
) -> CalendarOut:
    """Units of library media releasing between ``start`` and ``end`` (max 62 days)."""
    try:
        rows = await service.releases(session, user.id, start, end, scope)
    except service.CalendarError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    items = [
        CalendarItem(
            unit_id=r.unit.id,
            media=MediaSummary.of(r.media, language),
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
    language: TitlePreference,
    scope: ModuleScope,
    since: Annotated[datetime, Query(description="Only units announced after this instant")],
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> FeedOut:
    """Units announced after ``since`` for library media, grouped per media and kind."""
    feed = await service.new_units(session, user.id, since, limit, scope)
    return FeedOut(
        groups=[
            FeedGroupOut(
                media=MediaSummary.of(g.media, language),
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


# --- subscribable iCalendar feed -------------------------------------------------------------

FEED_PATH = "/api/calendar.ics"
#: Calendar apps poll on their own schedule; let them (and proxies) reuse a response briefly.
FEED_CACHE_CONTROL = "private, max-age=900"


class FeedStatus(BaseModel):
    """Whether the user's calendar feed is enabled (the URL is never retrievable later)."""

    enabled: bool
    created_at: datetime | None


class FeedCreated(FeedStatus):
    """Response that creates or rotates the token: the only time the URL is revealed."""

    token: str
    #: Path plus query of the feed; prepend the site origin to get the subscribable URL.
    path: str


def _status(row: CalendarFeedToken | None) -> FeedStatus:
    return FeedStatus(enabled=row is not None, created_at=row.created_at if row else None)


@router.get("/calendar/feed", response_model=FeedStatus)
async def get_feed_status(session: DbSession, user: CurrentUser) -> FeedStatus:
    """Whether the signed-in user has an active calendar feed token."""
    return _status(await feed.get_token_row(session, user.id))


@router.post("/calendar/feed", response_model=FeedCreated)
async def rotate_feed_token(session: DbSession, user: CurrentUser) -> FeedCreated:
    """Create the feed token, or replace it (the previous URL stops working at once)."""
    token, row = await feed.rotate_token(session, user.id)
    await session.commit()
    status = _status(row)
    return FeedCreated(
        enabled=True, created_at=status.created_at, token=token, path=f"{FEED_PATH}?token={token}"
    )


@router.delete("/calendar/feed", status_code=204)
async def revoke_feed_token(session: DbSession, user: CurrentUser) -> Response:
    """Disable the feed: the URL answers 404 from now on."""
    await feed.revoke_token(session, user.id)
    await session.commit()
    return Response(status_code=204)


@router.get("/calendar.ics", response_class=Response)
@public
async def get_calendar_feed(
    session: DbSession,
    token: Annotated[str | None, Query(description="Per-user feed token")] = None,
    if_none_match: Annotated[str | None, Header()] = None,
) -> Response:
    """iCalendar feed of upcoming releases for the token owner's library.

    Public by design (calendar apps cannot authenticate): the feed token is the credential.
    A missing, wrong, revoked or rotated token (or a deactivated user) gives the same
    ``404``. Supports ``ETag`` / ``If-None-Match`` (``304``); the token is never logged.
    """
    user = await feed.user_for_token(session, token)
    if user is None:
        raise HTTPException(status_code=404, detail="Not found")
    language = await get_title_language(session, user.id)  # the feed owner's, not a viewer's
    body = await feed.build_feed(session, user.id, language=language)
    etag = feed.etag_for(body)
    headers = {
        "ETag": etag,
        "Cache-Control": FEED_CACHE_CONTROL,
        "Referrer-Policy": "no-referrer",
        "X-Content-Type-Options": "nosniff",
    }
    if if_none_match and etag in {v.strip().removeprefix("W/") for v in if_none_match.split(",")}:
        return Response(status_code=304, headers=headers)
    return Response(
        content=body,
        media_type="text/calendar; charset=utf-8",
        headers={**headers, "Content-Disposition": 'inline; filename="lumtracker.ics"'},
    )
