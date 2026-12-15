"""Movie sequels from TMDB collections: relations from the provider to franchises (#64).

Fixtures are hand-written (the sandbox cannot reach TMDB); see ``fixtures/tmdb``.
"""

from __future__ import annotations

import copy
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from conftest import PASSWORD
from lumtracker.config import Settings
from lumtracker.main import create_app
from lumtracker.models import MediaRelation, MediaType, RelationType
from lumtracker.providers.sources.tmdb import collection_relations
from test_provider_tmdb import MATRIX, SPARSE, V3_KEY, Api, fx, make

RELOADED, REVOLUTIONS = "604", "605"


def part(movie_id: int, release: str | None) -> dict[str, Any]:
    return {"id": movie_id, "title": f"Part {movie_id}", "release_date": release}


def pairs(rels: Any) -> list[tuple[str, RelationType]]:
    return [(r.external_id, r.relation_type) for r in rels]


# -- pure ordering ---------------------------------------------------------------------


def test_parts_are_ordered_by_release_date_not_by_listing_or_id() -> None:
    doc = {"parts": [part(3, "2003-11-05"), part(1, "2003-05-15"), part(2, "1999-03-30")]}
    assert pairs(collection_relations(doc, 2)) == [("1", RelationType.SEQUEL)]
    assert pairs(collection_relations(doc, 1)) == [
        ("2", RelationType.PREQUEL),
        ("3", RelationType.SEQUEL),
    ]
    assert pairs(collection_relations(doc, 3)) == [("1", RelationType.PREQUEL)]


def test_undated_parts_come_last_stable_by_id() -> None:
    doc = {
        "parts": [part(9, None), part(7, ""), part(5, "bogus"), part(8, "2020-01-01")],
    }
    assert pairs(collection_relations(doc, 8)) == [("5", RelationType.SEQUEL)]
    assert pairs(collection_relations(doc, 7)) == [
        ("5", RelationType.PREQUEL),
        ("9", RelationType.SEQUEL),
    ]
    assert pairs(collection_relations(doc, 9)) == [("7", RelationType.PREQUEL)]


def test_same_day_ties_break_by_id_and_relations_name_the_movie_namespace() -> None:
    doc = {"parts": [part(4, "2001-01-01"), part(3, "2001-01-01")]}
    (rel,) = collection_relations(doc, 3)
    assert (rel.external_id, rel.relation_type, rel.media_type) == (
        "4",
        RelationType.SEQUEL,
        MediaType.MOVIE,
    )


def test_single_part_unknown_movie_and_junk_yield_nothing() -> None:
    assert collection_relations({"parts": [part(1, "2000-01-01")]}, 1) == ()
    assert collection_relations({"parts": [part(1, "2000-01-01")]}, 2) == ()
    assert collection_relations({"parts": "nope"}, 1) == ()
    assert collection_relations({"parts": [{"id": True}, None, {"title": "x"}]}, 1) == ()


# -- provider --------------------------------------------------------------------------


@pytest.fixture
def api() -> Api:
    a = Api()
    a.docs["collection/2344"] = fx("collection_2344.json")
    for movie_id, release in ((RELOADED, "2003-05-15"), (REVOLUTIONS, "2003-11-05")):
        doc = copy.deepcopy(a.docs[f"movie/{MATRIX}"])
        doc.update(id=int(movie_id), title=f"Part {movie_id}", release_date=release)
        doc["external_ids"] = {}
        doc["imdb_id"] = None
        a.docs[f"movie/{movie_id}"] = doc
    return a


async def test_matrix_movies_link_to_their_neighbours(api: Api) -> None:
    provider = make(api)
    first = await provider.get(MATRIX, MediaType.MOVIE)
    assert pairs(first.relations) == [(RELOADED, RelationType.SEQUEL)]
    middle = await provider.get(RELOADED, MediaType.MOVIE)
    assert pairs(middle.relations) == [
        (MATRIX, RelationType.PREQUEL),
        (REVOLUTIONS, RelationType.SEQUEL),
    ]
    assert {r.media_type for r in middle.relations} == {MediaType.MOVIE}


async def test_collection_is_fetched_once_through_the_shared_cache(api: Api) -> None:
    provider = make(api)
    await provider.get(MATRIX, MediaType.MOVIE)
    await provider.get(RELOADED, MediaType.MOVIE)
    assert api.paths().count("collection/2344") == 1


async def test_movie_without_a_collection_has_no_relations_and_no_request(api: Api) -> None:
    details = await make(api).get(SPARSE, MediaType.MOVIE)
    assert details.relations == ()
    assert not any(p.startswith("collection/") for p in api.paths())


async def test_unavailable_collection_does_not_fail_the_movie(api: Api) -> None:
    api.status_for["collection/2344"] = 503
    details = await make(api).get(MATRIX, MediaType.MOVIE)
    assert details.title == "The Matrix" and details.relations == ()
    del api.docs["collection/2344"], api.status_for["collection/2344"]
    assert (await make(api).get(MATRIX, MediaType.MOVIE)).relations == ()


async def test_series_carry_no_relations(api: Api) -> None:
    details = await make(api).get("95396", MediaType.SERIES)
    assert details.relations == ()


# -- end to end: aggregation, refresh, franchise ----------------------------------------


@pytest.fixture
def c(monkeypatch: pytest.MonkeyPatch, api: Api) -> Any:
    monkeypatch.setenv("LUMTRACKER_PROVIDERS__TMDB__API_KEY", V3_KEY)
    for other in ("ANILIST", "JIKAN", "MANGADEX", "MANGAUPDATES", "OPENLIBRARY", "GOOGLEBOOKS"):
        monkeypatch.setenv(f"LUMTRACKER_PROVIDERS__{other}__ENABLED", "false")
    monkeypatch.setenv("LUMTRACKER_AGGREGATION__CACHE_IMAGES", "false")
    with TestClient(create_app(Settings())) as client:
        r = client.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        client.app.state.providers._instances["tmdb"] = make(api)  # type: ignore[attr-defined]
        yield client


def add(c: TestClient, ref: str) -> int:
    r = c.post(
        "/api/library",
        json={"provider": "tmdb", "external_id": ref, "media_type": "movie"},
    )
    assert r.status_code == 201, r.text
    return int(r.json()["media"]["id"])


def franchise(c: TestClient, media_id: int) -> list[int]:
    body = c.get(f"/api/media/{media_id}/franchise").json()
    return [p["media"]["id"] for p in body["parts"]]


def relation_count(c: TestClient) -> int:
    app: Any = c.app

    async def run() -> int:
        async with app.state.session_factory() as s:
            return int(await s.scalar(select(func.count()).select_from(MediaRelation)) or 0)

    return int(c.portal.call(run))  # type: ignore[union-attr]


def forced_refresh(c: TestClient) -> None:
    assert c.post("/api/library/refresh", json={"scope": "movie"}).status_code == 202
    deadline = time.monotonic() + 10
    while c.get("/api/library/refresh").json()["running"]:
        assert time.monotonic() < deadline
        time.sleep(0.02)


def test_one_local_part_has_no_relation_and_the_next_part_joins_it(c: TestClient) -> None:
    first = add(c, MATRIX)
    assert relation_count(c) == 0 and franchise(c, first) == [first]
    second = add(c, RELOADED)
    assert franchise(c, first) == [first, second]
    third = add(c, REVOLUTIONS)
    assert franchise(c, third) == [first, second, third]


def test_forced_refresh_is_idempotent_and_keeps_the_franchise(c: TestClient) -> None:
    ids = [add(c, m) for m in (MATRIX, RELOADED, REVOLUTIONS)]
    assert relation_count(c) > 0
    forced_refresh(c)  # converges: every part now holds both its prequel and sequel edge
    settled = relation_count(c)
    assert settled == 4
    forced_refresh(c)
    assert relation_count(c) == settled
    assert franchise(c, ids[1]) == ids


def test_existing_library_gets_relations_on_the_next_refresh(c: TestClient, api: Api) -> None:
    # The movies were added before this feature existed: no collection data was available.
    collection = api.docs.pop("collection/2344")
    ids = [add(c, m) for m in (MATRIX, RELOADED)]
    assert relation_count(c) == 0 and franchise(c, ids[0]) == [ids[0]]
    api.docs["collection/2344"] = collection
    c.app.state.providers._instances["tmdb"] = make(api)  # type: ignore[attr-defined]
    forced_refresh(c)
    assert franchise(c, ids[0]) == ids
