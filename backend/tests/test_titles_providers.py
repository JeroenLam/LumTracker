"""Alternate titles on search hits, per provider. Hand-written fixtures; no network."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from lumtracker.models import MediaType, TitleKind
from lumtracker.providers.sources.anilist import AniListProvider
from lumtracker.providers.sources.jikan import JikanProvider
from lumtracker.providers.sources.mangadex import MangaDexProvider
from lumtracker.providers.sources.tmdb import TMDBProvider

FIXTURES = Path(__file__).parent / "fixtures"
K = TitleKind


def alt(hit: Any) -> dict[TitleKind, str]:
    return {t.kind: t.title for t in hit.titles}


def fx(*parts: str) -> Any:
    return json.loads(FIXTURES.joinpath(*parts).read_text(encoding="utf-8"))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch: pytest.MonkeyPatch) -> None:
    async def instant(_: float) -> None:
        return None

    monkeypatch.setattr("lumtracker.providers.client.asyncio.sleep", instant)


async def test_anilist_search_carries_all_three_titles() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=fx("anilist", "search_anime.json"))

    provider = AniListProvider({}, transport=httpx.MockTransport(handler))
    hits = await provider.search("frieren", MediaType.ANIME, limit=5)
    first, second = hits[0], hits[1]
    assert first.title == "Sousou no Frieren"
    assert alt(first) == {
        K.ROMAJI: "Sousou no Frieren",
        K.ENGLISH: "Frieren: Beyond Journey's End",
        K.NATIVE: "葬送のフリーレン",
    }
    # Only english + native present: romaji is simply absent, never invented.
    assert set(alt(second)) == {K.ENGLISH, K.NATIVE}


async def test_jikan_search_uses_titles_list_and_flat_fields() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=fx("jikan", "anime_search.json"))

    provider = JikanProvider({}, transport=httpx.MockTransport(handler))
    hits = await provider.search("frieren", MediaType.ANIME, limit=5)
    assert alt(hits[0]) == {
        K.ENGLISH: "Frieren: Beyond Journey's End",
        K.ROMAJI: "Sousou no Frieren",
        K.NATIVE: "葬送のフリーレン",
    }


async def test_jikan_flat_fields_are_the_fallback_without_titles_list() -> None:
    body = {
        "pagination": {"has_next_page": False},
        "data": [
            {
                "mal_id": 5,
                "url": "https://myanimelist.net/anime/5",
                "title": "Cowboy Bebop",
                "title_english": "Cowboy Bebop EN",
                "title_japanese": "カウボーイビバップ",
                "type": "TV",
            },
            {"mal_id": 6, "title": "Plain", "type": "TV", "titles": "garbage"},
        ],
    }
    provider = JikanProvider(
        {}, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))
    )
    first, second = await provider.search("x", MediaType.ANIME, limit=5)
    assert alt(first) == {
        K.ENGLISH: "Cowboy Bebop EN",
        K.ROMAJI: "Cowboy Bebop",
        K.NATIVE: "カウボーイビバップ",
    }
    assert alt(second) == {K.ROMAJI: "Plain"}


async def test_mangadex_search_classifies_alt_titles_by_language_code() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=fx("mangadex", "search_berserk.json"))

    provider = MangaDexProvider(None, transport=httpx.MockTransport(handler))
    hits = await provider.search("berserk", MediaType.MANGA, limit=5)
    assert alt(hits[0]) == {
        K.ENGLISH: "Berserk",
        K.ROMAJI: "Beruseruku",
        K.NATIVE: "ベルセルク",
    }


async def test_mangadex_english_only_in_alt_titles_and_first_one_wins() -> None:
    body = {
        "result": "ok",
        "data": [
            {
                "id": "801513ba-a712-498c-8f57-cae55b38cc92",
                "type": "manga",
                "attributes": {
                    "title": {"ja-ro": "Shingeki no Kyojin"},
                    "altTitles": [
                        {"en": "Attack on Titan"},
                        {"en": "AoT"},
                        {"ja": "進撃の巨人"},
                        {"fr": "L'Attaque des Titans"},
                    ],
                    "originalLanguage": "ja",
                },
                "relationships": [],
            }
        ],
    }
    provider = MangaDexProvider(
        None, transport=httpx.MockTransport(lambda r: httpx.Response(200, json=body))
    )
    (hit,) = await provider.search("aot", MediaType.MANGA, limit=5)
    assert alt(hit) == {
        K.ENGLISH: "Attack on Titan",
        K.ROMAJI: "Shingeki no Kyojin",
        K.NATIVE: "進撃の巨人",
    }


async def test_tmdb_search_translated_title_is_english_and_original_is_native() -> None:
    body = {
        "page": 1,
        "total_pages": 1,
        "results": [
            {
                "id": 110492,
                "name": "Alice in Borderland",
                "original_name": "今際の国のアリス",
                "original_language": "ja",
                "first_air_date": "2020-12-10",
            },
            {
                "id": 95396,
                "name": "Severance",
                "original_name": "Severance",
                "original_language": "en",
            },
            {"id": 7, "original_name": "Only Original", "original_language": "fr"},
        ],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/3/")
        if path == "configuration":
            return httpx.Response(200, json=fx("tmdb", "configuration.json"))
        return httpx.Response(200, json=body)

    provider = TMDBProvider(
        {"api_key": "0123456789abcdef0123456789abcdef"}, transport=httpx.MockTransport(handler)
    )
    hits = await provider.search("alice", MediaType.SERIES, limit=5)
    by_id = {h.external_id: h for h in hits}
    assert alt(by_id["110492"]) == {K.ENGLISH: "Alice in Borderland", K.NATIVE: "今際の国のアリス"}
    assert alt(by_id["95396"]) == {K.ENGLISH: "Severance"}  # identical original is not repeated
    assert alt(by_id["7"]) == {K.NATIVE: "Only Original"}  # untranslated: not claimed as english
    assert by_id["7"].title == "Only Original"


async def test_tmdb_movie_search_titles() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        path = request.url.path.removeprefix("/3/")
        if path == "configuration":
            return httpx.Response(200, json=fx("tmdb", "configuration.json"))
        return httpx.Response(200, json=fx("tmdb", "search_movie_p1.json"))

    provider = TMDBProvider(
        {"api_key": "0123456789abcdef0123456789abcdef"}, transport=httpx.MockTransport(handler)
    )
    hits = await provider.search("matrix", MediaType.MOVIE, limit=1)
    assert alt(hits[0]) == {K.ENGLISH: "The Matrix"}
