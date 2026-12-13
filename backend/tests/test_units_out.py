"""Progress totals use the units that are out now, not the announced count (issue #51)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.library.released import UnitRows, compute_units_out, units_out_for
from lumtracker.library.service import reopen_completed
from lumtracker.models import (
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaType,
    MediaUnit,
    ReleaseStatus,
    UnitKind,
    User,
)
from lumtracker.scheduler.events import EventBus
from lumtracker.scheduler.jobs import JobContext, detect_new_units

NOW = datetime(2026, 6, 1, 12, tzinfo=UTC)
PAST = NOW - timedelta(days=30)
FUTURE = NOW + timedelta(days=7)


def ep(
    number: float,
    released: datetime | None = None,
    *,
    season: int = 0,
    kind: UnitKind = UnitKind.EPISODE,
    seen: datetime | None = None,
) -> MediaUnit:
    unit = MediaUnit(
        kind=kind,
        season_number=season,
        number=number,
        released_at=released,
        announced_at=NOW,
    )
    if seen is not None:
        unit.first_seen_at = seen
    return unit


@pytest.fixture
async def factory(tmp_path: Path) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'out.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        yield create_session_factory(engine)
    finally:
        await engine.dispose()


async def make_media(
    factory: async_sessionmaker[AsyncSession],
    units: list[MediaUnit],
    *,
    status: ReleaseStatus = ReleaseStatus.RELEASING,
    unit_count: int | None = None,
    media_type: MediaType = MediaType.ANIME,
    latest_chapter: float | None = None,
    latest_source: str | None = None,
    latest_at: datetime | None = None,
) -> int:
    async with factory() as s:
        media = Media(
            media_type=media_type,
            title="M",
            release_status=status,
            unit_count=unit_count,
            latest_chapter=latest_chapter,
            latest_chapter_source=latest_source,
            latest_chapter_at=latest_at,
        )
        media.units = units
        s.add(media)
        await s.commit()
        return media.id


async def out_of(factory: async_sessionmaker[AsyncSession], media_id: int) -> int | None:
    async with factory() as s:
        media = await s.get(Media, media_id)
        assert media is not None
        return (await units_out_for(s, [media], now=NOW))[media_id]


# --- the helper ------------------------------------------------------------------------


def test_compute_is_pure_over_the_facts() -> None:
    rows = UnitRows(total=24, out=16)
    assert compute_units_out(ReleaseStatus.RELEASING, 24, rows) == 16
    assert compute_units_out(ReleaseStatus.FINISHED, 24, rows) == 24  # all of it is out
    assert compute_units_out(ReleaseStatus.FINISHED, None, rows) == 16
    assert compute_units_out(ReleaseStatus.RELEASING, 24, None) == 24  # no rows: announced
    assert compute_units_out(ReleaseStatus.RELEASING, 24, UnitRows(0, 0)) == 24
    assert compute_units_out(ReleaseStatus.RELEASING, None, None) is None
    assert compute_units_out(ReleaseStatus.FINISHED, None, None) is None


async def test_null_dates_count_as_out_and_future_dates_do_not(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(
        factory,
        [ep(1, PAST), ep(2, None), ep(3, NOW), ep(4, FUTURE), ep(5, FUTURE)],
        unit_count=12,
    )
    assert await out_of(factory, mid) == 3


async def test_a_future_only_schedule_has_nothing_out(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(factory, [ep(1, FUTURE)], status=ReleaseStatus.NOT_YET_RELEASED)
    assert await out_of(factory, mid) == 0


async def test_media_without_units_falls_back_to_the_announced_count(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    assert await out_of(factory, await make_media(factory, [], unit_count=12)) == 12
    assert await out_of(factory, await make_media(factory, [], unit_count=None)) is None


async def test_finished_media_is_fully_out_whatever_the_rows_say(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(
        factory, [ep(1, PAST), ep(2, FUTURE)], status=ReleaseStatus.FINISHED, unit_count=12
    )
    assert await out_of(factory, mid) == 12


async def test_specials_extras_and_other_kinds_are_ignored(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    seasons = await make_media(
        factory,
        [ep(1, PAST, season=1), ep(2, PAST, season=1), ep(1, PAST, season=2), ep(1, PAST)],
        media_type=MediaType.SERIES,
    )
    assert await out_of(factory, seasons) == 3  # the season-0 special is not counted
    flat = await make_media(
        factory,
        [ep(1), ep(2), ep(2.5), ep(1, kind=UnitKind.VOLUME)],
    )
    assert await out_of(factory, flat) == 2  # 2.5 is an extra, the volume another kind
    manga = await make_media(
        factory,
        [ep(1, kind=UnitKind.CHAPTER), ep(2, kind=UnitKind.CHAPTER), ep(1)],
        media_type=MediaType.MANGA,
    )
    assert await out_of(factory, manga) == 2  # manga is measured in chapters
    movie = await make_media(
        factory, [ep(1, PAST, kind=UnitKind.MOVIE)], media_type=MediaType.MOVIE
    )
    assert await out_of(factory, movie) == 1


# --- reopening completed entries -------------------------------------------------------


async def track(
    factory: async_sessionmaker[AsyncSession],
    media_id: int,
    *,
    status: LibraryStatus = LibraryStatus.COMPLETED,
    progress: int,
    updated_at: datetime | None = None,
) -> int:
    async with factory() as s:
        user = await s.get(User, 1)
        if user is None:
            user = User(id=1, username="u")
            s.add(user)
            await s.flush()
        entry = LibraryEntry(
            user_id=user.id,
            media_id=media_id,
            status=status,
            progress=progress,
            completed_on=NOW.date() if status is LibraryStatus.COMPLETED else None,
            repeat_count=2,
        )
        if updated_at is not None:
            entry.updated_at = updated_at
        s.add(entry)
        await s.commit()
        return entry.id


async def reopen(factory: async_sessionmaker[AsyncSession], **kw: Any) -> int:
    async with factory() as s:
        moved = await reopen_completed(s, now=NOW, **kw)
        await s.commit()
        return moved


async def state(factory: async_sessionmaker[AsyncSession], entry_id: int) -> LibraryEntry:
    async with factory() as s:
        entry = await s.get(LibraryEntry, entry_id)
        assert entry is not None
        return entry


async def test_new_episode_turns_a_completed_entry_back_into_current(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(
        factory, [ep(n, PAST) for n in range(1, 18)], unit_count=24
    )  # 17 out, 24 announced
    eid = await track(factory, mid, progress=16)
    assert await reopen(factory) == 1
    entry = await state(factory, eid)
    assert entry.status is LibraryStatus.CURRENT
    assert entry.progress == 16
    # Not corrupted: the earlier completion date and the rewatch count survive.
    assert entry.completed_on == NOW.date() and entry.repeat_count == 2
    assert await reopen(factory) == 0  # idempotent


async def test_no_flip_when_caught_up_or_not_completed(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(factory, [ep(n, PAST) for n in range(1, 17)] + [ep(17, FUTURE)])
    caught_up = await track(factory, mid, progress=16)
    assert await reopen(factory) == 0
    assert (await state(factory, caught_up)).status is LibraryStatus.COMPLETED

    behind = await make_media(factory, [ep(n, PAST) for n in range(1, 10)])
    for status in (LibraryStatus.CURRENT, LibraryStatus.PAUSED, LibraryStatus.DROPPED):
        eid = await track(factory, behind, status=status, progress=3)
        assert await reopen(factory) == 0
        assert (await state(factory, eid)).status is status
        async with factory() as s:
            await s.delete(await s.get(LibraryEntry, eid))
            await s.commit()


async def test_finished_media_only_reopens_for_units_stored_after_the_entry(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    old = NOW - timedelta(days=100)
    # Finished, entry completed with fewer units consumed than exist: a data quirk, no flip.
    quirk = await make_media(
        factory, [ep(n, PAST, seen=old) for n in range(1, 13)], status=ReleaseStatus.FINISHED
    )
    kept = await track(factory, quirk, progress=10, updated_at=NOW)
    assert await reopen(factory) == 0
    assert (await state(factory, kept)).status is LibraryStatus.COMPLETED
    # The final episode appeared after the entry was completed: reopen it.
    news = await make_media(
        factory,
        [ep(n, PAST, seen=old) for n in range(1, 12)] + [ep(12, PAST, seen=NOW)],
        status=ReleaseStatus.FINISHED,
        unit_count=12,
    )
    reopened = await track(factory, news, progress=11, updated_at=NOW - timedelta(days=1))
    assert await reopen(factory) == 1
    assert (await state(factory, reopened)).status is LibraryStatus.CURRENT


async def test_a_date_passing_is_enough_and_the_sweep_can_be_limited(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    a = await make_media(factory, [ep(1, PAST), ep(2, PAST)])
    b = await make_media(factory, [ep(1, PAST), ep(2, PAST)])
    ea = await track(factory, a, progress=1)
    eb = await track(factory, b, progress=1)
    assert await reopen(factory, media_ids=[a]) == 1
    assert (await state(factory, ea)).status is LibraryStatus.CURRENT
    assert (await state(factory, eb)).status is LibraryStatus.COMPLETED
    assert await reopen(factory, media_ids=[]) == 0


async def test_detect_new_units_job_reopens_and_publishes_nothing(
    factory: async_sessionmaker[AsyncSession],
) -> None:
    mid = await make_media(factory, [ep(n, PAST) for n in range(1, 4)])
    eid = await track(factory, mid, progress=2)
    published: list[object] = []
    bus = EventBus()
    bus.subscribe(object, lambda e: _record(published, e))
    ctx = JobContext(factory, None, bus, lambda: NOW)  # type: ignore[arg-type]
    result = await detect_new_units(ctx)
    assert result.events == 0 and published == []
    assert (await state(factory, eid)).status is LibraryStatus.CURRENT


async def _record(log: list[object], event: object) -> None:
    log.append(event)


# --- API -------------------------------------------------------------------------------


def seed(c: TestClient, units: list[MediaUnit], **fields: Any) -> int:
    session_factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        return await make_media(session_factory, units, **fields)

    return int(c.portal.call(run))  # type: ignore[union-attr]


def add(c: TestClient, media_id: int, **body: Any) -> dict[str, Any]:
    r = c.post("/api/library", json={"media_id": media_id, **body})
    assert r.status_code == 201, r.text
    return dict(r.json())


def aired(n: int, total: int) -> list[MediaUnit]:
    """``n`` episodes that aired long ago followed by dated ones still to come."""
    now = datetime.now(UTC)
    return [
        ep(i, now - timedelta(days=400 - i) if i <= n else now + timedelta(days=i))
        for i in range(1, total + 1)
    ]


def test_list_and_detail_report_units_out_next_to_the_announced_count(
    auth_client: TestClient,
) -> None:
    e = add(auth_client, seed(auth_client, aired(16, 24), unit_count=24))
    for body in (
        auth_client.get(f"/api/library/{e['id']}").json(),
        auth_client.get("/api/library").json()["items"][0],
    ):
        assert body["media"]["unit_count"] == 24 and body["media"]["units_out"] == 16


def test_completing_a_releasing_show_fills_progress_to_what_is_out(
    auth_client: TestClient,
) -> None:
    e = add(auth_client, seed(auth_client, aired(16, 24), unit_count=24))
    done = auth_client.patch(f"/api/library/{e['id']}", json={"status": "completed"}).json()
    assert done["progress"] == 16 and done["status"] == "completed"


def test_season_summaries_count_released_units_only(auth_client: TestClient) -> None:
    now = datetime.now(UTC)
    past, future = now - timedelta(days=30), now + timedelta(days=30)
    units = [ep(n, past, season=1) for n in (1, 2, 3)]
    units += [ep(1, past, season=2), ep(2, future, season=2), ep(3, future, season=2)]
    units += [ep(1, future, season=3)]
    e = add(auth_client, seed(auth_client, units, media_type=MediaType.SERIES))
    seasons = {s["season_number"]: s for s in e["seasons"]}
    assert seasons[1]["unit_count"] == 3 and seasons[2]["unit_count"] == 1
    assert 3 not in seasons  # nothing out yet
    assert e["media"]["units_out"] == 4


def test_group_aggregate_uses_units_out(auth_client: TestClient) -> None:
    a = add(auth_client, seed(auth_client, aired(5, 12), unit_count=12), progress=5)
    b = add(auth_client, seed(auth_client, aired(3, 6), unit_count=6), progress=2)
    g = auth_client.post(
        "/api/groups", json={"name": "G", "members": [{"entry_id": a["id"]}, {"entry_id": b["id"]}]}
    ).json()
    assert (g["completed_units"], g["total_units"]) == (7, 8)
    assert {m["entry"]["media"]["units_out"] for m in g["members"]} == {5, 3}
