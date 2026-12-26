"""Season names for every anime and series (issue #111 and its addendum).

``PUT /api/media/{id}/season-names`` names seasons of any anime or series (provider or manual).
The name precedence is source name > user name > none (the UI shows "Season N"). The library
``season_name`` is the resolved name, ``null`` when neither exists. Renaming never changes an
episode row. Provider sources are switched off (``manual_client``), so nothing reaches the network.
"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from lumtracker.media_seasons import clean_season_name, resolve_season_name, season_names_for
from lumtracker.models import MediaType
from test_manual_series import (
    add_provider_media,
    create,
    detail,
    episodes_by_season,
    manual_client,
    season_names,
    stored_units,
)
from test_query_count import counted

__all__ = ["manual_client"]


def put_names(c: TestClient, media_id: int, seasons: list[dict[str, Any]]) -> Any:
    return c.put(f"/api/media/{media_id}/season-names", json={"seasons": seasons})


def library_seasons(c: TestClient, media_id: int) -> list[dict[str, Any]]:
    """The per-season rows the library list returns for one media (adds an entry if needed)."""
    if detail(c, media_id)["library_entry_id"] is None:
        r = c.post("/api/library", json={"media_id": media_id, "status": "current"})
        assert r.status_code == 201, r.text
    items = c.get("/api/library", params={"type": "anime"}).json()["items"]
    (item,) = [i for i in items if i["media"]["id"] == media_id]
    result: list[dict[str, Any]] = item["seasons"]
    return result


def name_of(seasons: list[dict[str, Any]], number: int) -> str | None:
    (row,) = [s for s in seasons if s["season_number"] == number]
    result: str | None = row["season_name"]
    return result


# --- helpers ----------------------------------------------------------------------------


def test_clean_name_trims_and_blank_is_none() -> None:
    assert clean_season_name("  Third Season Name ") == "Third Season Name"
    assert clean_season_name("   ") is None
    assert clean_season_name("") is None
    assert clean_season_name(None) is None


def test_precedence_source_then_user_then_none() -> None:
    assert resolve_season_name("Source arc", "User arc") == "Source arc"
    assert resolve_season_name(None, "User arc") == "User arc"
    assert resolve_season_name("  ", "User arc") == "User arc"
    assert resolve_season_name(None, None) is None
    assert resolve_season_name(None, "  ") is None


# --- PUT endpoint -----------------------------------------------------------------------


def test_put_names_a_provider_series_and_keeps_its_episodes(manual_client: TestClient) -> None:
    c = manual_client
    provider_id = add_provider_media(c)
    r = put_names(c, provider_id, [{"number": 1, "name": "First Season Name"}])
    assert r.status_code == 200, r.text
    assert r.json() == detail(c, provider_id)
    assert r.json()["season_names"] == {"1": "First Season Name"}
    assert r.json()["units"] == []  # names only: no episode was added


def test_put_names_a_manual_series_and_renames_without_touching_episodes(
    manual_client: TestClient,
) -> None:
    c = manual_client
    media_id = create(c, seasons=[{"number": 1, "episodes": 8}, {"number": 2, "episodes": 21}])
    before = stored_units(c, media_id)
    r = put_names(
        c, media_id, [{"number": 1, "name": "First Season Name"}, {"number": 2, "name": "X"}]
    )
    assert r.status_code == 200, r.text
    r = put_names(c, media_id, [{"number": 2, "name": "Second Season Name"}])
    assert r.status_code == 200, r.text
    assert season_names(c, media_id) == {"1": "First Season Name", "2": "Second Season Name"}
    assert stored_units(c, media_id) == before


def test_put_blank_or_null_clears_a_name(manual_client: TestClient) -> None:
    c = manual_client
    provider_id = add_provider_media(c)
    put_names(c, provider_id, [{"number": 1, "name": "A"}, {"number": 2, "name": "B"}])
    r = put_names(c, provider_id, [{"number": 1, "name": "  "}, {"number": 2, "name": None}])
    assert r.status_code == 200, r.text
    assert r.json()["season_names"] == {}


def test_put_only_touches_the_listed_seasons(manual_client: TestClient) -> None:
    c = manual_client
    provider_id = add_provider_media(c)
    put_names(c, provider_id, [{"number": 1, "name": "A"}, {"number": 2, "name": "B"}])
    put_names(c, provider_id, [{"number": 2, "name": ""}])
    assert season_names(c, provider_id) == {"1": "A"}


def test_put_on_other_media_types_is_422(manual_client: TestClient) -> None:
    c = manual_client
    movie_id = add_provider_media(c, MediaType.MOVIE)
    manga_id = add_provider_media(c, MediaType.MANGA)
    for media_id in (movie_id, manga_id):
        r = put_names(c, media_id, [{"number": 1, "name": "A"}])
        assert r.status_code == 422, r.text
        assert season_names(c, media_id) == {}


def test_put_unknown_media_is_404(manual_client: TestClient) -> None:
    r = put_names(manual_client, 999999, [{"number": 1, "name": "A"}])
    assert r.status_code == 404, r.text


def test_put_bad_numbers_and_long_names_are_422(manual_client: TestClient) -> None:
    c = manual_client
    media_id = add_provider_media(c)
    bad = [
        [{"number": 0, "name": "A"}],
        [{"number": 100, "name": "A"}],
        [{"number": 1, "name": "x" * 257}],
        [{"number": 1, "name": "A"}, {"number": 1, "name": "B"}],
    ]
    for seasons in bad:
        r = put_names(c, media_id, seasons)
        assert r.status_code == 422, (seasons, r.text)
    assert season_names(c, media_id) == {}


# --- library and precedence -------------------------------------------------------------


def test_library_season_name_follows_the_stored_name(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c, seasons=[{"number": 1, "episodes": 8}, {"number": 2, "episodes": 21}])
    put_names(c, media_id, [{"number": 2, "name": "Second Season Name"}])
    seasons = library_seasons(c, media_id)
    assert name_of(seasons, 1) is None  # no name: null, the UI shows "Season 1"
    assert name_of(seasons, 2) == "Second Season Name"


def test_library_season_name_is_set_for_a_provider_series(manual_client: TestClient) -> None:
    c = manual_client
    provider_id = add_provider_media(c)
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def add_episodes() -> None:
        from lumtracker.models import MediaUnit, UnitKind

        async with factory() as s:
            s.add(
                MediaUnit(
                    media_id=provider_id,
                    kind=UnitKind.EPISODE,
                    season_number=1,
                    number=1.0,
                    released_at=None,
                )
            )
            await s.commit()

    c.portal.call(add_episodes)  # type: ignore[union-attr]
    put_names(c, provider_id, [{"number": 1, "name": "First Season Name"}])
    assert name_of(library_seasons(c, provider_id), 1) == "First Season Name"


def test_manual_series_name_fields_still_work_and_the_library_shows_them(
    manual_client: TestClient,
) -> None:
    c = manual_client
    media_id = create(c, seasons=[{"number": 1, "episodes": 8, "name": "First Season Name"}])
    assert season_names(c, media_id) == {"1": "First Season Name"}
    assert name_of(library_seasons(c, media_id), 1) == "First Season Name"


def test_names_are_media_wide_not_per_user(manual_client: TestClient) -> None:
    c = manual_client
    media_id = add_provider_media(c)
    put_names(c, media_id, [{"number": 1, "name": "Shared"}])
    # The detail of the same media always carries the same names, for any user.
    assert detail(c, media_id)["season_names"] == {"1": "Shared"}


# --- query count ------------------------------------------------------------------------


def test_season_names_add_no_query_per_row(manual_client: TestClient) -> None:
    c = manual_client

    def count_library() -> int:
        with counted(c) as seen:
            r = c.get("/api/library", params={"type": "anime"})
        assert r.status_code == 200, r.text
        return len(seen)

    create(c, title="Named 1", seasons=[{"number": 1, "episodes": 2, "name": "A"}])
    c.post("/api/library", json={"media_id": detail_id(c, "Named 1"), "status": "current"})
    few = count_library()
    for n in range(2, 8):
        media_id = create(
            c, title=f"Named {n}", seasons=[{"number": 1, "episodes": 2, "name": f"Arc {n}"}]
        )
        c.post("/api/library", json={"media_id": media_id, "status": "current"})
    assert count_library() == few


def detail_id(c: TestClient, title: str) -> int:
    """The id of the manual series with ``title`` (the test helper creates them in order)."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    from sqlalchemy import select

    from lumtracker.models import Media

    async def run() -> int:
        async with factory() as s:
            media_id: int = await s.scalar(select(Media.id).where(Media.title == title))  # type: ignore[assignment]
            return media_id

    result: int = c.portal.call(run)  # type: ignore[union-attr]
    return result


async def _names_for(c: TestClient, media_ids: list[int]) -> dict[int, dict[int, str]]:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    async with factory() as s:
        return await season_names_for(s, media_ids)


def test_season_names_for_loads_all_media_in_one_call(manual_client: TestClient) -> None:
    c = manual_client
    a = create(c, title="Batch A", seasons=[{"number": 1, "episodes": 1, "name": "One"}])
    b = create(c, title="Batch B", seasons=[{"number": 3, "episodes": 1, "name": "Three"}])
    none = create(c, title="Batch C")
    result: dict[int, dict[int, str]] = c.portal.call(  # type: ignore[union-attr]
        lambda: _names_for(c, [a, b, none])
    )
    assert result == {a: {1: "One"}, b: {3: "Three"}}
    assert c.portal.call(lambda: _names_for(c, [])) == {}  # type: ignore[union-attr]


def test_episodes_are_listed_per_season_after_renames(manual_client: TestClient) -> None:
    c = manual_client
    media_id = create(c, seasons=[{"number": 1, "episodes": 3}])
    put_names(c, media_id, [{"number": 1, "name": "Renamed"}])
    assert episodes_by_season(c, media_id) == {1: [1.0, 2.0, 3.0]}
