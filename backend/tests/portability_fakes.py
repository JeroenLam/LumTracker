"""Scripted providers and helpers shared by the import/export tests. Never touches the network."""

from __future__ import annotations

import asyncio
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, ClassVar

from fastapi.testclient import TestClient

from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings
from lumtracker.models import (
    CreatorKind,
    CreditRole,
    ExternalId,
    Media,
    MediaFormat,
    MediaType,
    MediaUnit,
    UnitKind,
)
from lumtracker.providers import (
    CreditDTO,
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderCapabilities,
    ProviderRegistry,
    ProviderUnavailable,
    SearchResult,
    UnitInfo,
)


@dataclass
class World:
    """What the fake providers know, and a log of what was asked."""

    details: dict[tuple[str, str, MediaType], MediaDetails] = field(default_factory=dict)
    lists: dict[tuple[str, MediaType], list[dict[str, Any]]] = field(default_factory=dict)
    broken: set[tuple[str, str]] = field(default_factory=set)
    crash: set[tuple[str, str]] = field(default_factory=set)
    delay: float = 0.0
    calls: list[tuple[str, str]] = field(default_factory=list)
    running: int = 0
    max_running: int = 0
    unit_count: int = 3

    def add(
        self, provider: str, ref: str, media_type: MediaType = MediaType.ANIME, **kw: Any
    ) -> None:
        base: dict[str, Any] = {
            "provider": provider,
            "external_id": ref,
            "media_type": media_type,
            "title": f"{provider} {ref}",
            "format": MediaFormat.TV if media_type is MediaType.ANIME else MediaFormat.MANGA,
            "unit_count": 3,
        }
        self.details[(provider, ref, media_type)] = MediaDetails(**{**base, **kw})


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
        return []

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        w = self.world
        w.calls.append((self.name, external_id))
        w.running += 1
        w.max_running = max(w.max_running, w.running)
        try:
            if w.delay:
                await asyncio.sleep(w.delay)
            if (self.name, external_id) in w.broken:
                raise ProviderUnavailable("boom", provider=self.name)
            if (self.name, external_id) in w.crash:
                raise RuntimeError("bug")
            try:
                return w.details[(self.name, external_id, media_type)]
            except KeyError:
                raise NotFound(external_id, provider=self.name) from None
        finally:
            w.running -= 1

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        kind = UnitKind.EPISODE if media_type is MediaType.ANIME else UnitKind.CHAPTER
        return [UnitInfo(kind=kind, number=n) for n in range(1, self.world.unit_count + 1)]


class AniList(Scripted):
    name: ClassVar[str] = "anilist"
    display_name: ClassVar[str] = "AniList"

    async def fetch_media_list(self, username: str, media_type: MediaType) -> list[dict[str, Any]]:
        if (username, media_type) not in self.world.lists:
            raise NotFound(f"AniList user {username!r} not found", provider=self.name)
        if username == "broken":
            raise ProviderUnavailable("down", provider=self.name)
        return list(self.world.lists[(username, media_type)])


class Jikan(Scripted):
    name: ClassVar[str] = "jikan"
    display_name: ClassVar[str] = "Jikan"


class Mal(Scripted):
    name: ClassVar[str] = "mal"
    display_name: ClassVar[str] = "MyAnimeList"


def install(
    client: TestClient, world: World, *, jikan: bool = True, anilist: bool = True, mal: bool = False
) -> ProviderRegistry:
    """Swap the app's providers for scripted fakes."""
    app: Any = client.app
    settings = app.state.settings
    settings.aggregation = AggregationSettings(provider_timeout=2, cache_images=False)
    classes: dict[str, type[MetadataProvider]] = {}
    if anilist:
        classes["anilist"] = AniList
    if mal:
        classes["mal"] = Mal
    if jikan:
        classes["jikan"] = Jikan
    registry = ProviderRegistry(
        classes=classes,
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    app.state.providers = registry
    app.state.aggregation = AggregationService(registry, settings.aggregation)
    return registry


def seed_media(
    client: TestClient,
    title: str,
    ids: Mapping[str, str],
    *,
    media_type: MediaType = MediaType.ANIME,
    unit_count: int | None = 12,
    units: int = 12,
    volume_count: int | None = None,
) -> int:
    """Insert a media item with external ids (and episode/chapter units) directly."""
    app: Any = client.app
    factory = app.state.session_factory

    async def run() -> int:
        async with factory() as s:
            media = Media(
                media_type=media_type,
                title=title,
                format=(
                    MediaFormat.TV
                    if media_type is MediaType.ANIME
                    else MediaFormat.NOVEL
                    if media_type is MediaType.BOOK
                    else MediaFormat.MANGA
                ),
                unit_count=unit_count,
                volume_count=volume_count,
            )
            media.external_ids = [
                ExternalId(media_type=media_type, provider=p, external_id=i) for p, i in ids.items()
            ]
            kind = UnitKind.EPISODE if media_type is MediaType.ANIME else UnitKind.CHAPTER
            rows = 0 if media_type is MediaType.BOOK else units  # a page counter, no unit rows
            media.units = [MediaUnit(kind=kind, number=float(n)) for n in range(1, rows + 1)]
            s.add(media)
            await s.commit()
            return media.id

    return int(client.portal.call(run))  # type: ignore[union-attr]


def wait_for_job(
    client: TestClient,
    job_id: str,
    *,
    timeout: float = 10.0,
    until: Callable[[dict[str, Any]], bool] | None = None,
) -> dict[str, Any]:
    """Poll a job until it finishes (or ``until`` holds)."""
    deadline = time.monotonic() + timeout
    while True:
        body: dict[str, Any] = client.get(f"/api/import/jobs/{job_id}").json()
        if until(body) if until else body["state"] in ("done", "failed"):
            return body
        assert time.monotonic() < deadline, f"job did not finish: {body}"
        time.sleep(0.02)


# --- books (Goodreads / StoryGraph lookups) ----------------------------------------------------


@dataclass
class BookWorld:
    """Scripted book providers: search hits by ``(provider, query)`` and works by id."""

    hits: dict[tuple[str, str], list[SearchResult]] = field(default_factory=dict)
    works: dict[tuple[str, str], MediaDetails] = field(default_factory=dict)
    broken: set[str] = field(default_factory=set)
    searches: list[tuple[str, str]] = field(default_factory=list)
    gets: list[tuple[str, str]] = field(default_factory=list)

    def work(
        self,
        provider: str,
        external_id: str,
        title: str,
        *,
        authors: tuple[str, ...] = (),
        pages: int | None = None,
    ) -> None:
        """Register a work: its details carry the title, the authors and the page count."""
        credits = tuple(
            CreditDTO(name=a, kind=CreatorKind.PERSON, role=CreditRole.AUTHOR, is_main=True)
            for a in authors
        )
        self.works[(provider, external_id)] = MediaDetails(
            provider=provider,
            external_id=external_id,
            media_type=MediaType.BOOK,
            title=title,
            format=MediaFormat.NOVEL,
            unit_count=pages,
            credits=credits,
        )

    def hit(self, provider: str, query: str, external_id: str, title: str) -> None:
        """Make ``query`` find ``external_id`` (titled ``title``) at ``provider``."""
        result = SearchResult(
            provider=provider, external_id=external_id, media_type=MediaType.BOOK, title=title
        )
        self.hits.setdefault((provider, query), []).append(result)


class _BookProvider(MetadataProvider):
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.BOOK}), has_images=False
    )

    def __init__(self, options: Mapping[str, Any] | None = None, *, world: BookWorld) -> None:
        super().__init__(options)
        self.world = world

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.world.searches.append((self.name, query))
        if self.name in self.world.broken:
            raise ProviderUnavailable("boom", provider=self.name)
        return list(self.world.hits.get((self.name, query), []))[:limit]

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.world.gets.append((self.name, external_id))
        try:
            return self.world.works[(self.name, external_id)]
        except KeyError:
            raise NotFound(external_id, provider=self.name) from None


class OpenLibraryFake(_BookProvider):
    name: ClassVar[str] = "openlibrary"
    display_name: ClassVar[str] = "Open Library"


class GoogleBooksFake(_BookProvider):
    name: ClassVar[str] = "googlebooks"
    display_name: ClassVar[str] = "Google Books"


def install_books(client: TestClient, world: BookWorld, *, google: bool = True) -> ProviderRegistry:
    """Swap the app's providers for the book fakes (Open Library, and Google Books if asked)."""
    app: Any = client.app
    settings = app.state.settings
    settings.aggregation = AggregationSettings(provider_timeout=2, cache_images=False)
    classes: dict[str, type[MetadataProvider]] = {"openlibrary": OpenLibraryFake}
    if google:
        classes["googlebooks"] = GoogleBooksFake
    registry = ProviderRegistry(
        classes=classes,
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    app.state.providers = registry
    app.state.aggregation = AggregationService(registry, settings.aggregation)
    return registry
