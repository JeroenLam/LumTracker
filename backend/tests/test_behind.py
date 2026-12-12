"""`behind`, `airing` and `next_release` on library entries (issue #55)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event

from conftest import PASSWORD
from lumtracker.models import MediaType, ReleaseStatus, UnitKind
from test_units_out import add, aired, ep, seed

DAY = timedelta(days=1)


def now() -> datetime:
    return datetime.now(UTC)


def mark(c: TestClient, entry_id: int, through: float, kind: str | None = None) -> None:
    body: dict[str, Any] = {"through_number": through}
    if kind:
        body["kind"] = kind
    r = c.post(f"/api/library/{entry_id}/units", json={"completed": True, **body})
    assert r.status_code == 200, r.text


def get(c: TestClient, entry_id: int) -> dict[str, Any]:
    return dict(c.get(f"/api/library/{entry_id}").json())


def test_behind_counts_released_minus_completed(auth_client: TestClient) -> None:
    e = add(auth_client, seed(auth_client, aired(8, 12), unit_count=12))
    assert get(auth_client, e["id"])["behind"] == 8
    mark(auth_client, e["id"], 5)
    assert get(auth_client, e["id"])["behind"] == 3
    mark(auth_client, e["id"], 8)
    assert get(auth_client, e["id"])["behind"] == 0  # caught up


def test_behind_is_never_negative(auth_client: TestClient) -> None:
    e = add(auth_client, seed(auth_client, aired(4, 12), unit_count=12))
    mark(auth_client, e["id"], 4)
    auth_client.patch(f"/api/library/{e['id']}", json={"progress": 9})  # ahead of what is out
    assert get(auth_client, e["id"])["behind"] == 0


def test_behind_is_null_when_units_unknown(auth_client: TestClient) -> None:
    e = add(auth_client, seed(auth_client, [], unit_count=None))
    body = get(auth_client, e["id"])
    assert body["behind"] is None and body["media"]["units_out"] is None


def test_behind_ignores_specials_of_seasoned_series(auth_client: TestClient) -> None:
    past = now() - 30 * DAY
    units = [ep(n, past, season=1) for n in (1, 2, 3)]
    units += [ep(n, past, season=2) for n in (1, 2)]
    units += [ep(1, past, season=0), ep(2, past, season=0)]
    e = add(auth_client, seed(auth_client, units, media_type=MediaType.SERIES))
    assert e["behind"] == 5
    # Watching only the specials does not catch the user up.
    auth_client.post(f"/api/library/{e['id']}/seasons/0/units", json={"completed": True})
    assert get(auth_client, e["id"])["behind"] == 5
    auth_client.post(f"/api/library/{e['id']}/seasons/1/units", json={"completed": True})
    assert get(auth_client, e["id"])["behind"] == 2
    auth_client.post(f"/api/library/{e['id']}/seasons/2/units", json={"completed": True})
    assert get(auth_client, e["id"])["behind"] == 0


def test_behind_for_manga_chapters(auth_client: TestClient) -> None:
    past = now() - 30 * DAY
    units = [ep(n, past, kind=UnitKind.CHAPTER) for n in range(1, 11)]
    units += [ep(11, now() + 3 * DAY, kind=UnitKind.CHAPTER)]
    mid = seed(auth_client, units, media_type=MediaType.MANGA)
    e = add(auth_client, mid)
    assert e["behind"] == 10
    mark(auth_client, e["id"], 6, "chapter")
    body = get(auth_client, e["id"])
    assert body["behind"] == 4
    assert body["media"]["next_release"]["unit_number"] == 11


def test_airing_follows_release_status(auth_client: TestClient) -> None:
    airing = add(auth_client, seed(auth_client, aired(2, 4)))
    done = add(
        auth_client, seed(auth_client, aired(4, 4), status=ReleaseStatus.FINISHED, unit_count=4)
    )
    assert airing["media"]["airing"] is True and done["media"]["airing"] is False


def test_next_release_is_the_earliest_future_unit(auth_client: TestClient) -> None:
    t = now()
    units = [ep(1, t - 10 * DAY), ep(2, t - 3 * DAY)]
    units += [ep(5, t + 20 * DAY), ep(3, t + 2 * DAY), ep(4, t + 9 * DAY)]
    e = add(auth_client, seed(auth_client, units, unit_count=5))
    nxt = e["media"]["next_release"]
    assert nxt["unit_number"] == 3 and nxt["season_number"] == 0
    assert datetime.fromisoformat(nxt["released_at"]).tzinfo is not None
    listed = auth_client.get("/api/library").json()["items"][0]["media"]["next_release"]
    assert listed == nxt


def test_next_release_null_without_future_units(auth_client: TestClient) -> None:
    t = now()
    # Past and undated units never count as upcoming.
    e = add(auth_client, seed(auth_client, [ep(1, t - DAY), ep(2, None)]))
    assert e["media"]["next_release"] is None


def test_next_release_carries_season_and_skips_future_specials(auth_client: TestClient) -> None:
    t = now()
    units = [ep(1, t - 40 * DAY, season=1), ep(1, t - 5 * DAY, season=2)]
    units += [ep(2, t + 6 * DAY, season=2), ep(1, t + 1 * DAY, season=0)]  # special is sooner
    e = add(auth_client, seed(auth_client, units, media_type=MediaType.SERIES))
    nxt = e["media"]["next_release"]
    assert (nxt["season_number"], nxt["unit_number"]) == (2, 2)


def test_behind_and_next_release_are_per_user(auth_client: TestClient) -> None:
    mid = seed(auth_client, aired(6, 8), unit_count=8)
    mine = add(auth_client, mid)
    mark(auth_client, mine["id"], 6)
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as bob:
        bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        theirs = add(bob, mid)
        assert theirs["behind"] == 6
        assert bob.get("/api/library").json()["items"][0]["behind"] == 6
    assert get(auth_client, mine["id"])["behind"] == 0


def test_group_and_franchise_members_carry_the_fields(auth_client: TestClient) -> None:
    e = add(auth_client, seed(auth_client, aired(3, 6), unit_count=6))
    g = auth_client.post(
        "/api/groups", json={"name": "G", "members": [{"entry_id": e["id"]}]}
    ).json()
    member = g["members"][0]["entry"]
    assert member["behind"] == 3 and member["media"]["airing"] is True
    assert member["media"]["next_release"]["unit_number"] == 4
    franchise = [
        x for f in auth_client.get("/api/library/franchises").json()["items"] for x in f["entries"]
    ]
    assert franchise[0]["behind"] == 3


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


def test_query_count_does_not_grow_with_the_list(auth_client: TestClient) -> None:
    def fill(n: int) -> None:
        for _ in range(n):
            add(auth_client, seed(auth_client, aired(3, 6), unit_count=6))

    fill(2)
    small = _count_queries(auth_client, "/api/library")
    fill(8)
    large = _count_queries(auth_client, "/api/library")
    assert len(auth_client.get("/api/library").json()["items"]) == 10
    assert large == small
