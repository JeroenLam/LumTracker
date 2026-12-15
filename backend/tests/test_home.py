"""The home page API: continue watching, new since, coming up and planned."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event

from conftest import PASSWORD
from lumtracker.models import Media, MediaFormat, MediaType, MediaUnit, ReleaseStatus, UnitKind

NOW = datetime.now(UTC)
PAST = NOW - timedelta(days=30)


def seed(
    c: TestClient,
    title: str,
    seasons: dict[int, int] | None = None,
    *,
    media_type: MediaType = MediaType.SERIES,
    future: tuple[int, ...] = (),
    titles: dict[int, str] | None = None,
    unit_count: int | None = None,
    release_status: ReleaseStatus = ReleaseStatus.RELEASING,
    announced: bool = False,
) -> int:
    """A media item with ``{season: episodes}`` units; ``future`` lists numbers in the last season
    that air in 3 days."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    seasons = seasons or {}

    async def run() -> int:
        async with factory() as s:
            media = Media(
                media_type=media_type,
                format=MediaFormat.TV,
                title=title,
                unit_count=unit_count,
                release_status=release_status,
            )
            last = max(seasons) if seasons else 0
            media.units = [
                MediaUnit(
                    kind=UnitKind.CHAPTER if media_type is MediaType.MANGA else UnitKind.EPISODE,
                    season_number=sn,
                    number=float(n),
                    title=(titles or {}).get(n),
                    released_at=(NOW + timedelta(days=3)) if sn == last and n in future else PAST,
                    announced_at=NOW - timedelta(hours=1) if announced else None,
                )
                for sn, count in seasons.items()
                for n in range(1, count + 1)
            ]
            s.add(media)
            await s.commit()
            return media.id

    return int(c.portal.call(run))  # type: ignore[union-attr]


def add(c: TestClient, media_id: int, status: str = "current", **body: Any) -> dict[str, Any]:
    r = c.post("/api/library", json={"media_id": media_id, "status": status, **body})
    assert r.status_code == 201, r.text
    return dict(r.json())


def unit_ids(c: TestClient, entry_id: int) -> dict[tuple[int, float], int]:
    media_id = c.get(f"/api/library/{entry_id}").json()["media"]["id"]
    return {
        (u["season_number"], u["number"]): u["id"]
        for u in c.get(f"/api/media/{media_id}").json()["units"]
    }


def mark(c: TestClient, entry_id: int, *keys: tuple[int, float]) -> None:
    ids = unit_ids(c, entry_id)
    r = c.post(f"/api/library/{entry_id}/units", json={"unit_ids": [ids[k] for k in keys]})
    assert r.status_code == 200, r.text


def home(c: TestClient, **params: Any) -> dict[str, Any]:
    r = c.get("/api/home", params=params)
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_requires_auth(client: TestClient) -> None:
    client.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
    client.post("/api/auth/logout")
    assert client.get("/api/home").status_code == 401


def test_empty_library(auth_client: TestClient) -> None:
    h = home(auth_client)
    assert h["entry_count"] == 0
    assert h["continue"] == [] and h["planned"] == [] and h["upcoming"] == []
    assert h["new_since"]["groups"] == []


def test_next_unit_follows_season_order_and_ignores_specials(auth_client: TestClient) -> None:
    media = seed(auth_client, "Dark", {1: 3, 2: 3, 0: 2}, titles={2: "Second"})
    e = add(auth_client, media)
    mark(auth_client, e["id"], (1, 1), (1, 2), (1, 3), (2, 1))
    (item,) = home(auth_client)["continue"]
    assert item["entry"]["id"] == e["id"]
    assert item["entry"]["media"]["title"] == "Dark"
    assert item["entry"]["seasons"]  # summaries ride along
    nxt = item["next_unit"]
    assert (nxt["kind"], nxt["season_number"], nxt["number"], nxt["title"]) == (
        "episode",
        2,
        2.0,
        "Second",
    )
    assert item["behind"] == 2  # S2E2, S2E3; the specials are not counted
    # Finishing the regular episodes leaves only specials, which do not count: nothing to continue.
    mark(auth_client, e["id"], (2, 2), (2, 3))
    assert home(auth_client)["continue"] == []


def test_specials_only_media_counts_them(auth_client: TestClient) -> None:
    e = add(auth_client, seed(auth_client, "Shorts", {0: 2}))
    (item,) = home(auth_client)["continue"]
    assert item["entry"]["id"] == e["id"] and item["next_unit"]["number"] == 1.0


def test_unreleased_units_are_not_next(auth_client: TestClient) -> None:
    media = seed(auth_client, "Airing", {1: 4}, future=(3, 4))
    e = add(auth_client, media)
    (item,) = home(auth_client)["continue"]
    assert item["behind"] == 2 and item["next_unit"]["number"] == 1.0
    mark(auth_client, e["id"], (1, 1), (1, 2))
    assert home(auth_client)["continue"] == []  # caught up with what is out


def test_counter_only_progress_picks_the_following_unit(auth_client: TestClient) -> None:
    """The library's +1 only moves the counter; the home page follows it."""
    e = add(auth_client, seed(auth_client, "Counter", {1: 5}))
    r = auth_client.patch(f"/api/library/{e['id']}", json={"progress": 2})
    assert r.status_code == 200
    (item,) = home(auth_client)["continue"]
    assert item["next_unit"]["number"] == 3.0
    assert item["behind"] == 3 and item["next_progress"] == 3
    auth_client.patch(f"/api/library/{e['id']}", json={"progress": item["next_progress"]})
    assert home(auth_client)["continue"][0]["next_unit"]["number"] == 4.0


def test_out_of_order_marks_next_is_first_gap(auth_client: TestClient) -> None:
    e = add(auth_client, seed(auth_client, "Gap", {1: 5}))
    mark(auth_client, e["id"], (1, 1), (1, 2), (1, 4))
    (item,) = home(auth_client)["continue"]
    assert item["next_unit"]["number"] == 3.0 and item["behind"] == 2


def test_no_units_uses_progress_plus_one(auth_client: TestClient) -> None:
    e = add(auth_client, seed(auth_client, "Bare", {}, unit_count=12), progress=4)
    (item,) = home(auth_client)["continue"]
    assert item["next_unit"] is None and item["next_progress"] == 5 and item["behind"] == 8
    auth_client.patch(f"/api/library/{e['id']}", json={"progress": 12})
    assert home(auth_client)["continue"] == []  # completed
    # Unknown total: still listed, not behind.
    add(auth_client, seed(auth_client, "Endless", {}, media_type=MediaType.MANGA), progress=30)
    (item,) = home(auth_client)["continue"]
    assert item["entry"]["media"]["title"] == "Endless"
    assert item["behind"] == 0 and item["next_progress"] == 31 and item["next_unit"] is None


def test_manga_chapters(auth_client: TestClient) -> None:
    add(auth_client, seed(auth_client, "Manga", {0: 3}, media_type=MediaType.MANGA), progress=1)
    (item,) = home(auth_client)["continue"]
    assert item["next_unit"]["kind"] == "chapter" and item["next_unit"]["number"] == 2.0


def test_only_current_entries_and_ordered_by_recent_progress(auth_client: TestClient) -> None:
    a = add(auth_client, seed(auth_client, "A", {1: 3}))
    b = add(auth_client, seed(auth_client, "B", {1: 3}))
    add(auth_client, seed(auth_client, "Done", {1: 3}), status="completed")
    add(auth_client, seed(auth_client, "Dropped", {1: 3}), status="dropped")
    add(auth_client, seed(auth_client, "Paused", {1: 3}), status="paused")
    add(auth_client, seed(auth_client, "Plan", {1: 3}), status="planning")
    assert [i["entry"]["id"] for i in home(auth_client)["continue"]] == [b["id"], a["id"]]
    auth_client.patch(f"/api/library/{a['id']}", json={"progress": 1})  # A progressed last
    assert [i["entry"]["id"] for i in home(auth_client)["continue"]] == [a["id"], b["id"]]
    assert [i["entry"]["id"] for i in home(auth_client, limit=1)["continue"]] == [a["id"]]


def test_limit_applies_after_dropping_caught_up_entries(auth_client: TestClient) -> None:
    done = add(auth_client, seed(auth_client, "Caught up", {1: 1}, future=()))
    mark(auth_client, done["id"], (1, 1))
    auth_client.patch(f"/api/library/{done['id']}", json={"status": "current"})
    waiting = add(auth_client, seed(auth_client, "Waiting", {1: 2}))
    items = home(auth_client, limit=1)["continue"]
    assert [i["entry"]["id"] for i in items] == [waiting["id"]]


def test_planned_new_since_and_upcoming(auth_client: TestClient) -> None:
    p1 = add(auth_client, seed(auth_client, "P1", {1: 1}), status="planning")
    p2 = add(auth_client, seed(auth_client, "P2", {1: 1}), status="planning")
    airing = add(auth_client, seed(auth_client, "Airing", {1: 3}, future=(3,), announced=True))
    planned_airing = add(
        auth_client, seed(auth_client, "Later", {1: 2}, future=(2,)), status="planning"
    )
    h = home(auth_client, planned_limit=2)
    assert [e["id"] for e in h["planned"]] == [p1["id"], p2["id"]]
    # Every status but dropped feeds "coming up" (the planned show's airing episode included).
    assert [(i["media"]["title"], i["number"]) for i in h["upcoming"]] == [
        ("Airing", 3.0),
        ("Later", 2.0),
    ]
    assert planned_airing["id"] != airing["id"]
    # New since: units announced after `since` and first seen after tracking began.
    since = (NOW - timedelta(days=1)).isoformat()
    assert isinstance(home(auth_client, since=since)["new_since"]["groups"], list)


def test_upcoming_lists_every_status_except_dropped(auth_client: TestClient) -> None:
    for status in ("planning", "current", "paused", "completed", "repeating", "dropped"):
        add(auth_client, seed(auth_client, status.title(), {1: 2}, future=(2,)), status=status)
    titles = {i["media"]["title"] for i in home(auth_client)["upcoming"]}
    assert titles == {"Planning", "Current", "Paused", "Completed", "Repeating"}


def test_limit_is_per_media_type(auth_client: TestClient) -> None:
    for i in range(3):
        add(auth_client, seed(auth_client, f"M{i}", {0: 3}, media_type=MediaType.MANGA))
    for i in range(2):
        add(auth_client, seed(auth_client, f"A{i}", {1: 3}, media_type=MediaType.ANIME))
    add(auth_client, seed(auth_client, "S", {1: 3}))
    items = home(auth_client, limit=2)["continue"]
    by_type: dict[str, int] = {}
    for it in items:
        t = it["entry"]["media"]["media_type"]
        by_type[t] = by_type.get(t, 0) + 1
    assert by_type == {"manga": 2, "anime": 2, "series": 1}
    # The manga added last are the most recently updated: they are the ones kept.
    manga = [
        it["entry"]["media"]["title"]
        for it in items
        if it["entry"]["media"]["media_type"] == "manga"
    ]
    assert manga == ["M2", "M1"]


def test_user_isolation(auth_client: TestClient) -> None:
    mine = add(auth_client, seed(auth_client, "Mine", {1: 3}))
    r = auth_client.post(
        "/api/users",
        json={"username": "bob", "password": PASSWORD, "is_admin": False},
    )
    assert r.status_code == 201, r.text
    auth_client.post("/api/auth/logout")
    assert auth_client.post(
        "/api/auth/login", json={"username": "bob", "password": PASSWORD}
    ).status_code in (200, 204)
    h = home(auth_client)
    assert h["entry_count"] == 0 and h["continue"] == [] and h["planned"] == []
    assert mine["id"]


def _count_queries(c: TestClient) -> int:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    engine = factory.kw["bind"].sync_engine
    seen: list[str] = []

    def hook(*args: Any) -> None:
        seen.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", hook)
    try:
        assert c.get("/api/home").status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", hook)
    return len(seen)


def test_query_count_does_not_grow_with_entries(auth_client: TestClient) -> None:
    def fill(n: int) -> None:
        for i in range(n):
            e = add(
                auth_client, seed(auth_client, f"S{i}", {1: 3, 2: 2}, future=(2,), announced=True)
            )
            mark(auth_client, e["id"], (1, 1))
            add(auth_client, seed(auth_client, f"P{i}", {1: 2}), status="planning")
            add(auth_client, seed(auth_client, f"B{i}", {}, unit_count=9), progress=2)

    fill(2)
    small = _count_queries(auth_client)
    fill(8)
    large = _count_queries(auth_client)
    assert len(home(auth_client, limit=50)["continue"]) == 10 * 2
    assert large == small
