"""Library API: entries, coherence rules, units, listing, stats and isolation."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import PASSWORD
from lumtracker.library import service
from lumtracker.library.service import LibraryError
from lumtracker.models import (
    Genre,
    ImageKind,
    LibraryStatus,
    Media,
    MediaFormat,
    MediaImage,
    MediaTitle,
    MediaType,
    MediaUnit,
    TitleKind,
    UnitKind,
)

Seed = Callable[..., int]
TODAY = datetime.now(UTC).date().isoformat()


@pytest.fixture
def seed(auth_client: TestClient) -> Seed:
    """Insert a media item (with units) directly and return its id."""
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    def make(
        title: str = "Frieren",
        *,
        media_type: MediaType = MediaType.ANIME,
        units: int = 5,
        unit_count: int | None = 5,
        kind: UnitKind = UnitKind.EPISODE,
        volumes: int = 0,
        genres: tuple[str, ...] = (),
        duration: int | None = 24,
        cover: bool = False,
        start_date: date | None = None,
        season_year: int | None = None,
    ) -> int:
        async def run() -> int:
            async with factory() as s:
                media = Media(
                    media_type=media_type,
                    format=MediaFormat.TV if media_type == MediaType.ANIME else MediaFormat.MANGA,
                    title=title,
                    unit_count=unit_count,
                    volume_count=volumes or None,
                    unit_duration_minutes=duration,
                    start_date=start_date,
                    season_year=season_year,
                )
                media.titles = [MediaTitle(kind=TitleKind.NATIVE, title=f"{title} (native)")]
                found = {
                    g.name: g for g in await s.scalars(select(Genre).where(Genre.name.in_(genres)))
                }
                media.genres = [found.get(g) or Genre(name=g) for g in genres]
                media.images = (
                    [MediaImage(kind=ImageKind.COVER, url="https://img/c.jpg")] if cover else []
                )
                media.units = [
                    MediaUnit(kind=kind, number=float(n)) for n in range(1, units + 1)
                ] + [
                    MediaUnit(kind=UnitKind.VOLUME, number=float(n)) for n in range(1, volumes + 1)
                ]
                s.add(media)
                await s.commit()
                return media.id

        return int(auth_client.portal.call(run))  # type: ignore[union-attr]

    return make


def add(c: TestClient, media_id: int, **body: Any) -> dict[str, Any]:
    r = c.post("/api/library", json={"media_id": media_id, **body})
    assert r.status_code == 201, r.text
    return dict(r.json())


# --- adding & reading -----------------------------------------------------------------


def test_add_defaults_to_planning(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed(cover=True, genres=("Fantasy", "Adventure")))
    assert e["status"] == "planning" and e["progress"] == 0 and e["score"] is None
    assert e["media"]["title"] == "Frieren" and e["media"]["cover_url"] == "https://img/c.jpg"
    assert e["media"]["genres"] == ["Adventure", "Fantasy"] and e["completed_unit_ids"] == []


def test_add_with_initial_values(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed(), status="current", score=85, progress=2, notes="good")
    assert (e["status"], e["score"], e["progress"], e["notes"]) == ("current", 85, 2, "good")
    assert e["started_on"] == TODAY


def test_add_rejects_unknown_media_and_duplicates(auth_client: TestClient, seed: Seed) -> None:
    assert auth_client.post("/api/library", json={"media_id": 9999}).status_code == 404
    mid = seed()
    add(auth_client, mid)
    assert auth_client.post("/api/library", json={"media_id": mid}).status_code == 409


@pytest.mark.parametrize(
    "body",
    [{"score": 101}, {"score": -1}, {"progress": -1}, {"status": "nope"}, {"notes": "x" * 10001}],
)
def test_add_validates_fields(auth_client: TestClient, seed: Seed, body: dict[str, Any]) -> None:
    assert auth_client.post("/api/library", json={"media_id": seed(), **body}).status_code == 422


def test_get_entry_and_404(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed())
    assert auth_client.get(f"/api/library/{e['id']}").json()["id"] == e["id"]
    assert auth_client.get("/api/library/99999").status_code == 404


# --- update rules ---------------------------------------------------------------------


def patch(c: TestClient, entry: dict[str, Any], **body: Any) -> dict[str, Any]:
    r = c.patch(f"/api/library/{entry['id']}", json=body)
    assert r.status_code == 200, r.text
    return dict(r.json())


def test_progress_moves_planning_to_current(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed())
    e = patch(auth_client, e, progress=1)
    assert e["status"] == "current" and e["started_on"] == TODAY


def test_reaching_final_unit_completes(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed(), status="current")
    e = patch(auth_client, e, progress=5)
    assert e["status"] == "completed" and e["completed_on"] == TODAY


def test_explicit_status_wins_over_automation(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed(), status="current")
    e = patch(auth_client, e, progress=5, status="repeating")
    assert e["status"] == "repeating"


def test_marking_completed_fills_progress_and_dates(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed())
    e = patch(auth_client, e, status="completed")
    assert e["progress"] == 5 and e["completed_on"] == TODAY and e["started_on"] == TODAY


def test_completed_with_unknown_count_keeps_progress(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed(unit_count=None, units=0), progress=7)
    e = patch(auth_client, e, status="completed")
    assert e["progress"] == 7


def test_explicit_dates_are_respected(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed())
    e = patch(
        auth_client, e, status="completed", started_on="2020-01-01", completed_on="2020-02-01"
    )
    assert (e["started_on"], e["completed_on"]) == ("2020-01-01", "2020-02-01")
    bad = auth_client.patch(f"/api/library/{e['id']}", json={"completed_on": "2019-01-01"})
    assert bad.status_code == 400


def test_progress_cannot_exceed_known_counts(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed(volumes=3))
    assert auth_client.patch(f"/api/library/{e['id']}", json={"progress": 6}).status_code == 400
    assert (
        auth_client.patch(f"/api/library/{e['id']}", json={"progress_volumes": 4}).status_code
        == 400
    )
    assert patch(auth_client, e, progress_volumes=3)["progress_volumes"] == 3


def test_failed_update_changes_nothing(auth_client: TestClient, seed: Seed) -> None:
    e = add(auth_client, seed(), score=50)
    auth_client.patch(f"/api/library/{e['id']}", json={"score": 70, "progress": 99})
    assert auth_client.get(f"/api/library/{e['id']}").json()["score"] == 50


def test_null_clears_nullable_fields_but_not_required_ones(
    auth_client: TestClient, seed: Seed
) -> None:
    e = add(auth_client, seed(), score=80, notes="x", status="current")
    e = patch(auth_client, e, score=None, notes=None, status=None, progress=None)
    assert e["score"] is None and e["notes"] is None and e["status"] == "current"


def test_repeat_count_and_zero_score(auth_client: TestClient, seed: Seed) -> None:
    e = patch(auth_client, add(auth_client, seed()), repeat_count=2, score=0)
    assert e["repeat_count"] == 2 and e["score"] == 0


def test_delete_keeps_media(auth_client: TestClient, seed: Seed) -> None:
    mid = seed()
    e = add(auth_client, mid)
    assert auth_client.delete(f"/api/library/{e['id']}").status_code == 204
    assert auth_client.get(f"/api/library/{e['id']}").status_code == 404
    assert auth_client.delete(f"/api/library/{e['id']}").status_code == 404
    add(auth_client, mid)  # media still exists and can be re-added


# --- units ----------------------------------------------------------------------------


def _units(auth_client: TestClient, media_id: int) -> list[int]:
    """Unit ids of a media item, in number order (read through the DB)."""
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> list[int]:
        async with factory() as s:
            rows = await s.scalars(
                select(MediaUnit.id).where(MediaUnit.media_id == media_id).order_by(MediaUnit.id)
            )
            return list(rows)

    return list(auth_client.portal.call(run))  # type: ignore[union-attr]


def test_mark_units_by_id_updates_progress(auth_client: TestClient, seed: Seed) -> None:
    mid = seed()
    e = add(auth_client, mid)
    ids = _units(auth_client, mid)
    r = auth_client.post(f"/api/library/{e['id']}/units", json={"unit_ids": ids[:2]})
    assert r.status_code == 200 and r.json()["changed"] == 2
    entry = r.json()["entry"]
    assert entry["progress"] == 2 and entry["status"] == "current"
    assert sorted(entry["completed_unit_ids"]) == sorted(ids[:2])
    # idempotent
    again = auth_client.post(f"/api/library/{e['id']}/units", json={"unit_ids": ids[:2]})
    assert again.json()["changed"] == 0


def test_mark_through_number_and_unmark(auth_client: TestClient, seed: Seed) -> None:
    mid = seed()
    e = add(auth_client, mid)
    r = auth_client.post(f"/api/library/{e['id']}/units", json={"through_number": 3})
    assert r.json()["entry"]["progress"] == 3
    r = auth_client.post(
        f"/api/library/{e['id']}/units", json={"through_number": 3, "completed": False}
    )
    assert r.json()["changed"] == 3 and r.json()["entry"]["progress"] == 0
    full = auth_client.post(f"/api/library/{e['id']}/units", json={"through_number": 99})
    assert full.json()["entry"]["status"] == "completed"


def test_volumes_are_counted_separately(auth_client: TestClient, seed: Seed) -> None:
    mid = seed("Berserk", media_type=MediaType.MANGA, kind=UnitKind.CHAPTER, volumes=2, units=4)
    e = add(auth_client, mid)
    r = auth_client.post(
        f"/api/library/{e['id']}/units", json={"through_number": 1, "kind": "volume"}
    )
    entry = r.json()["entry"]
    assert entry["progress"] == 0 and entry["progress_volumes"] == 1
    r = auth_client.post(f"/api/library/{e['id']}/units", json={"through_number": 2})
    assert r.json()["entry"]["progress"] == 2 and r.json()["entry"]["progress_volumes"] == 1


def test_mark_units_input_validation(auth_client: TestClient, seed: Seed) -> None:
    mid, other = seed(), seed("Other")
    e = add(auth_client, mid)
    url = f"/api/library/{e['id']}/units"
    assert auth_client.post(url, json={}).status_code == 400
    assert auth_client.post(url, json={"unit_ids": [1], "through_number": 1}).status_code == 400
    foreign = _units(auth_client, other)[0]
    assert auth_client.post(url, json={"unit_ids": [foreign]}).status_code == 404
    assert auth_client.post(url, json={"unit_ids": [999999]}).status_code == 404
    assert (
        auth_client.post("/api/library/9999/units", json={"through_number": 1}).status_code == 404
    )


# --- listing --------------------------------------------------------------------------


def populate(c: TestClient, seed: Seed) -> None:
    specs = [
        ("Bleach", MediaType.ANIME, "completed", 90, ("Action",)),
        ("Akira", MediaType.MANGA, "current", None, ("Action", "Sci-Fi")),
        ("Clannad", MediaType.ANIME, "planning", 70, ("Drama",)),
        ("Dandadan 100%", MediaType.MANGA, "dropped", 40, ("Comedy",)),
    ]
    for title, mtype, status, score, genres in specs:
        kind = UnitKind.CHAPTER if mtype == MediaType.MANGA else UnitKind.EPISODE
        body: dict[str, Any] = {"status": status}
        if score is not None:
            body["score"] = score
        add(c, seed(title, media_type=mtype, kind=kind, genres=genres), **body)


def titles(c: TestClient, **params: Any) -> list[str]:
    r = c.get("/api/library", params=params)
    assert r.status_code == 200, r.text
    return [e["media"]["title"] for e in r.json()["items"]]


def test_list_filters(auth_client: TestClient, seed: Seed) -> None:
    populate(auth_client, seed)
    assert sorted(titles(auth_client, media_type="manga")) == ["Akira", "Dandadan 100%"]
    assert titles(auth_client, status="completed") == ["Bleach"]
    assert sorted(titles(auth_client, genre="action")) == ["Akira", "Bleach"]
    assert titles(auth_client, q="CLAN") == ["Clannad"]
    assert titles(auth_client, q="(native)", status="planning") == ["Clannad"]  # alt titles
    assert titles(auth_client, q="100%") == ["Dandadan 100%"]  # LIKE wildcards are literal
    assert titles(auth_client, q="%") == ["Dandadan 100%"]
    assert titles(auth_client, q="zzz") == []
    assert titles(auth_client, media_type="anime", status="dropped") == []


def test_hide_completed_on_every_listing(auth_client: TestClient, seed: Seed) -> None:
    populate(auth_client, seed)
    assert sorted(titles(auth_client, hide_completed="true")) == [
        "Akira",
        "Clannad",
        "Dandadan 100%",
    ]
    page = auth_client.get("/api/library", params={"hide_completed": "true"}).json()
    assert page["total"] == 3  # the count follows the filter
    # An explicit status wins, so the Completed tab is never empty by accident.
    assert titles(auth_client, hide_completed="true", status="completed") == ["Bleach"]
    assert len(titles(auth_client, hide_completed="false")) == 4
    # The grouped listings accept the same switch.
    grouped = auth_client.get("/api/groups/library", params={"hide_completed": "true"}).json()
    names = {i["entry"]["media"]["title"] for i in grouped["items"] if "entry" in i}
    assert "Bleach" not in names and len(names) == 3
    franchises = auth_client.get("/api/library/franchises", params={"hide_completed": "true"})
    assert franchises.status_code == 200
    assert "Bleach" not in {
        e["media"]["title"] for g in franchises.json()["items"] for e in g["entries"]
    }


def test_list_sorting_and_nulls_last(auth_client: TestClient, seed: Seed) -> None:
    populate(auth_client, seed)
    assert titles(auth_client, sort="title") == ["Akira", "Bleach", "Clannad", "Dandadan 100%"]
    assert titles(auth_client, sort="title", descending="true")[0] == "Dandadan 100%"
    assert titles(auth_client, sort="score") == ["Bleach", "Clannad", "Dandadan 100%", "Akira"]
    assert titles(auth_client, sort="score", descending="false")[-1] == "Akira"  # still last
    assert titles(auth_client, sort="added")[0] == "Dandadan 100%"
    assert len(titles(auth_client, sort="progress")) == 4 and len(titles(auth_client)) == 4


def test_list_pagination(auth_client: TestClient, seed: Seed) -> None:
    populate(auth_client, seed)
    r = auth_client.get("/api/library", params={"sort": "title", "limit": 3, "offset": 0}).json()
    assert r["total"] == 4 and r["limit"] == 3 and len(r["items"]) == 3
    r2 = auth_client.get("/api/library", params={"sort": "title", "limit": 3, "offset": 3}).json()
    assert [e["media"]["title"] for e in r2["items"]] == ["Dandadan 100%"]
    assert auth_client.get("/api/library", params={"limit": 0}).status_code == 422
    assert auth_client.get("/api/library", params={"limit": 201}).status_code == 422
    assert auth_client.get("/api/library", params={"offset": -1}).status_code == 422
    assert auth_client.get("/api/library", params={"sort": "bogus"}).status_code == 422


def test_empty_library(auth_client: TestClient) -> None:
    assert auth_client.get("/api/library").json() == {
        "items": [],
        "total": 0,
        "limit": 50,
        "offset": 0,
    }


# --- stats ----------------------------------------------------------------------------


def test_stats(auth_client: TestClient, seed: Seed) -> None:
    empty = auth_client.get("/api/library/stats").json()
    assert empty["total"] == 0 and empty["mean_score"] is None and empty["minutes_watched"] == 0
    populate(auth_client, seed)
    bleach = next(
        e
        for e in auth_client.get("/api/library").json()["items"]
        if e["media"]["title"] == "Bleach"
    )
    auth_client.patch(f"/api/library/{bleach['id']}", json={"progress": 3, "status": "current"})
    s = auth_client.get("/api/library/stats").json()
    assert s["total"] == 4
    assert s["by_status"] == {
        "planning": 1,
        "current": 2,
        "completed": 0,
        "paused": 0,
        "dropped": 1,
        "repeating": 0,
    }
    assert s["by_type"] == {"anime": 2, "manga": 2}
    assert s["mean_score"] == pytest.approx((90 + 70 + 40) / 3, abs=0.1)  # unscored excluded
    assert s["units_consumed"] == {"anime": 3, "manga": 0}
    assert s["minutes_watched"] == 3 * 24  # manga is not "watched"


def test_stats_status_counts_follow_the_type_filter(auth_client: TestClient, seed: Seed) -> None:
    populate(auth_client, seed)
    everything = auth_client.get("/api/library/stats").json()
    anime = auth_client.get("/api/library/stats", params={"type": "anime"}).json()
    manga = auth_client.get("/api/library/stats", params={"type": "manga"}).json()
    # The status counts and the total narrow to the type...
    assert anime["total"] == 2 and manga["total"] == 2
    for narrowed in (anime, manga):
        assert sum(narrowed["by_status"].values()) == narrowed["total"]
    assert {k: anime["by_status"][k] + manga["by_status"][k] for k in everything["by_status"]} == (
        everything["by_status"]
    )
    # ...while the per-type counts keep covering the whole library for the type chips.
    assert anime["by_type"] == everything["by_type"] == {"anime": 2, "manga": 2}
    assert auth_client.get("/api/library/stats", params={"type": "movie"}).json()["total"] == 0
    assert auth_client.get("/api/library/stats", params={"type": "nope"}).status_code == 422


def test_stats_type_counts_follow_the_status_filter(auth_client: TestClient, seed: Seed) -> None:
    populate(auth_client, seed)
    everything = auth_client.get("/api/library/stats").json()
    for status, n in everything["by_status"].items():
        scoped = auth_client.get("/api/library/stats", params={"status": status}).json()
        # The type counts add up to the entries of that status (what the list shows)...
        assert sum(scoped["by_type"].values()) == n
        # ...and the status counts are not narrowed by the status itself.
        assert (
            scoped["by_status"] == everything["by_status"]
            and scoped["total"] == everything["total"]
        )
    # Both facets together: statuses by type, types by status.
    both = auth_client.get(
        "/api/library/stats", params={"type": "anime", "status": "current"}
    ).json()
    assert both["total"] == 2
    assert both["by_type"] == {
        k: v
        for k, v in auth_client.get("/api/library/stats", params={"status": "current"})
        .json()["by_type"]
        .items()
    }
    assert auth_client.get("/api/library/stats", params={"status": "nope"}).status_code == 422


# --- isolation ------------------------------------------------------------------------


def test_users_cannot_see_or_touch_each_others_entries(auth_client: TestClient, seed: Seed) -> None:
    mid = seed()
    mine = add(auth_client, mid, score=90)
    auth_client.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(auth_client.app) as bob:
        assert (
            bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).status_code
            == 200
        )
        assert bob.get("/api/library").json()["total"] == 0
        assert bob.get("/api/library/stats").json()["total"] == 0
        assert bob.get(f"/api/library/{mine['id']}").status_code == 404
        assert bob.patch(f"/api/library/{mine['id']}", json={"score": 1}).status_code == 404
        assert bob.delete(f"/api/library/{mine['id']}").status_code == 404
        assert (
            bob.post(f"/api/library/{mine['id']}/units", json={"through_number": 1}).status_code
            == 404
        )
        theirs = add(bob, mid)  # same media, independent entry
        assert theirs["id"] != mine["id"] and theirs["score"] is None
    assert auth_client.get(f"/api/library/{mine['id']}").json()["score"] == 90


def test_library_requires_authentication(auth_client: TestClient) -> None:
    with TestClient(auth_client.app) as anon:
        for method, url in [
            ("GET", "/api/library"),
            ("GET", "/api/library/stats"),
            ("POST", "/api/library"),
        ]:
            assert anon.request(method, url, json={}).status_code == 401


# --- service-level edge cases ---------------------------------------------------------


def test_library_error_carries_code() -> None:
    err = LibraryError("x", "msg")
    assert err.code == "x" and err.message == "msg" and str(err) == "msg"


def test_apply_changes_ignores_unset_progress_none() -> None:
    from lumtracker.models import LibraryEntry

    media = Media(media_type=MediaType.ANIME, title="t", unit_count=3)
    entry = LibraryEntry(progress=2, status=LibraryStatus.CURRENT)
    service.apply_changes(entry, media, {"progress": None, "notes": "n"})
    assert entry.progress == 2 and entry.notes == "n"
    with pytest.raises(LibraryError):
        service.apply_changes(entry, media, {"progress": -1})


def test_today_helper_is_utc_date() -> None:
    assert isinstance(service._today(), date)


def test_media_summary_year_from_start_date_then_season_year(
    auth_client: TestClient, seed: Seed
) -> None:
    ids = {
        "dated": seed("Dated", start_date=date(2023, 9, 29), season_year=2020),
        "seasonal": seed("Seasonal", season_year=2021),
        "unknown": seed("Unknown"),
    }
    for media_id in ids.values():
        assert auth_client.post("/api/library", json={"media_id": media_id}).status_code == 201
    years = {
        e["media"]["title"]: e["media"]["year"]
        for e in auth_client.get("/api/library").json()["items"]
    }
    assert years == {"Dated": 2023, "Seasonal": 2021, "Unknown": None}
