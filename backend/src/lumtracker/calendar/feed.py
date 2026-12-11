"""Subscribable iCalendar feed: per-user feed token and the feed document.

The token is the *only* credential of ``GET /api/calendar.ics`` and grants nothing else.
It is a random 256-bit value stored as a SHA-256 digest; the plaintext exists only in the
response that creates or rotates it. Calendar apps cannot send headers or cookies, so the
token travels in the URL; that is why it is single-purpose, revocable, and never logged.
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.tokens import hash_token
from lumtracker.calendar import ical, service
from lumtracker.models import CalendarFeedToken, UnitKind, User
from lumtracker.models.types import utcnow
from lumtracker.titles import DEFAULT_TITLE_LANGUAGE, TitleLanguage, display_title

TOKEN_PREFIX = "lcal_"
#: How far back and forward the feed reaches, so recent releases stay visible.
PAST_DAYS = 14
FUTURE_DAYS = 365


def new_feed_token() -> str:
    """A fresh 256-bit feed token (the prefix helps secret scanners)."""
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


async def get_token_row(session: AsyncSession, user_id: int) -> CalendarFeedToken | None:
    """The user's feed token record (never the plaintext), if feeds are enabled."""
    return (
        await session.execute(select(CalendarFeedToken).where(CalendarFeedToken.user_id == user_id))
    ).scalar_one_or_none()


async def rotate_token(session: AsyncSession, user_id: int) -> tuple[str, CalendarFeedToken]:
    """Create or replace the user's token; returns the plaintext (shown once) and the record."""
    token = new_feed_token()
    row = await get_token_row(session, user_id)
    if row is None:
        row = CalendarFeedToken(user_id=user_id, token_hash=hash_token(token))
        session.add(row)
    else:
        row.token_hash = hash_token(token)
        row.created_at = utcnow()
    await session.flush()
    return token, row


async def revoke_token(session: AsyncSession, user_id: int) -> None:
    """Delete the user's token; the old URL stops working immediately."""
    await session.execute(delete(CalendarFeedToken).where(CalendarFeedToken.user_id == user_id))


async def user_for_token(session: AsyncSession, token: str | None) -> User | None:
    """The active user owning ``token``, else ``None`` (every failure looks the same)."""
    digest = hash_token(token or "")
    row = (
        await session.execute(
            select(CalendarFeedToken, User)
            .join(User, User.id == CalendarFeedToken.user_id)
            .where(CalendarFeedToken.token_hash == digest)
        )
    ).first()
    if row is None:
        return None
    stored, user = row
    # The lookup is by digest of a 256-bit secret; the explicit constant-time comparison keeps
    # the check independent of how the database compares strings.
    if not hmac.compare_digest(stored.token_hash, digest) or not user.is_active:
        return None
    return user


def _summary(media_title: str, kind: UnitKind, season: int, number: float) -> str:
    n = f"{number:g}"
    label = {UnitKind.EPISODE: "Episode", UnitKind.CHAPTER: "Chapter", UnitKind.VOLUME: "Volume"}
    if kind not in label:  # e.g. a film: the title says it all
        return media_title
    prefix = f"S{season} " if season else ""
    return f"{media_title}: {prefix}{label[kind]} {n}"


async def build_feed(
    session: AsyncSession,
    user_id: int,
    now: datetime | None = None,
    language: TitleLanguage = DEFAULT_TITLE_LANGUAGE,
) -> str:
    """The user's upcoming (and last two weeks') releases as an iCalendar document.

    Titles follow ``language``: the feed owner's ``title_language``.
    """
    now = now or utcnow()
    rows = await service.releases_between(
        session, user_id, now - timedelta(days=PAST_DAYS), now + timedelta(days=FUTURE_DAYS)
    )
    events = []
    for r in rows:
        assert r.unit.released_at is not None  # filtered by the query
        title = r.unit.title
        shown = display_title(r.media.titles, r.media.title, language)
        events.append(
            ical.Event(
                uid=f"unit-{r.unit.id}@lumtracker",
                start=r.unit.released_at,
                summary=_summary(shown, r.unit.kind, r.unit.season_number, r.unit.number),
                description=(title or "")
                + ("\n" if title else "")
                + f"Tracked in LumTracker: {shown}",
                stamp=r.unit.first_seen_at,
                duration=(
                    timedelta(minutes=r.unit.duration_minutes) if r.unit.duration_minutes else None
                ),
            )
        )
    return ical.render_calendar(
        events, name="LumTracker releases", description="Upcoming releases of your tracked media"
    )


def etag_for(body: str) -> str:
    """Strong validator for a feed body."""
    return '"' + hashlib.sha256(body.encode()).hexdigest()[:32] + '"'
