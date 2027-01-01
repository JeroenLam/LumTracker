"""Wrapped activity (issue #119): what is recorded, in which month, and ``GET /api/wrapped``.

Sample data only: the titles here are neutral placeholders.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import PASSWORD
from lumtracker.models import (
    ActivityCategory,
    ActivityMonth,
    Media,
    MediaFormat,
    MediaTitle,
    MediaType,
    MediaUnit,
    TitleKind,
    UnitKind,
)
from lumtracker.wrapped import service as activity
from portability_fakes import World, install, seed_media, wait_for_job

NOW = datetime.now(UTC)
THIS_MONTH = NOW.strftime("%Y-%m")
THIS_YEAR = NOW.year
FIXTURES = Path(__file__).parent / "fixtures" / "portability"

Seed = Callable[..., int]


@pytest.fixture
def seed(auth_client: TestClient) -> Seed:
    """Insert a media item with units directly and return its id."""
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    def make(
        title: str = "Sample Show",
        *,
        media_type: MediaType = MediaType.ANIME,
        units: int = 5,
        kind: UnitKind = UnitKind.EPISODE,
        unit_count: int | None = 5,
        volumes: int = 0,
    ) -> int:
        async def run() -> int:
            async with factory() as s:
                media = Media(
                    media_type=media_type,
                    format=MediaFormat.TV if media_type == MediaType.ANIME else None,
                    title=title,
                    unit_count=unit_count,
                    volume_count=volumes or None,
                    unit_duration_minutes=24,
                )
                media.titles = [MediaTitle(kind=TitleKind.NATIVE, title=f"{title} (native)")]
                media.units = [MediaUnit(kind=kind, number=float(n)) for n in range(1, units + 1)]
                media.units += [
                    MediaUnit(kind=UnitKind.VOLUME, number=float(n)) for n in range(1, volumes + 1)
                ]
                s.add(media)
                await s.commit()
                return media.id

        return int(auth_client.portal.call(run))  # type: ignore[union-attr]

    return make


def activity_rows(c: TestClient) -> dict[tuple[str, str], int]:
    """The signed-in user's ``activity_month`` rows as ``{(month, category): count}``."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> dict[tuple[str, str], int]:
        async with factory() as s:
            rows = await s.execute(
                select(ActivityMonth.month, ActivityMonth.category, ActivityMonth.count).where(
                    ActivityMonth.user_id == 1
                )
            )
            return {(m, cat.value): n for m, cat, n in rows}

    return dict(c.portal.call(run))  # type: ignore[union-attr]


def add(c: TestClient, media_id: int, **body: Any) -> dict[str, Any]:
    r = c.post("/api/library", json={"media_id": media_id, **body})
    assert r.status_code == 201, r.text
    return dict(r.json())


def patch(c: TestClient, entry_id: int, **body: Any) -> dict[str, Any]:
    r = c.patch(f"/api/library/{entry_id}", json=body)
    assert r.status_code == 200, r.text
    return dict(r.json())


def mark(c: TestClient, entry_id: int, **body: Any) -> dict[str, Any]:
    r = c.post(f"/api/library/{entry_id}/units", json=body)
    assert r.status_code == 200, r.text
    return dict(r.json())


# --- recording -----------------------------------------------------------------------------


def test_counter_rises_are_recorded_and_falls_are_not(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed())
    patch(auth_client, e["id"], progress=3)
    assert activity_rows(auth_client) == {(THIS_MONTH, "anime"): 3}
    patch(auth_client, e["id"], progress=1)  # unmarking does not subtract
    assert activity_rows(auth_client) == {(THIS_MONTH, "anime"): 3}
    patch(auth_client, e["id"], progress=2)  # a later rise adds to the same month
    assert activity_rows(auth_client) == {(THIS_MONTH, "anime"): 4}


def test_creating_with_progress_counts_it(auth_client: TestClient, seed: Seed) -> None:
    add(auth_client, seed(title="Empty start"))
    assert activity_rows(auth_client) == {}
    add(auth_client, seed(title="Started"), progress=2)
    assert activity_rows(auth_client) == {(THIS_MONTH, "anime"): 2}


def test_each_media_type_counts_in_its_own_category(auth_client: TestClient, seed: Seed) -> None:
    patch(auth_client, add(auth_client, seed(media_type=MediaType.SERIES))["id"], progress=2)
    manga = seed("Sample Manga", media_type=MediaType.MANGA, kind=UnitKind.CHAPTER, units=4)
    patch(auth_client, add(auth_client, manga)["id"], progress=3)
    book = seed("Sample Book", media_type=MediaType.BOOK, units=0, unit_count=None)
    patch(auth_client, add(auth_client, book)["id"], progress=120)
    assert activity_rows(auth_client) == {
        (THIS_MONTH, "series"): 2,
        (THIS_MONTH, "manga"): 3,
        (THIS_MONTH, "book"): 120,
    }


def test_a_movie_set_to_watched_counts_once(auth_client: TestClient, seed: Seed) -> None:
    movie = seed("Sample Film", media_type=MediaType.MOVIE, kind=UnitKind.MOVIE, units=1)
    e = add(auth_client, movie)
    patch(auth_client, e["id"], progress=1)
    # The unit is now marked by the progress rule, so marking it again counts nothing.
    mark(auth_client, e["id"], through_number=1)
    assert activity_rows(auth_client) == {(THIS_MONTH, "movie"): 1}


def test_marking_units_counts_only_the_newly_marked(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed())
    patch(auth_client, e["id"], progress=1)  # 1 counted by the counter
    # Marking 4 episodes raises the counter to 4 through the resync: only the 4 new marks count.
    body = mark(auth_client, e["id"], through_number=4)
    assert body["changed"] == 4 and body["entry"]["progress"] == 4
    assert activity_rows(auth_client) == {(THIS_MONTH, "anime"): 5}
    mark(auth_client, e["id"], through_number=4)  # already marked: nothing new
    mark(auth_client, e["id"], through_number=2, completed=False)  # unmarking: nothing
    assert activity_rows(auth_client) == {(THIS_MONTH, "anime"): 5}


def test_volumes_are_not_counted(auth_client: TestClient, seed: Seed) -> None:
    manga = seed("Sample Manga", media_type=MediaType.MANGA, units=0, volumes=3, unit_count=None)
    e = add(auth_client, manga)
    mark(auth_client, e["id"], through_number=3, kind="volume")
    assert activity_rows(auth_client) == {}


def test_game_plays_count_in_the_month_played_and_edits_or_deletes_do_not(
    auth_client: TestClient,
) -> None:
    game = auth_client.post("/api/games", json={"name": "Sample Game"}).json()
    me = next(p for p in auth_client.get("/api/games/players").json()["items"] if p["is_me"])
    body = {"game_id": game["id"], "results": [{"player_id": me["id"], "score": 3}]}
    # 23:30 at UTC-5 on 31 March is 04:30 UTC on 1 April: the play counts in April.
    r = auth_client.post(
        "/api/games/plays", json={**body, "played_at": "2026-03-31T23:30:00-05:00"}
    )
    assert r.status_code == 201, r.text
    play_id = r.json()["id"]
    assert activity_rows(auth_client) == {("2026-04", "game"): 1}
    auth_client.post("/api/games/plays", json={**body, "played_at": "2026-03-10T12:00:00Z"})
    assert activity_rows(auth_client) == {("2026-04", "game"): 1, ("2026-03", "game"): 1}
    assert auth_client.patch(f"/api/games/plays/{play_id}", json={"location": "Hall"}).is_success
    assert auth_client.delete(f"/api/games/plays/{play_id}").status_code == 204
    assert activity_rows(auth_client) == {("2026-04", "game"): 1, ("2026-03", "game"): 1}


def test_import_records_nothing(auth_client: TestClient) -> None:
    world = World()
    install(auth_client, world)
    seed_media(auth_client, "Cowboy Bebop", {"mal": "1"}, unit_count=26, units=26)
    world.add("jikan", "52991", title="Sousou no Frieren", unit_count=28)
    world.add("jikan", "777", title="Odd Status", unit_count=12)
    data = (FIXTURES / "mal_anime.xml").read_bytes()
    r = auth_client.post(
        "/api/import/commit", data={"source": "mal"}, files={"file": ("list.xml", data)}
    )
    assert r.status_code == 202, r.text
    job = wait_for_job(auth_client, r.json()["id"])
    assert job["state"] == "done", job
    library = auth_client.get("/api/library", params={"limit": 200}).json()["items"]
    assert any(e["progress"] > 0 for e in library), "the import should have set progress"
    assert activity_rows(auth_client) == {}


def test_service_records_in_the_utc_month(auth_client: TestClient) -> None:
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> dict[tuple[str, str], int]:
        async with factory() as s:
            when = datetime(2026, 3, 31, 23, 30, tzinfo=UTC)
            await activity.record(s, 1, ActivityCategory.BOOK, 10, when)
            await activity.record(s, 1, ActivityCategory.BOOK, 0, when)  # nothing to add
            await activity.record(s, 1, ActivityCategory.BOOK, -4, when)  # nor a decrease
            await activity.record(s, 1, ActivityCategory.BOOK, 5, datetime(2026, 4, 1, tzinfo=UTC))
            await s.commit()
            return {
                (m, cat.value): n
                for m, cat, n in await s.execute(
                    select(ActivityMonth.month, ActivityMonth.category, ActivityMonth.count)
                )
            }

    assert auth_client.portal.call(run) == {("2026-03", "book"): 10, ("2026-04", "book"): 5}  # type: ignore[union-attr]


# --- the endpoint --------------------------------------------------------------------------


def insert_history(c: TestClient, user_id: int, rows: list[tuple[str, str, int]]) -> None:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> None:
        async with factory() as s:
            for month, category, count in rows:
                s.add(
                    ActivityMonth(
                        user_id=user_id,
                        month=month,
                        category=ActivityCategory(category),
                        count=count,
                    )
                )
            await s.commit()

    c.portal.call(run)  # type: ignore[union-attr]


def category(body: dict[str, Any], name: str) -> dict[str, Any]:
    found: dict[str, Any] = next(c for c in body["categories"] if c["category"] == name)
    return found


def test_wrapped_year_totals_zero_fill_and_busiest_month(auth_client: TestClient) -> None:
    insert_history(
        auth_client,
        1,
        [
            ("2025-03", "anime", 4),
            ("2025-11", "anime", 4),  # a tie: the earlier month is the busiest
            ("2025-07", "manga", 2),
            ("2026-01", "game", 5),
        ],
    )
    body = auth_client.get("/api/wrapped", params={"year": 2025}).json()
    assert body["year"] == 2025
    assert [c["category"] for c in body["categories"]] == [
        "anime",
        "series",
        "movie",
        "manga",
        "book",
        "game",
    ]
    anime = category(body, "anime")
    assert anime == {
        "category": "anime",
        "total": 8,
        "months": [0, 0, 4, 0, 0, 0, 0, 0, 0, 0, 4, 0],
        "busiest_month": 3,
    }
    assert category(body, "manga")["busiest_month"] == 7
    for empty in ("series", "movie", "book"):
        assert category(body, empty) == {
            "category": empty,
            "total": 0,
            "months": [0] * 12,
            "busiest_month": None,
        }
    assert body["years"] == [2026, 2025]  # newest first, only years with activity


def test_wrapped_defaults_to_this_year_and_ignores_other_users(
    auth_client: TestClient, bob_id: int
) -> None:
    insert_history(auth_client, 1, [(f"{THIS_YEAR}-02", "movie", 1)])
    insert_history(auth_client, bob_id, [(f"{THIS_YEAR}-02", "movie", 100)])
    insert_history(auth_client, bob_id, [("2024-05", "book", 300)])
    body = auth_client.get("/api/wrapped").json()
    assert body["year"] == THIS_YEAR
    assert category(body, "movie")["total"] == 1
    assert body["years"] == [THIS_YEAR]
    assert auth_client.get("/api/wrapped", params={"year": 2024}).json()["years"] == [THIS_YEAR]


def test_wrapped_with_no_activity_lists_every_category(auth_client: TestClient) -> None:
    body = auth_client.get("/api/wrapped", params={"year": 1999}).json()
    assert body["years"] == []
    assert len(body["categories"]) == 6
    assert all(c["total"] == 0 and c["busiest_month"] is None for c in body["categories"])


def test_wrapped_validates_the_year_and_needs_sign_in(
    client: TestClient, auth_client: TestClient
) -> None:
    assert client.get("/api/wrapped").status_code == 401
    assert auth_client.get("/api/wrapped", params={"year": 1800}).status_code == 422
    assert auth_client.get("/api/wrapped", params={"year": "soon"}).status_code == 422


@pytest.fixture
def bob_id(auth_client: TestClient) -> int:
    r = auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    assert r.status_code == 201, r.text
    return int(r.json()["id"])
