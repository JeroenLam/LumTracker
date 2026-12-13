"""The stored latest chapter number feeds the released total of ongoing manga (issue #58)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.library.released import (
    UnitRows,
    compute_units_out,
    latest_chapter_of,
    units_out_for,
    whole_chapters,
)
from lumtracker.models import (
    LibraryStatus,
    Media,
    MediaType,
    ReleaseStatus,
    UnitKind,
)
from test_units_out import NOW, PAST, add, ep, factory, make_media, reopen, seed, state, track

__all__ = ["factory"]  # the shared database fixture

RELEASING = ReleaseStatus.RELEASING
FINISHED = ReleaseStatus.FINISHED
CH = UnitKind.CHAPTER


def ch(n: float, released: datetime | None = PAST) -> Any:
    return ep(n, released, kind=CH)


async def out_of(factory: async_sessionmaker[AsyncSession], media_id: int) -> int | None:
    async with factory() as s:
        media = await s.get(Media, media_id)
        assert media is not None
        return (await units_out_for(s, [media], now=NOW))[media_id]


# --- pure helpers ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("latest", "whole"),
    [(1123, 1123), (12.5, 12), (1.0, 1), (0.9, None), (0, None), (-4, None), (None, None)],
)
def test_whole_chapters(latest: float | None, whole: int | None) -> None:
    assert whole_chapters(latest) == whole


def test_whole_chapters_rejects_non_finite_numbers() -> None:
    assert whole_chapters(float("nan")) is None and whole_chapters(float("inf")) is None


def test_compute_with_a_latest_chapter() -> None:
    rows = UnitRows(total=30, out=30)
    assert compute_units_out(RELEASING, None, rows, 1123.5) == 1123  # highest number, not rows
    assert compute_units_out(RELEASING, None, rows, 12) == 30  # rows already show more
    assert compute_units_out(RELEASING, 200, None, 150) == 150  # replaces a stale announcement
    assert compute_units_out(RELEASING, None, None, 150) == 150
    assert compute_units_out(RELEASING, 24, rows, 0.5) == 30  # chapter 0.x is ignored
    assert compute_units_out(RELEASING, 24, None, 0) == 24
    # finished media keep the announced count; the latest only fills an unknown answer
    assert compute_units_out(FINISHED, 100, rows, 1123) == 100
    assert compute_units_out(FINISHED, None, rows, 1123) == 30
    assert compute_units_out(FINISHED, None, None, 1123) == 1123
    assert compute_units_out(FINISHED, None, None, None) is None
    # without a latest chapter nothing changes
    assert compute_units_out(RELEASING, None, rows) == 30
    assert compute_units_out(RELEASING, 24, None) == 24


def test_latest_chapter_of_only_counts_for_manga() -> None:
    manga = Media(media_type=MediaType.MANGA, title="M", latest_chapter=5)
    anime = Media(media_type=MediaType.ANIME, title="A", latest_chapter=5)
    assert latest_chapter_of(manga) == 5 and latest_chapter_of(anime) is None


# --- stored rows ----------------------------------------------------------------------


async def test_highest_number_beats_a_row_count_with_gaps_and_decimals(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    rows = [ch(1), ch(2), ch(2.5), ch(7), ch(1121)]  # gaps: five whole rows, 1121 is the top
    mid = await make_media(
        factory,
        rows,
        media_type=MediaType.MANGA,
        latest_chapter=1122.5,
        latest_source="mangaupdates",
    )
    assert await out_of(factory, mid) == 1122


async def test_manga_without_rows_uses_the_latest_chapter(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(factory, [], media_type=MediaType.MANGA, latest_chapter=88)
    assert await out_of(factory, mid) == 88
    nothing = await make_media(factory, [], media_type=MediaType.MANGA)
    assert await out_of(factory, nothing) is None  # no match anywhere: unchanged


async def test_rows_ahead_of_the_latest_chapter_still_win(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(
        factory, [ch(n) for n in range(1, 11)], media_type=MediaType.MANGA, latest_chapter=4
    )
    assert await out_of(factory, mid) == 10


async def test_finished_manga_keeps_its_announced_count(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(
        factory,
        [ch(1)],
        status=FINISHED,
        unit_count=40,
        media_type=MediaType.MANGA,
        latest_chapter=45,
    )
    assert await out_of(factory, mid) == 40


async def test_anime_ignores_a_stray_latest_chapter(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(factory, [ep(1, PAST)], unit_count=12, latest_chapter=500)
    assert await out_of(factory, mid) == 1


async def test_a_new_chapter_number_reopens_a_completed_entry(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(
        factory,
        [ch(1), ch(2), ch(3)],
        media_type=MediaType.MANGA,
        latest_chapter=5,
        latest_source="mangaupdates",
    )
    eid = await track(factory, mid, progress=3)
    assert await reopen(factory) == 1
    assert (await state(factory, eid)).status is LibraryStatus.CURRENT
    assert await reopen(factory) == 0


# --- API ------------------------------------------------------------------------------


def test_library_and_media_pages_expose_source_and_age(auth_client: TestClient) -> None:
    stamp = datetime.now(UTC) - timedelta(days=2)
    mid = seed(
        auth_client,
        [ch(n) for n in (1, 2, 3)],
        media_type=MediaType.MANGA,
        latest_chapter=1123.0,
        latest_source="mangaupdates",
        latest_at=stamp,
    )
    entry = add(auth_client, mid, progress=1000)
    assert entry["behind"] == 123
    for media in (
        entry["media"],
        auth_client.get(f"/api/library/{entry['id']}").json()["media"],
        auth_client.get("/api/library").json()["items"][0]["media"],
    ):
        assert media["units_out"] == 1123 and media["unit_count"] is None
        assert media["latest_chapter"] == 1123.0
        assert media["latest_chapter_source"] == "mangaupdates"
        assert datetime.fromisoformat(media["latest_chapter_at"]) == stamp
    detail = auth_client.get(f"/api/media/{mid}").json()
    assert detail["latest_chapter"] == 1123.0
    assert detail["latest_chapter_source"] == "mangaupdates"
    assert datetime.fromisoformat(detail["latest_chapter_at"]) == stamp


def test_media_without_a_latest_chapter_reports_nulls(auth_client: TestClient) -> None:
    mid = seed(auth_client, [ep(1, PAST)], unit_count=12)
    entry = add(auth_client, mid)
    assert entry["media"]["latest_chapter"] is None
    assert entry["media"]["latest_chapter_source"] is None
    detail = auth_client.get(f"/api/media/{mid}").json()
    assert detail["latest_chapter"] is None and detail["latest_chapter_at"] is None


def test_non_manga_never_shows_a_latest_chapter(auth_client: TestClient) -> None:
    mid = seed(auth_client, [ep(1, PAST)], latest_chapter=9, latest_source="mangaupdates")
    assert auth_client.get(f"/api/media/{mid}").json()["latest_chapter_source"] is None
    assert add(auth_client, mid)["media"]["latest_chapter"] is None


def test_home_counts_the_latest_chapter(auth_client: TestClient) -> None:
    mid = seed(
        auth_client,
        [ch(1), ch(2)],
        media_type=MediaType.MANGA,
        latest_chapter=50.5,
        latest_source="mangadex",
    )
    add(auth_client, mid, status="current", progress=1)
    (item,) = auth_client.get("/api/home").json()["continue"]
    assert item["behind"] == 49  # 50 whole chapters out, one read
    # without rows the announced count is replaced by the latest chapter as well
    only = seed(auth_client, [], media_type=MediaType.MANGA, latest_chapter=10, unit_count=99)
    add(auth_client, only, status="current", progress=4)
    behinds = {
        i["entry"]["media"]["id"]: i["behind"]
        for i in auth_client.get("/api/home").json()["continue"]
    }
    assert behinds[only] == 6


def test_home_finished_manga_ignores_the_latest_chapter(auth_client: TestClient) -> None:
    mid = seed(
        auth_client,
        [ch(1), ch(2)],
        media_type=MediaType.MANGA,
        status=FINISHED,
        latest_chapter=50,
    )
    add(auth_client, mid, status="current", progress=1)
    (item,) = auth_client.get("/api/home").json()["continue"]
    assert item["behind"] == 1
