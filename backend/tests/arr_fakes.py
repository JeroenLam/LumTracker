"""Test doubles shared by the Sonarr and Radarr tests (never the real network).

The fixtures under ``tests/fixtures/sonarr`` and ``tests/fixtures/radarr`` are hand-written to
match the documented Servarr v3 response shapes; the sandbox cannot reach a real instance.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.aggregation.service import AggregationService
from lumtracker.config import AggregationSettings, ProviderConfig
from lumtracker.integrations import SyncContext
from lumtracker.models import ExternalId, LibraryEntry, LibraryStatus, Media, MediaType
from lumtracker.providers import ProviderRegistry
from lumtracker.providers.sources.tmdb import TMDBProvider
from test_provider_tmdb import V3_KEY, Api, make

FIXTURES = Path(__file__).parent / "fixtures"
API_KEY = "sk-servarr-0123456789abcdef"


def fixture(service: str, name: str) -> Any:
    return json.loads((FIXTURES / service / name).read_text(encoding="utf-8"))


class FakeServarr:
    """A scripted Servarr v3 server.

    ``docs`` maps a path to its JSON answer; ``docs_q`` maps ``(path, "key=value")`` to a more
    specific answer. ``status_for`` forces an HTTP status for a path. POSTs to the list path
    are appended to it with a new id; every request is recorded.
    """

    def __init__(self, service: str, list_path: str, *, key: str = API_KEY) -> None:
        self.service = service
        self.list_path = list_path
        self.key = key
        self.docs: dict[str, Any] = {
            "/api/v3/system/status": fixture(service, "system_status.json"),
            "/api/v3/rootfolder": fixture(service, "rootfolder.json"),
            "/api/v3/qualityprofile": fixture(service, "qualityprofile.json"),
            "/api/v3/tag": fixture(service, "tag.json"),
            "/api/v3/queue": fixture(service, "queue.json"),
            list_path: fixture(service, f"{'series' if service == 'sonarr' else 'movie'}.json"),
        }
        self.docs_q: dict[tuple[str, str], Any] = {}
        self.status_for: dict[str, int] = {}
        self.headers_for: dict[str, dict[str, str]] = {}
        self.requests: list[httpx.Request] = []
        self.posted: list[dict[str, Any]] = []
        self.commands: list[dict[str, Any]] = []
        self.put: list[tuple[str, dict[str, Any]]] = []
        self.raise_for: dict[str, Exception] = {}
        self.ignore_filters = False  # behave like old versions that ignore ?tvdbId=

    def paths(self) -> list[str]:
        return [r.url.path for r in self.requests]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        path = request.url.path
        if path in self.raise_for:
            raise self.raise_for[path]
        if request.headers.get("x-api-key") != self.key:
            return httpx.Response(401, json={"error": "Unauthorized"})
        if path in self.status_for:
            return httpx.Response(
                self.status_for[path],
                json={"message": "scripted failure"},
                headers=self.headers_for.get(path, {}),
            )
        if request.method == "POST" and path == "/api/v3/command":
            body = json.loads(request.content)
            self.commands.append(body)
            return httpx.Response(201, json={"id": 900 + len(self.commands), **body})
        if request.method == "POST" and path == self.list_path:
            body = json.loads(request.content)
            created = {**body, "id": 500 + len(self.posted)}
            self.posted.append(body)
            self.docs[self.list_path].append(created)
            return httpx.Response(201, json=created)
        if request.method == "PUT":
            self.put.append((path, json.loads(request.content)))
            return httpx.Response(202, json=json.loads(request.content))
        for name, value in request.url.params.items():
            doc = self.docs_q.get((path, f"{name}={value}"))
            if doc is not None:
                return httpx.Response(200, json=copy.deepcopy(doc))
        if path in self.docs:
            doc = copy.deepcopy(self.docs[path])
            filters = {k: v for k, v in request.url.params.items() if k.endswith("Id")}
            if isinstance(doc, list) and filters and not self.ignore_filters:
                doc = [d for d in doc if all(str(d.get(k)) == v for k, v in filters.items())]
            return httpx.Response(200, json=doc)
        return httpx.Response(404, json={"message": "NotFound"})


def make_aggregation() -> AggregationService:
    """TMDB over its own fixtures (see ``test_provider_tmdb``); nothing else is enabled."""
    registry = ProviderRegistry(
        {"tmdb": ProviderConfig.model_validate({"api_key": V3_KEY})},
        {"tmdb": TMDBProvider},
        factory=lambda cls, options: make(Api()),
    )
    return AggregationService(
        registry, AggregationSettings(fuzzy_matching=False, cache_images=False)
    )


async def add_media(
    factory: async_sessionmaker[AsyncSession],
    media_type: MediaType,
    title: str,
    ids: dict[str, str],
    *,
    user_id: int | None = None,
    status: LibraryStatus = LibraryStatus.PLANNING,
) -> int:
    """Insert a media item (and optionally a library entry for ``user_id``); returns its id."""
    async with factory() as session:
        media = Media(media_type=media_type, title=title)
        media.external_ids = [
            ExternalId(media_type=media_type, provider=p, external_id=i) for p, i in ids.items()
        ]
        session.add(media)
        await session.flush()
        if user_id is not None:
            session.add(LibraryEntry(user_id=user_id, media_id=media.id, status=status))
        await session.commit()
        return media.id


async def entries(ctx: SyncContext) -> dict[str, LibraryStatus]:
    """``title -> status`` of the user's library."""
    from sqlalchemy import select

    async with ctx.session_factory() as session:
        rows = await session.execute(
            select(Media.title, LibraryEntry.status)
            .join(Media, Media.id == LibraryEntry.media_id)
            .where(LibraryEntry.user_id == ctx.user_id)
        )
        return {title: status for title, status in rows}


Handler = Callable[[httpx.Request], httpx.Response]
