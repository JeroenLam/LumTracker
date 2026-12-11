"""Calendar and new-units feed: ranges, scoping, consumed flag and grouping."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from conftest import PASSWORD
from lumtracker.calendar import service
from lumtracker.models import Media, MediaFormat, MediaType, MediaUnit, UnitKind

UnitSpec = tuple[UnitKind, float, datetime | None, datetime | None]  # kind, n, released, announced
Seed = Callable[..., int]


def utc(year: int, month: int, day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(year, month, day, hour, minute, tzinfo=UTC)


@pytest.fixture
def seed(auth_client: TestClient) -> Seed:
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    def make(title: str, units: list[UnitSpec], first_seen: datetime | None = None) -> int:
        async def run() -> int:
            async with factory() as s:
                media = Media(media_type=MediaType.ANIME, format=MediaFormat.TV, title=title)
                media.units = [
                    MediaUnit(
                        kind=k,
                        number=n,
                        released_at=rel,
                        announced_at=ann,
                        **({"first_seen_at": first_seen} if first_seen else {}),
                    )
                    for k, n, rel, ann in units
                ]
                s.add(media)
                await s.commit()
                return media.id

        return int(auth_client.portal.call(run))  # type: ignore[union-attr]

    return make


def track(c: TestClient, media_id: int) -> dict[str, Any]:
    r = c.post("/api/library", json={"media_id": media_id})
    assert r.status_code == 201, r.text
    return dict(r.json())


def cal(c: TestClient, start: str, end: str) -> Any:
    return c.get("/api/calendar", params={"start": start, "end": end})


EP = UnitKind.EPISODE


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/calendar?start=2030-01-01&end=2030-01-07").status_code == 401
    assert client.get("/api/feed/new?since=2030-01-01T00:00:00Z").status_code == 401


def test_calendar_range_scope_and_order(auth_client: TestClient, seed: Seed) -> None:
    mid = seed(
        "Frieren",
        [
            (EP, 1, utc(2030, 1, 1, 23, 30), None),  # first instant-day edge: included
            (EP, 2, utc(2030, 1, 7, 23, 59), None),  # last day: included
            (EP, 3, utc(2030, 1, 8, 0, 0), None),  # just past the end
            (EP, 4, utc(2029, 12, 31, 23, 59), None),  # just before the start
            (EP, 5, None, None),  # no date: omitted
        ],
    )
    other = seed("Not tracked", [(EP, 1, utc(2030, 1, 3), None)])
    track(auth_client, mid)
    body = cal(auth_client, "2030-01-01", "2030-01-07").json()
    assert body["start"] == "2030-01-01"
    assert [i["number"] for i in body["items"]] == [1, 2]
    first = body["items"][0]
    assert first["media"]["title"] == "Frieren"
    assert first["kind"] == "episode"
    assert first["released_at"].startswith("2030-01-01T23:30:00")
    assert first["consumed"] is False
    assert other not in {i["media"]["id"] for i in body["items"]}


def test_calendar_consumed_flag(auth_client: TestClient, seed: Seed) -> None:
    mid = seed("Show", [(EP, 1, utc(2030, 1, 2), None), (EP, 2, utc(2030, 1, 3), None)])
    entry = track(auth_client, mid)
    r = auth_client.post(f"/api/library/{entry['id']}/units", json={"through_number": 1})
    assert r.status_code == 200, r.text
    items = cal(auth_client, "2030-01-01", "2030-01-07").json()["items"]
    assert [(i["number"], i["consumed"]) for i in items] == [(1, True), (2, False)]


def test_calendar_is_per_user(auth_client: TestClient, seed: Seed) -> None:
    mid = seed("Shared", [(EP, 1, utc(2030, 1, 2), None)])
    track(auth_client, mid)
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as bob:
        bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        assert cal(bob, "2030-01-01", "2030-01-07").json()["items"] == []
        track(bob, mid)  # bob's own entry: consumed flag independent of admin's
        assert len(cal(bob, "2030-01-01", "2030-01-07").json()["items"]) == 1


@pytest.mark.parametrize(
    ("start", "end", "status"),
    [
        ("2030-01-01", "2030-03-03", 200),  # exactly 62 days
        ("2030-01-01", "2030-03-04", 422),  # 63 days
        ("2030-01-07", "2030-01-01", 422),  # reversed
        ("nope", "2030-01-01", 422),
    ],
)
def test_calendar_range_validation(
    auth_client: TestClient, start: str, end: str, status: int
) -> None:
    assert cal(auth_client, start, end).status_code == status


def test_feed_groups_and_latest(auth_client: TestClient, seed: Seed) -> None:
    t0 = utc(2030, 1, 1)
    old = (EP, 1, None, t0 - timedelta(days=1))
    a = seed(
        "A",
        [old, (EP, 2, None, t0 + timedelta(hours=1)), (EP, 3, None, t0 + timedelta(hours=2))]
        + [(UnitKind.CHAPTER, 7, None, t0 + timedelta(hours=3))],
    )
    b = seed("B", [(EP, 1, None, t0 + timedelta(hours=5))])
    pending = seed("Pending", [(EP, 1, None, None)])
    for m in (a, b, pending):
        track(auth_client, m)
    # first_seen_at defaults to seed time, i.e. before tracking began: all back catalogue
    r = auth_client.get("/api/feed/new", params={"since": t0.isoformat()})
    assert r.json() == {"groups": [], "total_units": 0, "latest": None}


def test_feed_excludes_back_catalogue_and_dedupes(auth_client: TestClient, seed: Seed) -> None:
    t0 = utc(2030, 1, 1)
    future = datetime.now(UTC) + timedelta(days=1)  # first seen after tracking began
    a = seed(
        "A",
        [
            (EP, 1, None, t0 + timedelta(hours=1)),
            (EP, 2, None, t0 + timedelta(hours=2)),
            (EP, 3, None, t0 + timedelta(hours=3)),
            (UnitKind.CHAPTER, 9, None, t0 + timedelta(hours=4)),
            (EP, 0, None, t0 - timedelta(hours=1)),  # announced before since
        ],
        first_seen=future,
    )
    b = seed("B", [(EP, 1, None, t0 + timedelta(hours=10))], first_seen=future)
    catalogue = seed("Old", [(EP, 1, None, t0 + timedelta(hours=11))])  # seen before tracking
    for m in (a, b, catalogue):
        track(auth_client, m)
    body = auth_client.get("/api/feed/new", params={"since": t0.isoformat()}).json()
    got = [
        (g["media"]["title"], g["kind"], g["count"], g["first_number"], g["last_number"])
        for g in body["groups"]
    ]
    assert got == [("B", "episode", 1, 1, 1), ("A", "chapter", 1, 9, 9), ("A", "episode", 3, 1, 3)]
    assert body["total_units"] == 5
    assert body["latest"].startswith("2030-01-01T10:00:00")
    limited = auth_client.get("/api/feed/new", params={"since": t0.isoformat(), "limit": 1}).json()
    assert [g["media"]["title"] for g in limited["groups"]] == ["B"]
    assert limited["total_units"] == 5
    # strictly after `since`: using `latest` returns nothing, no duplicates on re-poll
    again = auth_client.get("/api/feed/new", params={"since": body["latest"]}).json()
    assert again["groups"] == [] and again["latest"] is None


def test_feed_validation_and_naive_since(auth_client: TestClient) -> None:
    assert auth_client.get("/api/feed/new").status_code == 422
    assert auth_client.get("/api/feed/new?since=bad").status_code == 422
    assert auth_client.get("/api/feed/new?since=2030-01-01T00:00:00&limit=0").status_code == 422
    assert auth_client.get("/api/feed/new?since=2030-01-01T00:00:00").status_code == 200


def test_service_helpers() -> None:
    assert service.as_utc(datetime(2030, 1, 1)).tzinfo is UTC
    lo, hi = service.range_bounds(date(2030, 1, 1), date(2030, 1, 1))
    assert hi - lo == timedelta(days=1)
