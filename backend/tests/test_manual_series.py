"""Series and anime that no provider lists: create by hand, add episodes as they air (issue #107).

Provider sources are switched off (``manual_client``), so nothing reaches the network. Expected
numbers are worked out by hand in the comments: a releasing series with seasons of 8 and 21
episodes has 29 episodes out, so it shows 29 released in the library.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lumtracker.aggregation.images import ImageCache
from lumtracker.models import Media, MediaSource, MediaType, MediaUnit, ReleaseStatus, UnitKind
from lumtracker.refresh.service import RefreshScope, select_media_ids
from test_manual_books import COVER, JPEG, manual_client, public_resolver, stored_cover_path

__all__ = ["manual_client"]  # the signed-in client with providers switched off

#: 8 + 21 episodes: the example from the issue.
SEASONS = [{"number": 1, "episodes": 8}, {"number": 2, "episodes": 21}]


def series_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "media_type": "anime",
        "title": "Sample Series",
        "year": 1999,
        "description": "A sample fan edit.",
        "release_status": "releasing",
        "seasons": SEASONS,
    }
    body.update(overrides)
    return body


def create(c: TestClient, **overrides: Any) -> int:
    r = c.post("/api/media/manual/series", json=series_body(**overrides))
    assert r.status_code == 201, r.text
    media_id: int = r.json()["id"]
    return media_id


def detail(c: TestClient, media_id: int) -> dict[str, Any]:
    result: dict[str, Any] = c.get(f"/api/media/{media_id}").json()
    return result


def episodes_by_season(c: TestClient, media_id: int) -> dict[int, list[float]]:
    """Episode numbers per season, from the detail view (kind episode only)."""
    out: dict[int, list[float]] = {}
    for unit in detail(c, media_id)["units"]:
        assert unit["kind"] == "episode"
        out.setdefault(unit["season_number"], []).append(unit["number"])
    return out


def library_units_out(c: TestClient, media_id: int) -> int | None:
    """The released total the library shows for the item (adds a library entry if needed)."""
    if detail(c, media_id)["library_entry_id"] is None:
        r = c.post("/api/library", json={"media_id": media_id, "status": "current"})
        assert r.status_code == 201, r.text
    items = c.get("/api/library", params={"type": "anime"}).json()["items"]
    (item,) = [i for i in items if i["media"]["id"] == media_id]
    result: int | None = item["media"]["units_out"]
    return result


def add_provider_media(c: TestClient, media_type: MediaType = MediaType.ANIME) -> int:
    """A media row that came from a provider (no ``source``), inserted directly."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            media = Media(
                media_type=media_type,
                release_status=ReleaseStatus.RELEASING,
                title="Provider show",
            )
            s.add(media)
            await s.flush()
            media_id: int = media.id
            await s.commit()
            return media_id

    return asyncio.run(run())


def stored_units(c: TestClient, media_id: int) -> list[tuple[int, float, Any, Any, Any]]:
    """(season, number, released_at, first_seen_at, announced_at) of every stored unit row."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> list[tuple[int, float, Any, Any, Any]]:
        async with factory() as s:
            rows = await s.execute(
                select(MediaUnit).where(MediaUnit.media_id == media_id).order_by(MediaUnit.id)
            )
            return [
                (u.season_number, u.number, u.released_at, u.first_seen_at, u.announced_at)
                for u in rows.scalars()
            ]

    return asyncio.run(run())


def use_covers(c: TestClient, handler: Any, tmp_path: Path) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response: httpx.Response = handler(request)
        return response

    c.app.state.images = ImageCache(  # type: ignore[attr-defined]
        tmp_path / "img",
        transport=httpx.MockTransport(wrapped),
        resolver=public_resolver,
    )
    return seen


# --- create ---------------------------------------------------------------------------


def test_create_with_seasons_stores_one_released_episode_per_row(manual_client: TestClient) -> None:
    c = manual_client
    r = c.post("/api/media/manual/series", json=series_body())
    assert r.status_code == 201, r.text
    assert r.json()["media_type"] == "anime" and r.json()["warnings"] == []

    media_id = r.json()["id"]
    item = detail(c, media_id)
    assert item["source"] == "manual"
    assert item["media_type"] == "anime"
    assert item["release_status"] == "releasing"
    assert item["title"] == "Sample Series" and item["start_date"] == "1999-01-01"
    assert item["description"] == "A sample fan edit."
    assert item["unit_count"] is None  # no announced total: unknown, as for a fan edit
    assert item["library_entry_id"] is None
    assert item["images"] == [] and item["external_ids"] == []

    # 8 episodes in season 1 and 21 in season 2: 29 units, numbered 1..8 and 1..21.
    episodes = episodes_by_season(c, media_id)
    assert episodes == {1: [float(n) for n in range(1, 9)], 2: [float(n) for n in range(1, 22)]}
    assert sum(len(v) for v in episodes.values()) == 29

    # Each row: released (released_at null), not announced yet, first seen when it was stored.
    rows = stored_units(c, media_id)
    assert len(rows) == 29
    assert all(released is None and announced is None for _, _, released, _, announced in rows)
    assert all(seen is not None for _, _, _, seen, _ in rows)


def test_create_without_seasons_needs_only_a_title(manual_client: TestClient) -> None:
    c = manual_client
    r = c.post("/api/media/manual/series", json={"title": "  Unknown Fan Edit  "})
    assert r.status_code == 201, r.text
    item = detail(c, r.json()["id"])
    assert item["title"] == "Unknown Fan Edit"
    assert item["media_type"] == "anime"  # the default
    assert item["release_status"] == "releasing"  # the default
    assert item["units"] == [] and item["unit_count"] is None
    assert item["source"] == "manual"


def test_series_with_announced_total_and_finished_status(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(
        c,
        media_type="series",
        title="Finished Fan Cut",
        release_status="finished",
        announced_total=24,
        seasons=[],
    )
    item = detail(c, media_id)
    assert item["media_type"] == "series" and item["release_status"] == "finished"
    assert item["unit_count"] == 24 and item["units"] == []
    # Finished with no rows: the announced total is what is out (rule 3 of released.py).
    assert library_units_out(c, media_id) == 24


def test_library_shows_the_episodes_out_as_the_total(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    # Releasing, no rows dated in the future: 8 + 21 = 29 released.
    assert library_units_out(c, media_id) == 29


# --- duplicates -----------------------------------------------------------------------


def test_duplicate_title_and_type_is_409_with_the_existing_id(manual_client: TestClient) -> None:
    c = manual_client
    first = create(c)
    again = c.post("/api/media/manual/series", json=series_body(title="sample SERIES  "))
    assert again.status_code == 409, again.text
    assert again.json()["error"]["details"]["media_id"] == first
    # Refused requests create nothing.
    assert c.get(f"/api/media/{first + 1}").status_code == 404


def test_same_title_as_a_different_type_is_allowed(manual_client: TestClient) -> None:
    c = manual_client
    anime = create(c)
    as_series = c.post("/api/media/manual/series", json=series_body(media_type="series"))
    assert as_series.status_code == 201, as_series.text
    assert as_series.json()["id"] != anime


def test_a_provider_series_with_the_same_title_is_not_a_duplicate(
    manual_client: TestClient,
) -> None:
    c = manual_client
    provider_id = add_provider_media(c)
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def rename() -> None:
        async with factory() as s:
            media = await s.get(Media, provider_id)
            assert media is not None
            media.title = "Sample Series"
            await s.commit()

    asyncio.run(rename())
    r = c.post("/api/media/manual/series", json=series_body())
    assert r.status_code == 201, r.text


# --- validation -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"title": "   "}, "title"),
        ({}, "title"),
        ({"title": "x" * 513}, "title"),
        ({"title": "X", "media_type": "manga"}, "anime or series"),
        ({"title": "X", "media_type": "book"}, "anime or series"),
        ({"title": "X", "release_status": "not_yet_released"}, "not_yet_released"),
        ({"title": "X", "release_status": "bogus"}, "release_status"),
        ({"title": "X", "announced_total": 0}, "announced_total"),
        ({"title": "X", "year": 0}, "year"),
        ({"title": "X", "description": "d" * 20001}, "description"),
        ({"title": "X", "cover_url": "ftp://example.org/a.jpg"}, "http or https"),
        (
            {"title": "X", "seasons": [{"number": 1, "episodes": 2}, {"number": 1, "episodes": 3}]},
            "listed only once",
        ),
        ({"title": "X", "seasons": [{"number": 0, "episodes": 2}]}, "number"),
        ({"title": "X", "seasons": [{"number": 100, "episodes": 2}]}, "number"),
        ({"title": "X", "seasons": [{"number": 1, "episodes": 0}]}, "episodes"),
        ({"title": "X", "seasons": [{"number": 1, "episodes": 2001}]}, "episodes"),
        ({"title": "X", "seasons": [{"number": 1}]}, "episodes"),
    ],
)
def test_validation_errors(manual_client: TestClient, body: dict[str, Any], fragment: str) -> None:
    r = manual_client.post("/api/media/manual/series", json=body)
    assert r.status_code == 422, r.text
    assert fragment in r.text


# --- covers ---------------------------------------------------------------------------


def test_cover_is_cached_through_the_image_pipeline(
    manual_client: TestClient, tmp_path: Path
) -> None:
    c = manual_client
    seen = use_covers(c, lambda _r: httpx.Response(200, content=JPEG), tmp_path)
    r = c.post("/api/media/manual/series", json=series_body(cover_url=COVER))
    assert r.status_code == 201, r.text
    assert r.json()["warnings"] == []
    assert len(seen) == 1
    media_id = r.json()["id"]
    covers = [i for i in detail(c, media_id)["images"] if i["kind"] == "cover"]
    assert [i["url"] for i in covers] == [COVER]
    assert stored_cover_path(c, media_id) is not None


@pytest.mark.parametrize("response", [httpx.Response(404), httpx.Response(200, content=b"<html>")])
def test_failed_cover_is_a_warning_not_an_error(
    manual_client: TestClient, tmp_path: Path, response: httpx.Response
) -> None:
    c = manual_client
    use_covers(c, lambda _r: response, tmp_path)
    r = c.post("/api/media/manual/series", json=series_body(cover_url=COVER))
    assert r.status_code == 201, r.text
    (warning,) = r.json()["warnings"]
    assert "cover could not be saved" in warning and "series was created" in warning
    assert [i for i in detail(c, r.json()["id"])["images"] if i["kind"] == "cover"] == []
    assert len(episodes_by_season(manual_client, r.json()["id"])[2]) == 21


def test_cover_url_is_kept_when_caching_is_off(manual_client: TestClient) -> None:
    c = manual_client
    c.app.state.images = None  # type: ignore[attr-defined]
    r = c.post("/api/media/manual/series", json=series_body(cover_url=COVER))
    assert r.status_code == 201, r.text
    assert r.json()["warnings"] == []
    covers = [i for i in detail(c, r.json()["id"])["images"] if i["kind"] == "cover"]
    assert [i["url"] for i in covers] == [COVER]


# --- PATCH: adding episodes -----------------------------------------------------------


def test_patch_adds_an_episode_and_the_library_total_follows(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    assert library_units_out(c, media_id) == 29
    r = c.patch(
        f"/api/media/{media_id}/manual-series",
        json={"seasons": [{"number": 2, "episodes": 22}]},
    )
    assert r.status_code == 200, r.text
    # The response is the MediaDetailOut of GET /api/media/{id}.
    assert r.json() == detail(c, media_id)
    assert episodes_by_season(c, media_id)[2] == [float(n) for n in range(1, 23)]
    assert episodes_by_season(c, media_id)[1] == [float(n) for n in range(1, 9)]
    # 8 + 22 = 30 released, the example from the issue.
    assert library_units_out(c, media_id) == 30


def test_patch_creates_a_new_season(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    r = c.patch(
        f"/api/media/{media_id}/manual-series", json={"seasons": [{"number": 3, "episodes": 5}]}
    )
    assert r.status_code == 200, r.text
    assert episodes_by_season(c, media_id)[3] == [1.0, 2.0, 3.0, 4.0, 5.0]
    assert library_units_out(c, media_id) == 29 + 5


def test_patch_with_the_same_count_changes_nothing(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    before = stored_units(c, media_id)
    r = c.patch(
        f"/api/media/{media_id}/manual-series",
        json={"seasons": [{"number": 1, "episodes": 8}, {"number": 2, "episodes": 21}]},
    )
    assert r.status_code == 200, r.text
    assert stored_units(c, media_id) == before


def test_patch_never_removes_episodes(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    before = stored_units(c, media_id)
    r = c.patch(
        f"/api/media/{media_id}/manual-series", json={"seasons": [{"number": 2, "episodes": 20}]}
    )
    assert r.status_code == 422, r.text
    assert "Episodes cannot be removed" in r.text
    assert stored_units(c, media_id) == before


def test_refused_patch_changes_nothing_else(manual_client: TestClient) -> None:
    """A lower count in one season refuses the whole request, other fields included."""
    c = manual_client
    media_id = create(c)
    r = c.patch(
        f"/api/media/{media_id}/manual-series",
        json={
            "announced_total": 40,
            "release_status": "finished",
            "seasons": [{"number": 1, "episodes": 9}, {"number": 2, "episodes": 3}],
        },
    )
    assert r.status_code == 422, r.text
    item = detail(c, media_id)
    assert item["unit_count"] is None and item["release_status"] == "releasing"
    assert episodes_by_season(c, media_id)[1] == [float(n) for n in range(1, 9)]


def test_new_episode_rows_are_unannounced_and_released(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    c.patch(
        f"/api/media/{media_id}/manual-series", json={"seasons": [{"number": 2, "episodes": 22}]}
    )
    rows = stored_units(c, media_id)
    season_two = [row for row in rows if row[0] == 2]
    assert len(season_two) == 22
    assert all(
        released is None and announced is None for _, _, released, _, announced in season_two
    )
    assert all(seen is not None for _, _, _, seen, _ in season_two)


# --- PATCH: other fields --------------------------------------------------------------


def test_patch_announced_total_set_omitted_and_null(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    assert (
        c.patch(f"/api/media/{media_id}/manual-series", json={"announced_total": 40}).status_code
        == 200
    )
    assert detail(c, media_id)["unit_count"] == 40
    # Omitted: unchanged.
    assert c.patch(f"/api/media/{media_id}/manual-series", json={}).status_code == 200
    assert detail(c, media_id)["unit_count"] == 40
    # Explicit null: unknown again.
    assert (
        c.patch(f"/api/media/{media_id}/manual-series", json={"announced_total": None}).status_code
        == 200
    )
    assert detail(c, media_id)["unit_count"] is None


def test_patch_release_status(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    r = c.patch(f"/api/media/{media_id}/manual-series", json={"release_status": "finished"})
    assert r.status_code == 200, r.text
    assert r.json()["release_status"] == "finished"


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"release_status": None}, "release_status cannot be null"),
        ({"release_status": "not_yet_released"}, "not_yet_released"),
        ({"seasons": None}, "seasons cannot be null"),
        ({"seasons": [{"number": 1, "episodes": 0}]}, "episodes"),
        (
            {"seasons": [{"number": 1, "episodes": 2}, {"number": 1, "episodes": 3}]},
            "listed only once",
        ),
        ({"announced_total": 0}, "announced_total"),
    ],
)
def test_patch_validation_errors(
    manual_client: TestClient, body: dict[str, Any], fragment: str
) -> None:
    c = manual_client
    media_id = create(c)
    r = c.patch(f"/api/media/{media_id}/manual-series", json=body)
    assert r.status_code == 422, r.text
    assert fragment in r.text


def test_patch_unknown_media_is_404(manual_client: TestClient) -> None:
    r = manual_client.patch("/api/media/999999/manual-series", json={"announced_total": 3})
    assert r.status_code == 404


def test_patch_a_provider_series_is_422(manual_client: TestClient) -> None:
    c = manual_client
    provider_id = add_provider_media(c)
    r = c.patch(f"/api/media/{provider_id}/manual-series", json={"announced_total": 3})
    assert r.status_code == 422, r.text
    assert detail(c, provider_id)["unit_count"] is None


def test_patch_a_manual_book_is_422(manual_client: TestClient) -> None:
    c = manual_client
    book = c.post("/api/media/manual", json={"title": "Dune", "page_count": 412}).json()["id"]
    r = c.patch(f"/api/media/{book}/manual-series", json={"announced_total": 3})
    assert r.status_code == 422, r.text
    assert detail(c, book)["unit_count"] == 412


# --- refresh guard --------------------------------------------------------------------


def test_manual_series_is_never_refreshed_from_providers(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    before = detail(c, media_id)
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    aggregation: Any = c.app.state.aggregation  # type: ignore[attr-defined]

    async def run() -> tuple[bool, list[int]]:
        async with factory() as s:
            outcome = await aggregation.refresh(s, media_id, force=True)
            ids = await select_media_ids(s, 1, RefreshScope.ALL)
            return outcome.refreshed, ids

    refreshed, bulk_ids = asyncio.run(run())
    assert refreshed is False
    assert media_id not in bulk_ids  # the bulk refresh skips it too
    after = detail(c, media_id)
    assert after["units"] == before["units"] and after["source"] == MediaSource.MANUAL.value


def test_every_stored_unit_is_an_episode(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    assert {u["kind"] for u in detail(c, media_id)["units"]} == {UnitKind.EPISODE.value}


# --- season names (issue #111) ----------------------------------------------------------


def season_names(c: TestClient, media_id: int) -> dict[str, str]:
    result: dict[str, str] = detail(c, media_id)["season_names"]
    return result


def patch_seasons(c: TestClient, media_id: int, seasons: list[dict[str, Any]]) -> Any:
    return c.patch(f"/api/media/{media_id}/manual-series", json={"seasons": seasons})


def test_create_with_names_stores_them_trimmed(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(
        c,
        seasons=[
            {"number": 1, "episodes": 8, "name": "  First Season Name  "},
            {"number": 2, "episodes": 21, "name": "Second Season Name"},
        ],
    )
    assert season_names(c, media_id) == {"1": "First Season Name", "2": "Second Season Name"}
    # Names never change the episode rows: 8 + 21 = 29 as before.
    assert len(stored_units(c, media_id)) == 29


def test_names_are_optional_and_blank_means_none(manual_client: TestClient) -> None:
    c = manual_client
    plain = create(c)
    assert season_names(c, plain) == {}
    assert detail(c, plain)["units"]  # the episodes are unaffected by having no names
    blanks = create(
        c,
        title="Blank Names",
        seasons=[
            {"number": 1, "episodes": 2, "name": "   "},
            {"number": 2, "episodes": 3, "name": ""},
            {"number": 3, "episodes": 4, "name": None},
        ],
    )
    assert season_names(c, blanks) == {}


def test_a_name_over_256_characters_is_422(manual_client: TestClient) -> None:
    c = manual_client
    too_long = "x" * 257
    r = c.post(
        "/api/media/manual/series",
        json=series_body(seasons=[{"number": 1, "episodes": 1, "name": too_long}]),
    )
    assert r.status_code == 422, r.text
    # Nothing was created: the title is free for a valid request.
    ok = c.post("/api/media/manual/series", json=series_body())
    assert ok.status_code == 201, ok.text
    exactly = "x" * 256
    r = c.post(
        "/api/media/manual/series",
        json=series_body(title="Exact", seasons=[{"number": 1, "episodes": 1, "name": exactly}]),
    )
    assert r.status_code == 201, r.text
    assert season_names(c, r.json()["id"]) == {"1": exactly}


def test_patch_renames_a_season_and_keeps_its_episodes(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(
        c,
        seasons=[
            {"number": 1, "episodes": 8, "name": "First Season Name"},
            {"number": 2, "episodes": 21},
        ],
    )
    before = stored_units(c, media_id)
    r = patch_seasons(
        c, media_id, [{"number": 1, "episodes": 8, "name": "First Season Name (edit)"}]
    )
    assert r.status_code == 200, r.text
    assert season_names(c, media_id) == {"1": "First Season Name (edit)"}
    assert stored_units(c, media_id) == before  # no episode row was touched


def test_patch_sets_a_name_on_a_season_without_one(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c)
    before = stored_units(c, media_id)
    r = patch_seasons(c, media_id, [{"number": 2, "episodes": 21, "name": "Third Season Name"}])
    assert r.status_code == 200, r.text
    assert season_names(c, media_id) == {"2": "Third Season Name"}
    assert stored_units(c, media_id) == before


def test_patch_without_a_name_key_leaves_the_name(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c, seasons=[{"number": 1, "episodes": 8, "name": "First Season Name"}])
    r = patch_seasons(c, media_id, [{"number": 1, "episodes": 9}])
    assert r.status_code == 200, r.text
    assert episodes_by_season(c, media_id)[1] == [float(n) for n in range(1, 10)]
    assert season_names(c, media_id) == {"1": "First Season Name"}


def test_patch_empty_string_or_null_clears_a_name(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(
        c,
        seasons=[
            {"number": 1, "episodes": 8, "name": "First Season Name"},
            {"number": 2, "episodes": 21, "name": "Second Season Name"},
        ],
    )
    before = stored_units(c, media_id)
    r = patch_seasons(c, media_id, [{"number": 1, "episodes": 8, "name": ""}])
    assert r.status_code == 200, r.text
    assert season_names(c, media_id) == {"2": "Second Season Name"}
    r = patch_seasons(c, media_id, [{"number": 2, "episodes": 21, "name": None}])
    assert r.status_code == 200, r.text
    assert season_names(c, media_id) == {}
    assert stored_units(c, media_id) == before  # clearing a name keeps every episode


def test_patch_blank_name_is_treated_as_clearing(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c, seasons=[{"number": 1, "episodes": 8, "name": "First Season Name"}])
    r = patch_seasons(c, media_id, [{"number": 1, "episodes": 8, "name": "   "}])
    assert r.status_code == 200, r.text
    assert season_names(c, media_id) == {}


def test_refused_patch_leaves_names_alone(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c, seasons=[{"number": 2, "episodes": 21, "name": "Second Season Name"}])
    # A lower count is refused, so the rename in the same request must not happen either.
    r = patch_seasons(c, media_id, [{"number": 2, "episodes": 5, "name": "Renamed"}])
    assert r.status_code == 422, r.text
    assert season_names(c, media_id) == {"2": "Second Season Name"}


def test_patch_name_on_a_provider_series_is_422(manual_client: TestClient) -> None:
    c = manual_client
    provider_id = add_provider_media(c)
    r = patch_seasons(c, provider_id, [{"number": 1, "episodes": 1, "name": "Arc"}])
    assert r.status_code == 422, r.text
