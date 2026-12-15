"""HTTP API: library statistics."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import MediaType, User
from lumtracker.modules import ModuleScope
from lumtracker.preferences.deps import TitlePreference
from lumtracker.stats import service

router = APIRouter(prefix="/api", tags=["stats"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class StatCountOut(BaseModel):
    """A labelled count (status, genre, score bucket, studio, ...)."""

    key: str
    count: int


class StatActivityOut(BaseModel):
    """Units consumed in one period (month for a year view, year for all time)."""

    period: str
    units: int
    minutes: int


class StatTotalsOut(BaseModel):
    entries: int
    episodes_watched: int
    chapters_read: int
    #: Pages read (books: the progress counter of the entries).
    pages_read: int
    minutes_watched: int
    #: Mean of the scored entries, canonical 0-100 scale.
    mean_score: float | None
    #: Books finished in scope (status completed, dated in the period with ``year``).
    books_finished: int


class StatTopRatedOut(BaseModel):
    media_id: int
    title: str
    score: int


class StatBookActivityOut(BaseModel):
    """Books finished and pages read in one period (month for a year view, year otherwise)."""

    period: str
    finished: int
    pages: int


class StatBookRefOut(BaseModel):
    media_id: int
    title: str
    #: Page count of the book.
    pages: int


class StatReadingOut(BaseModel):
    """A book being read: ``pages_left`` is null when the page count is unknown."""

    media_id: int
    title: str
    progress: int
    pages: int | None
    pages_left: int | None


class StatBooksOut(BaseModel):
    """Book figures (media type ``book``); empty when no books are in scope."""

    #: Books finished and pages read per period (12 months with ``year``, else per year).
    activity: list[StatBookActivityOut]
    #: Ten buckets ("1".."10") of the scores of finished books.
    rating_distribution: list[StatCountOut]
    #: Mean score of the scored finished books, canonical 0-100 scale.
    mean_rating: float | None
    longest: StatBookRefOut | None
    shortest: StatBookRefOut | None
    #: Mean page count of the finished books with a known page count.
    average_pages: float | None
    #: Authors (``author`` credits) and genres of the finished books, top ten.
    top_authors: list[StatCountOut]
    top_genres: list[StatCountOut]
    #: Books being read (status current or repeating), before the list is capped.
    reading_count: int
    currently_reading: list[StatReadingOut]


class StatBookRecapOut(BaseModel):
    finished: int
    top_genre: str | None
    highest_rated: StatTopRatedOut | None
    #: "YYYY-MM" with the most pages read.
    busiest_month: str | None


class StatRecapOut(BaseModel):
    completed_titles: int
    top_genre: str | None
    highest_rated: StatTopRatedOut | None
    busiest_month: str | None
    books: StatBookRecapOut


class StatCategoryOut(BaseModel):
    """Summary of one media type, independent of the ``type`` filter."""

    media_type: MediaType
    entries: int
    #: Episodes, films, chapters and pages consumed.
    units: int
    minutes: int
    #: Canonical 0-100 scale.
    mean_score: float | None


class UserStatsOut(BaseModel):
    year: int | None
    media_type: MediaType | None
    #: One item per media type, scoped by ``year`` only (not by ``type``).
    categories: list[StatCategoryOut]
    #: Years with any activity, newest first (for the year picker).
    available_years: list[int]
    totals: StatTotalsOut
    activity: list[StatActivityOut]
    statuses: list[StatCountOut]
    media_types: list[StatCountOut]
    genres: list[StatCountOut]
    #: Ten buckets ("1".."10"): score 0-10 is bucket 1, 91-100 bucket 10.
    scores: list[StatCountOut]
    studios: list[StatCountOut]
    authors: list[StatCountOut]
    books: StatBooksOut
    #: Only present when ``year`` is given.
    recap: StatRecapOut | None


def _counts(items: list[service.Count]) -> list[StatCountOut]:
    return [StatCountOut(key=c.key, count=c.count) for c in items]


def _books_out(b: service.Books) -> StatBooksOut:
    return StatBooksOut(
        activity=[
            StatBookActivityOut(period=a.period, finished=a.finished, pages=a.pages)
            for a in b.activity
        ],
        rating_distribution=_counts(b.rating_distribution),
        mean_rating=b.mean_rating,
        longest=(
            StatBookRefOut(
                media_id=b.longest.media_id, title=b.longest.title, pages=b.longest.pages
            )
            if b.longest
            else None
        ),
        shortest=(
            StatBookRefOut(
                media_id=b.shortest.media_id, title=b.shortest.title, pages=b.shortest.pages
            )
            if b.shortest
            else None
        ),
        average_pages=b.average_pages,
        top_authors=_counts(b.top_authors),
        top_genres=_counts(b.top_genres),
        reading_count=b.reading_count,
        currently_reading=[
            StatReadingOut(
                media_id=r.media_id,
                title=r.title,
                progress=r.progress,
                pages=r.pages,
                pages_left=r.pages_left,
            )
            for r in b.currently_reading
        ],
    )


@router.get("/stats", response_model=UserStatsOut)
async def get_stats(
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
    scope: ModuleScope,
    year: Annotated[
        int | None, Query(ge=1900, le=2200, description="Limit to this calendar year (UTC)")
    ] = None,
    type: Annotated[  # noqa: A002
        MediaType | None, Query(description="Limit every figure to this media type")
    ] = None,
) -> UserStatsOut:
    """Statistics of the signed-in user's library, all time or for one ``year`` (with a recap)."""
    s = await service.compute(session, user.id, year, language, type, scope)
    return UserStatsOut(
        year=s.year,
        media_type=MediaType(s.media_type) if s.media_type else None,
        categories=[
            StatCategoryOut(
                media_type=MediaType(c.media_type),
                entries=c.entries,
                units=c.units,
                minutes=c.minutes,
                mean_score=c.mean_score,
            )
            for c in s.categories
        ],
        available_years=s.available_years,
        totals=StatTotalsOut(
            entries=s.totals.entries,
            episodes_watched=s.totals.episodes_watched,
            chapters_read=s.totals.chapters_read,
            pages_read=s.totals.pages_read,
            minutes_watched=s.totals.minutes_watched,
            mean_score=s.totals.mean_score,
            books_finished=s.totals.books_finished,
        ),
        activity=[
            StatActivityOut(period=a.period, units=a.units, minutes=a.minutes) for a in s.activity
        ],
        statuses=_counts(s.statuses),
        media_types=_counts(s.media_types),
        genres=_counts(s.genres),
        scores=_counts(s.scores),
        studios=_counts(s.studios),
        authors=_counts(s.authors),
        books=_books_out(s.books),
        recap=(
            StatRecapOut(
                completed_titles=s.recap.completed_titles,
                top_genre=s.recap.top_genre,
                highest_rated=(
                    StatTopRatedOut(
                        media_id=s.recap.highest_rated.media_id,
                        title=s.recap.highest_rated.title,
                        score=s.recap.highest_rated.score,
                    )
                    if s.recap.highest_rated
                    else None
                ),
                busiest_month=s.recap.busiest_month,
                books=StatBookRecapOut(
                    finished=s.recap.books.finished,
                    top_genre=s.recap.books.top_genre,
                    highest_rated=(
                        StatTopRatedOut(
                            media_id=s.recap.books.highest_rated.media_id,
                            title=s.recap.books.highest_rated.title,
                            score=s.recap.books.highest_rated.score,
                        )
                        if s.recap.books.highest_rated
                        else None
                    ),
                    busiest_month=s.recap.books.busiest_month,
                ),
            )
            if s.recap
            else None
        ),
    )
