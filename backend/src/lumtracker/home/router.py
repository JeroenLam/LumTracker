"""HTTP API: the "Continue watching" home page."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.calendar import service as calendar_service
from lumtracker.calendar.router import CalendarItem, FeedGroupOut, FeedOut
from lumtracker.db import get_session
from lumtracker.home import service
from lumtracker.library.router import EntryOut, MediaSummary, attach_derived
from lumtracker.models import UnitKind, User
from lumtracker.models.types import utcnow
from lumtracker.modules import ModuleScope
from lumtracker.preferences.deps import TitlePreference
from lumtracker.titles import TitleLanguage

router = APIRouter(prefix="/api/home", tags=["home"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]

#: Without an explicit ``since``, "new" looks this far back.
DEFAULT_SINCE_DAYS = 7
NEW_GROUPS_LIMIT = 10
UPCOMING_LIMIT = 30


class NextUnitOut(BaseModel):
    """The unit to consume next."""

    unit_id: int
    kind: UnitKind
    season_number: int = Field(description="0 when the media has no seasons")
    number: float
    title: str | None
    #: ``null`` when the release date is unknown (such a unit counts as out).
    released_at: datetime | None


class ContinueItem(BaseModel):
    """One entry to pick up again."""

    entry: EntryOut
    #: The first unit left to consume; ``null`` when the media has no known units.
    next_unit: NextUnitOut | None
    #: ``progress`` after consuming the next unit (``entry.progress + 1``): what +1 sends.
    next_progress: int
    #: Released units not consumed yet (0 when the total is unknown).
    behind: int


class HomeOut(BaseModel):
    """Everything the home page shows, in one response."""

    model_config = ConfigDict(populate_by_name=True)

    #: 0 for a brand-new user (the page then points at adding something).
    entry_count: int
    continue_: list[ContinueItem] = Field(alias="continue")
    new_since: FeedOut
    upcoming: list[CalendarItem]
    planned: list[EntryOut]


@router.get("", response_model=HomeOut, response_model_by_alias=True)
async def get_home(
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
    scope: ModuleScope,
    limit: Annotated[
        int, Query(ge=1, le=50, description="Most entries in `continue`, per media type")
    ] = 12,
    since: Annotated[
        datetime | None, Query(description="Units announced after this instant (default 7 days)")
    ] = None,
    planned_limit: Annotated[int, Query(ge=1, le=20)] = 6,
) -> HomeOut:
    """The signed-in user's home page: continue, new since last visit, coming up, planned.

    With ``module`` every section (and ``entry_count``) only covers that module's media types.
    """
    now = utcnow()
    rows = await service.continue_watching(session, user.id, limit, now=now, scope=scope)
    planned = await service.planned(session, user.id, planned_limit, scope)
    feed = await calendar_service.new_units(
        session, user.id, since or now - timedelta(days=DEFAULT_SINCE_DAYS), NEW_GROUPS_LIMIT, scope
    )
    upcoming = await service.upcoming(session, user.id, UPCOMING_LIMIT, now=now, scope=scope)

    entries = [EntryOut.of(r.entry, language) for r in rows]
    planned_out = [EntryOut.of(e, language) for e in planned]
    await attach_derived(session, [*entries, *planned_out])
    return HomeOut.model_validate(
        {
            "entry_count": await service.entry_total(session, user.id, scope),
            "continue": [_continue_item(r, out) for r, out in zip(rows, entries, strict=True)],
            "new_since": _feed_out(feed, language),
            "upcoming": [_calendar_item(r, language) for r in upcoming],
            "planned": planned_out,
        }
    )


def _continue_item(row: service.ContinueRow, entry: EntryOut) -> ContinueItem:
    unit = row.next_unit
    return ContinueItem(
        entry=entry,
        next_unit=NextUnitOut(
            unit_id=unit.unit_id,
            kind=UnitKind(unit.kind),
            season_number=unit.season_number,
            number=unit.number,
            title=unit.title,
            released_at=unit.released_at,
        )
        if unit
        else None,
        next_progress=row.next_progress,
        behind=row.behind,
    )


def _feed_out(feed: calendar_service.Feed, language: TitleLanguage) -> FeedOut:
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


def _calendar_item(row: calendar_service.CalendarRow, language: TitleLanguage) -> CalendarItem:
    unit = row.unit
    assert unit.released_at is not None  # filtered by the query
    return CalendarItem(
        unit_id=unit.id,
        media=MediaSummary.of(row.media, language),
        kind=unit.kind,
        season_number=unit.season_number,
        number=unit.number,
        title=unit.title,
        released_at=unit.released_at,
        consumed=row.consumed,
    )
