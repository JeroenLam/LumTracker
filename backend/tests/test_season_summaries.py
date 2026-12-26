"""Per-season summaries on library responses and the mark-a-season action."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event

from conftest import PASSWORD
from lumtracker.models import Media, MediaFormat, MediaType, MediaUnit, UnitKind
from test_season_scores import add, put, seed_series


def seed_dated_series(c: TestClient) -> int:
    """Season 1 (3 eps, 2019), season 2 (2 eps, 2021), specials (1 ep, 2020)."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            media = Media(media_type=MediaType.SERIES, format=MediaFormat.TV, title="Dated")
            media.units = [
                MediaUnit(
                    kind=UnitKind.EPISODE,
                    season_number=sn,
                    number=float(n),
                    released_at=datetime(year, 5, n, tzinfo=UTC),
                )
                for sn, year, count in ((1, 2019, 3), (2, 2021, 2), (0, 2020, 1))
                for n in range(1, count + 1)
            ]
            s.add(media)
            await s.commit()
            return media.id

    return int(c.portal.call(run))  # type: ignore[union-attr]


def seed_flat(c: TestClient, media_type: MediaType = MediaType.ANIME) -> int:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            media = Media(media_type=media_type, title="Flat")
            media.units = [
                MediaUnit(kind=UnitKind.EPISODE, season_number=0, number=float(n))
                for n in range(1, 13)
            ]
            s.add(media)
            await s.commit()
            return media.id

    return int(c.portal.call(run))  # type: ignore[union-attr]


def mark(c: TestClient, entry_id: int, season: int, completed: bool = True) -> Any:
    return c.post(f"/api/library/{entry_id}/seasons/{season}/units", json={"completed": completed})


def by_season(entry: dict[str, Any]) -> dict[int, dict[str, Any]]:
    return {s["season_number"]: s for s in entry["seasons"]}


def test_summary_counts_state_score_and_year(auth_client: TestClient) -> None:
    e = add(auth_client, seed_dated_series(auth_client))
    assert [s["season_number"] for s in e["seasons"]] == [1, 2, 0]  # specials last
    assert mark(auth_client, e["id"], 2).status_code == 200
    r = mark(auth_client, e["id"], 1, True)
    assert r.json()["changed"] == 3
    unit_ids = auth_client.get(f"/api/library/{e['id']}").json()["completed_unit_ids"]
    assert len(unit_ids) == 5
    # un-watch season 1 then partially re-watch via the generic endpoint
    mark(auth_client, e["id"], 1, False)
    first = auth_client.get(f"/api/library/{e['id']}").json()
    auth_client.post(f"/api/library/{e['id']}/units", json={"unit_ids": unit_ids[:1]})
    put(auth_client, e["id"], 2, 85)
    got = by_season(auth_client.get(f"/api/library/{e['id']}").json())
    assert first["progress"] == 2
    assert got[2] == {
        "season_number": 2,
        "unit_count": 2,
        "completed_count": 2,
        "state": "completed",
        "score": 85,
        "year": 2021,
        "season_name": None,
    }
    assert got[1]["state"] in ("not_started", "watching") and got[1]["year"] == 2019
    assert got[0] == {
        "season_number": 0,
        "unit_count": 1,
        "completed_count": 0,
        "state": "not_started",
        "score": None,
        "year": 2020,
        "season_name": None,
    }


def test_watching_state_and_list_matches_detail(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client, (1, 2), per=4))
    detail = auth_client.get(f"/api/library/{e['id']}").json()
    ids = {s["season_number"]: s for s in detail["seasons"]}
    assert ids[1]["state"] == "not_started" and ids[1]["unit_count"] == 4
    auth_client.post(f"/api/library/{e['id']}/units", json={"through_number": 2, "kind": "episode"})
    listed = auth_client.get("/api/library").json()["items"][0]
    s1 = by_season(listed)[1]
    assert s1["completed_count"] == 2 and s1["state"] == "watching"
    assert by_season(listed)[2]["completed_count"] == 2  # number-based marking spans seasons
    assert listed["seasons"] == auth_client.get(f"/api/library/{e['id']}").json()["seasons"]


def test_seasonless_media_have_no_seasons(auth_client: TestClient) -> None:
    anime = add(auth_client, seed_flat(auth_client))
    assert anime["seasons"] == []
    assert auth_client.get(f"/api/library/{anime['id']}").json()["seasons"] == []
    assert auth_client.get("/api/library").json()["items"][0]["seasons"] == []
    assert mark(auth_client, anime["id"], 1).status_code == 404  # no such season
    only_specials = add(auth_client, seed_series(auth_client, (0,), per=2))
    assert only_specials["seasons"] == []


def test_mark_season_is_idempotent_and_validates(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client, (0, 1, 2), per=3))
    assert mark(auth_client, e["id"], 1).json()["changed"] == 3
    again = mark(auth_client, e["id"], 1)
    assert again.json()["changed"] == 0
    body = again.json()["entry"]
    assert body["progress"] == 3 and by_season(body)[1]["state"] == "completed"
    assert by_season(body)[2]["state"] == "not_started"
    un = mark(auth_client, e["id"], 1, False).json()
    assert un["changed"] == 3 and un["entry"]["progress"] == 0
    assert mark(auth_client, e["id"], 0).json()["entry"]["progress"] == 3  # specials too
    assert mark(auth_client, e["id"], 9).status_code == 404
    assert mark(auth_client, 9999, 1).status_code == 404
    assert auth_client.post(f"/api/library/{e['id']}/seasons/-1/units", json={}).status_code == 422


def test_season_summaries_are_scoped_to_the_user(auth_client: TestClient) -> None:
    mid = seed_series(auth_client, (1, 2), per=2)
    mine = add(auth_client, mid)
    mark(auth_client, mine["id"], 1)
    put(auth_client, mine["id"], 1, 90)
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as bob:
        bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        assert mark(bob, mine["id"], 1).status_code == 404
        theirs = add(bob, mid)
        assert all(s["completed_count"] == 0 and s["score"] is None for s in theirs["seasons"])
        listed = bob.get("/api/library").json()["items"]
        assert [i["id"] for i in listed] == [theirs["id"]]
        assert all(s["completed_count"] == 0 for s in listed[0]["seasons"])
    got = by_season(auth_client.get(f"/api/library/{mine['id']}").json())
    assert got[1]["completed_count"] == 2 and got[1]["score"] == 90


def _count_queries(c: TestClient, path: str) -> int:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    engine = factory.kw["bind"].sync_engine
    seen: list[str] = []

    def hook(*args: Any) -> None:
        seen.append(str(args[2]))

    event.listen(engine, "before_cursor_execute", hook)
    try:
        assert c.get(path).status_code == 200
    finally:
        event.remove(engine, "before_cursor_execute", hook)
    return len(seen)


def test_list_batches_season_lookups(auth_client: TestClient) -> None:
    def seed_entries(n: int) -> None:
        for _ in range(n):
            e = add(auth_client, seed_series(auth_client, (0, 1, 2), per=2))
            mark(auth_client, e["id"], 1)
            put(auth_client, e["id"], 2, 60)

    seed_entries(2)
    small = _count_queries(auth_client, "/api/library")
    seed_entries(8)
    large = _count_queries(auth_client, "/api/library")
    assert len(auth_client.get("/api/library").json()["items"]) == 10
    assert large == small  # constant in the number of entries


def test_franchise_listing_carries_seasons(auth_client: TestClient) -> None:
    e = add(auth_client, seed_series(auth_client, (1, 2), per=2))
    r = auth_client.get("/api/library/franchises")
    assert r.status_code == 200
    entries = [x for g in r.json()["items"] for x in g["entries"]]
    assert [x["id"] for x in entries] == [e["id"]]
    assert [s["season_number"] for s in entries[0]["seasons"]] == [1, 2]


def test_group_members_carry_season_rows(auth_client: TestClient) -> None:
    """Series in a group expose their per-season rows, in the group and grouped library views."""
    series = add(auth_client, seed_series(auth_client, (1, 2), per=3))
    group = auth_client.post(
        "/api/groups", json={"name": "Dark", "members": [{"entry_id": series["id"]}]}
    ).json()
    members = auth_client.get(f"/api/groups/{group['id']}").json()["members"]
    assert [s["season_number"] for s in members[0]["entry"]["seasons"]] == [1, 2]
    grouped = auth_client.get("/api/groups/library").json()["items"]
    inside = grouped[0]["group"]["members"][0]["entry"]
    assert by_season(inside)[1]["unit_count"] == 3
    # An entry outside any group keeps its rows in the grouped listing too.
    loose = add(auth_client, seed_series(auth_client, (1,), per=2))
    items = auth_client.get("/api/groups/library").json()["items"]
    entry_items = [i["entry"] for i in items if "entry" in i]
    assert any(e["id"] == loose["id"] and e["seasons"] for e in entry_items)
