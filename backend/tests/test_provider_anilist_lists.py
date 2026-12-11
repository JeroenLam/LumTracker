"""AniList user lists (``fetch_media_list``), replayed through a mock transport."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from lumtracker.models.enums import MediaType
from lumtracker.providers import NotFound, ProviderError, UnsupportedMediaType
from lumtracker.providers.sources.anilist import AniListProvider


def entry(media_id: int, **kw: Any) -> dict[str, Any]:
    return {"status": "CURRENT", "score": 80, "progress": 1, "media": {"id": media_id}, **kw}


def make(
    pages: list[dict[str, Any]], status: int = 200
) -> tuple[AniListProvider, list[dict[str, Any]]]:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        index = min(body["variables"]["chunk"] - 1, len(pages) - 1)
        return httpx.Response(status, json=pages[index])

    return AniListProvider({}, transport=httpx.MockTransport(handler)), seen


def collection(lists: list[Any], more: bool = False) -> dict[str, Any]:
    return {"data": {"MediaListCollection": {"hasNextChunk": more, "lists": lists}}}


async def test_chunks_are_followed_and_deduplicated() -> None:
    provider, seen = make(
        [
            collection(
                [
                    {"isCustomList": False, "entries": [entry(1), entry(2)]},
                    {"isCustomList": True, "entries": [entry(3)]},
                ],
                more=True,
            ),
            collection([{"isCustomList": False, "entries": [entry(2), entry(4), "junk", {}]}]),
        ]
    )
    entries = await provider.fetch_media_list("lum", MediaType.ANIME)
    assert [e["media"]["id"] for e in entries] == [1, 2, 4]
    assert [s["variables"]["chunk"] for s in seen] == [1, 2]
    assert seen[0]["variables"] == {"user": "lum", "type": "ANIME", "chunk": 1, "perChunk": 500}
    assert "score(format: POINT_100)" in seen[0]["query"]
    await provider.aclose()


async def test_user_lists_are_never_cached() -> None:
    provider, seen = make([collection([])])
    assert await provider.fetch_media_list("lum", MediaType.MANGA) == []
    assert await provider.fetch_media_list("lum", MediaType.MANGA) == []
    assert len(seen) == 2
    await provider.aclose()


async def test_unknown_user_is_not_found() -> None:
    provider, _ = make([{"errors": [{"message": "User not found", "status": 404}]}], status=404)
    with pytest.raises(NotFound, match="user 'ghost' not found"):
        await provider.fetch_media_list("ghost", MediaType.ANIME)
    await provider.aclose()


async def test_malformed_response() -> None:
    provider, _ = make([{"data": {"MediaListCollection": None}}])
    with pytest.raises(ProviderError, match="malformed"):
        await provider.fetch_media_list("lum", MediaType.ANIME)
    await provider.aclose()


async def test_unsupported_media_type() -> None:
    provider, _ = make([collection([])])
    with pytest.raises(UnsupportedMediaType):
        await provider.fetch_media_list("lum", MediaType.MOVIE)
    await provider.aclose()
