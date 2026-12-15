"""Search, media detail and add-by-external-id, driven by scripted fake providers."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from conftest import PASSWORD
from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings
from lumtracker.models import (
    Media,
    MediaRelation,
    MediaType,
    RelationType,
    UnitKind,
)
from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    TitleKind,
)
from lumtracker.providers import (
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderRegistry,
    ProviderUnavailable,
    SearchResult,
    UnitInfo,
)
from lumtracker.providers.dto import CreditDTO, ImageDTO, TagDTO, TitleDTO


@dataclass
class World:
    hits: dict[str, list[SearchResult]] = field(default_factory=dict)
    details: dict[tuple[str, str], MediaDetails] = field(default_factory=dict)
    broken: set[str] = field(default_factory=set)
    crash: set[str] = field(default_factory=set)
    slow: set[str] = field(default_factory=set)


class Scripted(MetadataProvider):
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.ANIME, MediaType.MANGA}), has_units=True
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: World) -> None:
        super().__init__(options)
        self.world = world

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        if self.name in self.world.slow:
            await asyncio.sleep(5)
        if self.name in self.world.broken:
            raise ProviderUnavailable("boom", provider=self.name)
        if self.name in self.world.crash:
            raise RuntimeError("bug")
        return [h for h in self.world.hits.get(self.name, []) if h.media_type == media_type][:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        if self.name in self.world.slow:
            await asyncio.sleep(5)
        if self.name in self.world.broken:
            raise ProviderUnavailable("boom", provider=self.name)
        try:
            return self.world.details[(self.name, external_id)]
        except KeyError:
            raise NotFound(external_id, provider=self.name) from None

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        return [UnitInfo(kind=UnitKind.EPISODE, number=n) for n in (1, 2)]


class AniList(Scripted):
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"


class Jikan(Scripted):
    name: ClassVar[str] = "jikan"
    display_name: ClassVar[str] = "Jikan"


class MangaDexFake(Scripted):
    name: ClassVar[str] = "mangadex"
    display_name: ClassVar[str] = "MangaDex"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA})
    )


def hit(provider: str, ref: str, title: str, **kw: Any) -> SearchResult:
    base: dict[str, Any] = {
        "provider": provider,
        "external_id": ref,
        "media_type": MediaType.ANIME,
        "title": title,
    }
    return SearchResult(**{**base, **kw})


def details(provider: str, ref: str, **kw: Any) -> MediaDetails:
    base: dict[str, Any] = {
        "provider": provider,
        "external_id": ref,
        "media_type": MediaType.ANIME,
        "title": "Frieren",
        "format": MediaFormat.TV,
    }
    return MediaDetails(**{**base, **kw})


@pytest.fixture
def world() -> World:
    w = World()
    w.hits = {
        "anilist": [hit("anilist", "154587", "Frieren", year=2023, cover_url="https://i/a.jpg")],
        "jikan": [
            hit("jikan", "52991", "Frieren", year=2023, description="Elf mage"),
            hit("jikan", "1", "Cowboy Bebop", year=1998),
        ],
        "mangadex": [hit("mangadex", "md1", "Frieren", media_type=MediaType.MANGA, year=2020)],
    }
    w.details = {
        ("anilist", "154587"): details(
            "anilist",
            "154587",
            titles=(TitleDTO(kind=TitleKind.ROMAJI, title="Sousou no Frieren"),),
            genres=("Fantasy",),
            tags=(TagDTO(name="Elf", rank=80),),
            credits=(
                CreditDTO(
                    name="Madhouse", kind=CreatorKind.COMPANY, role=CreditRole.STUDIO, is_main=True
                ),
            ),
            images=(ImageDTO(kind=ImageKind.COVER, url="https://i/c.jpg"),),
            cross_references={"mal": "52991"},
        ),
        ("jikan", "52991"): details("jikan", "52991"),
        ("anilist", "9"): details("anilist", "9", title="Frieren Prequel"),
    }
    return w


@pytest.fixture
def setup(auth_client: TestClient, world: World) -> TestClient:
    """The signed-in client, with the app's providers swapped for scripted fakes."""
    app: Any = auth_client.app
    settings = app.state.settings
    settings.aggregation = AggregationSettings(provider_timeout=0.2, cache_images=False)
    registry = ProviderRegistry(
        classes={"anilist": AniList, "jikan": Jikan, "mangadex": MangaDexFake},
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    app.state.providers = registry
    app.state.aggregation = AggregationService(registry, settings.aggregation)
    return auth_client


def names(body: dict[str, Any]) -> dict[str, str]:
    return {p["provider"]: p["status"] for p in body["providers"]}


# --- search ------------------------------------------------------------------------------


def test_requires_auth(client: TestClient) -> None:
    assert client.get("/api/search", params={"q": "x"}).status_code == 401
    assert client.get("/api/media/1").status_code == 401


def test_search_dedupes_across_providers(setup: TestClient) -> None:
    r = setup.get("/api/search", params={"q": "frieren", "type": "anime"})
    assert r.status_code == 200
    body = r.json()
    assert names(body) == {"anilist": "ok", "jikan": "ok"}
    titles = [x["title"] for x in body["results"]]
    assert titles == ["Frieren", "Cowboy Bebop"]
    frieren = body["results"][0]
    assert [s["provider"] for s in frieren["sources"]] == ["anilist", "jikan"]
    assert frieren["cover_url"] == "https://i/a.jpg"
    assert frieren["description"] == "Elf mage"
    assert frieren["year"] == 2023
    assert frieren["media_id"] is None and frieren["in_library"] is False
    counts = {p["provider"]: p["count"] for p in body["providers"]}
    assert counts == {"anilist": 1, "jikan": 2}


def test_search_all_types(setup: TestClient) -> None:
    body = setup.get("/api/search", params={"q": "frieren"}).json()
    kinds = sorted((x["media_type"], x["title"]) for x in body["results"])
    assert ("manga", "Frieren") in kinds and ("anime", "Frieren") in kinds
    assert set(names(body)) == {"anilist", "jikan", "mangadex"}


def test_search_module_scopes_types_and_providers(setup: TestClient) -> None:
    def get(**q: str) -> dict[str, Any]:
        r = setup.get("/api/search", params={"q": "frieren", **q})
        assert r.status_code == 200, r.text
        return dict(r.json())

    watch = get(module="watch")
    assert {(x["media_type"], x["title"]) for x in watch["results"]} == {
        ("anime", "Frieren"),
        ("anime", "Cowboy Bebop"),
    }
    assert set(names(watch)) == {"anilist", "jikan"}  # MangaDex serves nothing of Watch
    read = get(module="read")
    assert [(x["media_type"], x["title"]) for x in read["results"]] == [("manga", "Frieren")]
    assert set(names(read)) == {"anilist", "jikan", "mangadex"}
    # `type` inside the module narrows further; outside it nothing is asked.
    assert {x["media_type"] for x in get(module="watch", type="anime")["results"]} == {"anime"}
    outside = get(module="watch", type="manga")
    assert outside["results"] == [] and outside["providers"] == []
    # Games has no media types: an empty, successful search.
    games = get(module="games")
    assert games["results"] == [] and games["providers"] == [] and games["message"] is None


def test_partial_failure(setup: TestClient, world: World) -> None:
    world.broken.add("jikan")
    world.crash.add("mangadex")
    body = setup.get("/api/search", params={"q": "frieren"}).json()
    status = {p["provider"]: p for p in body["providers"]}
    assert status["anilist"]["status"] == "ok"
    assert status["jikan"]["status"] == "failed" and "boom" in status["jikan"]["error"]
    assert status["mangadex"]["status"] == "failed"
    assert [x["title"] for x in body["results"]] == ["Frieren"]


def test_timeout_does_not_fail_search(setup: TestClient, world: World) -> None:
    world.slow.add("jikan")
    r = setup.get("/api/search", params={"q": "frieren", "type": "anime"})
    assert r.status_code == 200
    body = r.json()
    assert names(body) == {"anilist": "ok", "jikan": "timed_out"}
    assert len(body["results"]) == 1


def test_all_providers_failing_still_200(setup: TestClient, world: World) -> None:
    world.broken.update({"anilist", "jikan"})
    r = setup.get("/api/search", params={"q": "x", "type": "anime"})
    assert r.status_code == 200 and r.json()["results"] == []


def test_validation(setup: TestClient) -> None:
    assert setup.get("/api/search").status_code == 422
    assert setup.get("/api/search", params={"q": "   "}).status_code == 422
    assert setup.get("/api/search", params={"q": "x", "type": "nope"}).status_code == 422
    assert setup.get("/api/search", params={"q": "x", "limit": 0}).status_code == 422


def test_limit(setup: TestClient) -> None:
    body = setup.get("/api/search", params={"q": "x", "type": "anime", "limit": 1}).json()
    assert len(body["results"]) == 1


# --- add by external reference + library flags ---------------------------------------------


REF = {"provider": "anilist", "external_id": "154587", "media_type": "anime"}


def test_add_by_external_id(setup: TestClient) -> None:
    r = setup.post("/api/library", json={**REF, "status": "current"})
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["media"]["title"] == "Frieren" and body["status"] == "current"
    assert body["media"]["genres"] == ["Fantasy"]
    # Idempotent materialisation: the same reference again is a conflict, not a duplicate.
    assert setup.post("/api/library", json=REF).status_code == 409


def test_search_flags_known_and_library(setup: TestClient) -> None:
    setup.post("/api/library", json=REF)
    body = setup.get("/api/search", params={"q": "frieren", "type": "anime"}).json()
    frieren, bebop = body["results"]
    assert frieren["media_id"] is not None and frieren["in_library"] is True
    assert frieren["library_entry_id"] is not None
    assert bebop["media_id"] is None and bebop["in_library"] is False


def test_search_known_but_not_in_library(setup: TestClient) -> None:
    setup.post("/api/library", json=REF)
    entry = setup.get("/api/library").json()["items"][0]
    setup.delete(f"/api/library/{entry['id']}")
    frieren = setup.get("/api/search", params={"q": "frieren", "type": "anime"}).json()["results"][
        0
    ]
    assert frieren["media_id"] == entry["media"]["id"]
    assert frieren["in_library"] is False


def test_search_merges_hits_known_to_be_same_media(setup: TestClient, world: World) -> None:
    # Titles differ too much to match fuzzily, but cross-references tied them in the DB.
    setup.post("/api/library", json=REF)
    world.hits["jikan"] = [hit("jikan", "52991", "Sousou no Sotsugyou", year=2023)]
    body = setup.get("/api/search", params={"q": "x", "type": "anime"}).json()
    assert len(body["results"]) == 1
    assert [s["provider"] for s in body["results"][0]["sources"]] == ["anilist", "jikan"]


def test_other_users_library_not_flagged(setup: TestClient) -> None:
    setup.post("/api/library", json=REF)
    setup.post("/api/users", json={"username": "bob", "password": PASSWORD})
    setup.post("/api/auth/logout")
    assert (
        setup.post("/api/auth/login", json={"username": "bob", "password": PASSWORD}).status_code
        == 200
    )
    frieren = setup.get("/api/search", params={"q": "frieren", "type": "anime"}).json()["results"][
        0
    ]
    assert frieren["media_id"] is not None and frieren["in_library"] is False
    assert setup.get(f"/api/media/{frieren['media_id']}").json()["library_entry_id"] is None


def test_add_validation(setup: TestClient) -> None:
    assert setup.post("/api/library", json={}).status_code == 422
    assert setup.post("/api/library", json={"media_id": 1, **REF}).status_code == 422
    assert setup.post("/api/library", json={"provider": "anilist"}).status_code == 422
    assert (
        setup.post("/api/library", json={"provider": "anilist", "external_id": "1"}).status_code
        == 422
    )


def test_add_external_errors(setup: TestClient, world: World) -> None:
    missing = {**REF, "external_id": "nope"}
    assert setup.post("/api/library", json=missing).status_code == 404
    assert setup.post("/api/library", json={**REF, "provider": "ghost"}).status_code == 422
    # mangadex serves manga only
    assert setup.post("/api/library", json={**REF, "provider": "mangadex"}).status_code == 422
    world.broken.add("anilist")
    assert setup.post("/api/library", json=REF).status_code == 502
    world.broken.discard("anilist")
    world.slow.add("anilist")
    assert setup.post("/api/library", json=REF).status_code == 504


def test_add_by_media_id_still_works(setup: TestClient) -> None:
    setup.post("/api/library", json=REF)
    entry = setup.get("/api/library").json()["items"][0]
    setup.delete(f"/api/library/{entry['id']}")
    r = setup.post("/api/library", json={"media_id": entry["media"]["id"]})
    assert r.status_code == 201
    assert setup.post("/api/library", json={"media_id": 999}).status_code == 404


# --- media detail ---------------------------------------------------------------------------


def test_media_detail(setup: TestClient) -> None:
    setup.post("/api/library", json=REF)
    mid = setup.get("/api/library").json()["items"][0]["media"]["id"]
    r = setup.get(f"/api/media/{mid}")
    assert r.status_code == 200
    d = r.json()
    assert d["title"] == "Frieren" and d["genres"] == ["Fantasy"]
    assert {t["title"] for t in d["titles"]} >= {"Sousou no Frieren"}
    assert d["tags"][0]["name"] == "Elf" and d["tags"][0]["rank"] == 80
    assert d["credits"][0]["name"] == "Madhouse"
    assert d["images"][0]["url"] == "https://i/c.jpg"
    providers = {e["provider"] for e in d["external_ids"]}
    assert {"anilist", "mal"} <= providers
    assert [u["number"] for u in d["units"]] == [1.0, 2.0]
    assert d["library_entry_id"] is not None
    assert d["relations"] == []


def test_media_detail_relations_and_not_in_library(setup: TestClient) -> None:
    setup.post("/api/library", json=REF)
    setup.post("/api/library", json={**REF, "external_id": "9"})
    factory: Any = setup.app.state.session_factory  # type: ignore[attr-defined]

    async def link() -> tuple[int, int]:
        async with factory() as s:
            a, b = (await s.scalars(select(Media).order_by(Media.id))).all()
            s.add(MediaRelation(source_id=a.id, target_id=b.id, relation_type=RelationType.PREQUEL))
            await s.commit()
            return a.id, b.id

    a, b = setup.portal.call(link)  # type: ignore[union-attr]
    d = setup.get(f"/api/media/{a}").json()
    assert d["relations"][0]["relation_type"] == "prequel"
    assert d["relations"][0]["media"]["id"] == b


def test_media_detail_404(setup: TestClient) -> None:
    assert setup.get("/api/media/12345").status_code == 404
