"""Stats: totals, period filter, breakdowns and recap for a seeded user."""

from __future__ import annotations

from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.models import (
    Creator,
    CreatorKind,
    CreditRole,
    Genre,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaCredit,
    MediaFormat,
    MediaType,
    MediaUnit,
    UnitKind,
    UnitProgress,
)
from lumtracker.stats import service


def run(c: TestClient, fn: Any) -> Any:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def go() -> Any:
        async with factory() as s:
            out = await fn(s)
            await s.commit()
            return out

    return c.portal.call(go)  # type: ignore[union-attr]


@pytest.fixture
def seeded(auth_client: TestClient) -> TestClient:
    async def fn(s: Any) -> None:
        action, drama = Genre(name="Action"), Genre(name="Drama")
        studio = Creator(kind=CreatorKind.COMPANY, name="Studio A")
        author = Creator(kind=CreatorKind.PERSON, name="Author B")
        s.add_all([action, drama, studio, author])
        anime = Media(
            media_type=MediaType.ANIME,
            format=MediaFormat.TV,
            title="Anime One",
            unit_duration_minutes=24,
            genres=[action, drama],
        )
        anime.units = [
            MediaUnit(kind=UnitKind.EPISODE, number=1),
            MediaUnit(kind=UnitKind.EPISODE, number=2, duration_minutes=48),
            MediaUnit(kind=UnitKind.EPISODE, number=3),
        ]
        manga = Media(media_type=MediaType.MANGA, title="Manga Two", genres=[action])
        film = Media(media_type=MediaType.MOVIE, title="Film", unit_duration_minutes=100)
        s.add_all([anime, manga, film])
        await s.flush()
        s.add_all(
            [
                MediaCredit(media_id=anime.id, creator_id=studio.id, role=CreditRole.STUDIO),
                MediaCredit(media_id=manga.id, creator_id=author.id, role=CreditRole.AUTHOR),
                MediaCredit(media_id=film.id, creator_id=studio.id, role=CreditRole.DIRECTOR),
            ]
        )
        e1 = LibraryEntry(
            user_id=1, media_id=anime.id, status=LibraryStatus.CURRENT, score=85, progress=3
        )
        # lump-sum progress without unit rows, completed in 2023
        e2 = LibraryEntry(
            user_id=1,
            media_id=manga.id,
            status=LibraryStatus.COMPLETED,
            score=100,
            progress=40,
            completed_on=date(2023, 6, 1),
        )
        e3 = LibraryEntry(
            user_id=1,
            media_id=film.id,
            status=LibraryStatus.COMPLETED,
            score=0,
            progress=1,
            started_on=date(2024, 5, 1),
            completed_on=date(2024, 5, 2),
        )
        s.add_all([e1, e2, e3])
        await s.flush()
        ids = [u.id for u in anime.units]
        for uid, when in zip(ids, [(2024, 1, 5), (2024, 1, 20), (2023, 12, 31)], strict=True):
            s.add(
                UnitProgress(entry_id=e1.id, unit_id=uid, completed_at=datetime(*when, tzinfo=UTC))
            )

    run(auth_client, fn)
    return auth_client


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/stats").status_code == 401


def test_empty_library(auth_client: TestClient) -> None:
    body = auth_client.get("/api/stats").json()
    assert body["totals"] == {
        "entries": 0,
        "episodes_watched": 0,
        "chapters_read": 0,
        "pages_read": 0,
        "minutes_watched": 0,
        "mean_score": None,
        "books_finished": 0,
    }
    assert body["available_years"] == [] and body["genres"] == [] and body["recap"] is None
    assert sum(c["count"] for c in body["scores"]) == 0
    year = auth_client.get("/api/stats", params={"year": 2024}).json()
    assert len(year["activity"]) == 12 and year["recap"]["highest_rated"] is None
    assert year["recap"]["busiest_month"] is None and year["recap"]["top_genre"] is None


def test_all_time(seeded: TestClient) -> None:
    b = seeded.get("/api/stats").json()
    t = b["totals"]
    assert t["entries"] == 3
    assert t["episodes_watched"] == 3 + 1  # three unit rows + the film's lump sum
    assert t["chapters_read"] == 40
    assert b["available_years"] == [2024, 2023]
    assert {c["key"]: c["count"] for c in b["statuses"]}["completed"] == 2
    assert b["genres"][0] == {"key": "Action", "count": 2}
    assert b["studios"] == [{"key": "Studio A", "count": 1}]  # director credit is not a studio
    assert b["authors"] == [{"key": "Author B", "count": 1}]
    scores = {c["key"]: c["count"] for c in b["scores"]}
    assert scores["1"] == 1 and scores["9"] == 1 and scores["10"] == 1
    assert t["mean_score"] == 61.7
    # all-time activity is per year: 2 + 1 anime units; the manga lump sum lands in 2023
    assert {a["period"]: a["units"] for a in b["activity"]} == {"2023": 41, "2024": 3}


def test_year_filter_and_recap(seeded: TestClient) -> None:
    b = seeded.get("/api/stats", params={"year": 2024}).json()
    t = b["totals"]
    assert t["entries"] == 2  # anime (progress in 2024) and the film (dates in 2024)
    assert t["chapters_read"] == 0
    assert t["episodes_watched"] == 3  # 2 anime episodes + 1 film
    assert t["minutes_watched"] == 24 + 48 + 100
    jan = b["activity"][0]
    assert jan == {"period": "2024-01", "units": 2, "minutes": 72}
    assert len(b["activity"]) == 12
    r = b["recap"]
    assert r["completed_titles"] == 1
    assert r["top_genre"] == "Action"
    assert r["highest_rated"]["title"] == "Anime One"
    assert r["busiest_month"] == "2024-01"
    assert seeded.get("/api/stats", params={"year": 1800}).status_code == 422


def test_categories_cover_every_type(seeded: TestClient) -> None:
    cats = {c["media_type"]: c for c in seeded.get("/api/stats").json()["categories"]}
    assert list(cats) == ["anime", "manga", "movie", "series", "book"]
    assert cats["anime"] == {
        "media_type": "anime",
        "entries": 1,
        "units": 3,
        "minutes": 24 + 48 + 24,
        "mean_score": 85.0,
    }
    assert cats["manga"]["units"] == 40 and cats["manga"]["minutes"] == 0
    assert cats["movie"]["units"] == 1 and cats["movie"]["minutes"] == 100
    assert cats["series"] == {
        "media_type": "series",
        "entries": 0,
        "units": 0,
        "minutes": 0,
        "mean_score": None,
    }
    year = {c["media_type"]: c for c in seeded.get("/api/stats?year=2024").json()["categories"]}
    assert year["manga"]["entries"] == 0 and year["anime"]["units"] == 2


def test_type_filter_scopes_every_figure(seeded: TestClient) -> None:
    b = seeded.get("/api/stats", params={"type": "manga"}).json()
    assert b["media_type"] == "manga"
    assert b["totals"] == {
        "entries": 1,
        "episodes_watched": 0,
        "chapters_read": 40,
        "pages_read": 0,
        "minutes_watched": 0,
        "mean_score": 100.0,
        "books_finished": 0,
    }
    assert b["available_years"] == [2023]
    assert {a["period"]: a["units"] for a in b["activity"]} == {"2023": 40}
    assert {c["key"]: c["count"] for c in b["media_types"]}["manga"] == 1
    assert sum(c["count"] for c in b["media_types"]) == 1
    assert b["genres"] == [{"key": "Action", "count": 1}]
    assert b["studios"] == [] and b["authors"] == [{"key": "Author B", "count": 1}]
    assert sum(c["count"] for c in b["scores"]) == 1
    # categories ignore the filter so the tabs keep working
    assert len(b["categories"]) == 5 and b["categories"][0]["entries"] == 1


def test_type_filter_with_year_and_recap(seeded: TestClient) -> None:
    b = seeded.get("/api/stats", params={"type": "anime", "year": 2024}).json()
    assert b["totals"]["entries"] == 1 and b["totals"]["episodes_watched"] == 2
    assert b["totals"]["minutes_watched"] == 72
    assert b["recap"]["completed_titles"] == 0
    assert b["recap"]["highest_rated"]["title"] == "Anime One"
    empty = seeded.get("/api/stats", params={"type": "series"}).json()
    assert empty["totals"]["entries"] == 0 and empty["available_years"] == []
    assert seeded.get("/api/stats", params={"type": "nope"}).status_code == 422


def test_user_isolation(seeded: TestClient) -> None:
    async def fn(s: Any) -> Any:
        return await service.compute(s, user_id=999, year=None)

    out = run(seeded, fn)
    assert out.totals.entries == 0


def test_score_bucket() -> None:
    assert [service.score_bucket(x) for x in (0, 10, 11, 90, 91, 100)] == [1, 1, 2, 9, 10, 10]
