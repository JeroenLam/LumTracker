"""Discovery fan-out: ask every capable provider, drop what the user already has, de-duplicate.

The flow mirrors search (``docs/search.md``) so both behave alike:

1. pick the enabled providers that can serve the request (``can_discover`` /
   ``capabilities.has_recommendations``); providers without the capability are simply not asked,
2. call them in parallel, each with its own timeout and a short-lived cache; a failure only
   affects that provider's status entry,
3. group hits describing the same work across providers (the aggregation matcher),
4. annotate with what LumTracker already knows and **remove** works the user tracks, works in
   the same franchise as a tracked work, and (for "because") the source work itself.

See ``docs/discovery.md``.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.matching import (
    canonical_namespace,
    group_search_results,
    normalize_title,
)
from lumtracker.config import AggregationSettings
from lumtracker.franchise.service import franchise_members
from lumtracker.models import ExternalId, LibraryEntry, Media, MediaTitle, MediaType
from lumtracker.modules import MediaScope, types_in_scope
from lumtracker.providers import (
    DiscoveryKind,
    MetadataProvider,
    ProviderError,
    ProviderRegistry,
    SearchResult,
    Season,
    TTLCache,
)
from lumtracker.search.service import (
    ProviderReport,
    ProviderStatus,
    SearchItem,
    SearchService,
    all_disabled_message,
    disabled_report,
    merge_known,
    summarise,
)

#: Providers are asked for more than the page size because exclusion removes hits.
OVERFETCH = 2
MAX_FETCH = 50
_CACHE_ENTRIES = 256


class SourceNotFound(Exception):  # noqa: N818
    """The library entry / media a "because" request refers to does not exist."""


@dataclass(frozen=True)
class BecauseSource:
    """The work recommendations were requested for."""

    media_id: int
    title: str
    media_type: MediaType


@dataclass
class DiscoverReport:
    """Items (none of them in the library) plus per-provider status."""

    items: list[SearchItem] = field(default_factory=list)
    providers: list[ProviderReport] = field(default_factory=list)
    because: BecauseSource | None = None
    #: Set when nothing could be asked because the user turned every capable source off.
    message: str | None = None


class DiscoveryCache:
    """Short-lived cache of per-provider lists, shared by all requests of one app.

    Only successful lists are stored. The library annotation and exclusion run on every
    request, so adding a work to the library takes effect immediately.
    """

    def __init__(self, ttl: float) -> None:
        self.ttl = ttl
        self._cache = TTLCache(ttl=ttl, max_entries=_CACHE_ENTRIES) if ttl > 0 else None

    def get(self, key: tuple[object, ...]) -> list[SearchResult] | None:
        if self._cache is None:
            return None
        hit, value = self._cache.get(repr(key))
        return list(value) if hit else None

    def set(self, key: tuple[object, ...], value: list[SearchResult]) -> None:
        if self._cache is not None:
            self._cache.set(repr(key), list(value))


Hits = Awaitable[list[SearchResult]]
Fetch = Callable[[], Hits]


class DiscoveryService:
    """Seasonal, trending, popular and recommendation lists across providers."""

    def __init__(
        self,
        registry: ProviderRegistry,
        settings: AggregationSettings,
        cache: DiscoveryCache | None = None,
    ) -> None:
        self._registry = registry
        self._settings = settings
        self._cache = cache or DiscoveryCache(settings.discovery_cache_seconds)

    # -- public API -------------------------------------------------------------------

    async def discover(
        self,
        session: AsyncSession,
        user_id: int,
        kind: DiscoveryKind,
        media_types: MediaScope = None,
        *,
        season: Season | None = None,
        year: int | None = None,
        limit: int = 20,
        disabled: frozenset[str] = frozenset(),
    ) -> DiscoverReport:
        """A seasonal/trending/popular list without anything the user already tracks.

        ``disabled`` are the user's turned-off sources: not asked, reported as ``disabled``.
        """
        fetch_limit = _fetch_limit(limit)
        calls: list[tuple[MetadataProvider, MediaType, Fetch, tuple[object, ...]]] = []
        skipped: dict[str, MetadataProvider] = {}
        for provider in self._registry.enabled():
            for mtype in types_in_scope(provider.capabilities.media_types, media_types):
                if not provider.can_discover(kind, mtype):
                    continue
                if provider.name in disabled:
                    skipped[provider.name] = provider
                    continue
                key = ("list", provider.name, kind.value, mtype.value, season, year, fetch_limit)

                def fetch(
                    p: MetadataProvider = provider, t: MediaType = mtype
                ) -> Awaitable[list[SearchResult]]:
                    return p.discover(kind, t, season=season, year=year, limit=fetch_limit)

                calls.append((provider, mtype, fetch, key))
        return await self._run(session, user_id, calls, limit, skipped=list(skipped.values()))

    async def because(
        self,
        session: AsyncSession,
        user_id: int,
        *,
        entry_id: int | None = None,
        media_id: int | None = None,
        limit: int = 20,
        disabled: frozenset[str] = frozenset(),
        scope: MediaScope = None,
    ) -> DiscoverReport:
        """Recommendations similar to one work, given a library entry id or a media id.

        Raises :class:`SourceNotFound` when the entry (of this user) or media does not exist.
        With a ``scope`` that does not contain the work's type nothing is asked (an empty list).
        """
        source = await self._source(session, user_id, entry_id, media_id)
        refs = await self._external_ids(session, source)
        fetch_limit = _fetch_limit(limit)
        calls: list[tuple[MetadataProvider, MediaType, Fetch, tuple[object, ...]]] = []
        skipped: list[MetadataProvider] = []
        in_scope_ = scope is None or source.media_type in scope
        for provider in self._registry.enabled(source.media_type) if in_scope_ else ():
            if not provider.capabilities.has_recommendations:
                continue
            external_id = refs.get(canonical_namespace(provider.name))
            if external_id is None:
                continue  # the work is unknown to this provider; nothing to ask
            if provider.name in disabled:
                skipped.append(provider)
                continue
            key = ("because", provider.name, source.media_type.value, external_id, fetch_limit)

            def fetch(
                p: MetadataProvider = provider, ref: str = external_id
            ) -> Awaitable[list[SearchResult]]:
                return p.recommendations(ref, source.media_type, limit=fetch_limit)

            calls.append((provider, source.media_type, fetch, key))
        report = await self._run(
            session, user_id, calls, limit, exclude={source.media_id}, skipped=skipped
        )
        report.because = source
        return report

    # -- internals --------------------------------------------------------------------

    async def _call(
        self, provider: MetadataProvider, fetch: Fetch, key: tuple[object, ...]
    ) -> tuple[ProviderStatus, list[SearchResult], str | None]:
        cached = self._cache.get(key)
        if cached is not None:
            return ProviderStatus.OK, cached, None
        try:
            hits = await asyncio.wait_for(fetch(), self._settings.provider_timeout)
        except TimeoutError:
            return (
                ProviderStatus.TIMED_OUT,
                [],
                f"timed out after {self._settings.provider_timeout:g}s",
            )
        except ProviderError as exc:
            return ProviderStatus.FAILED, [], str(exc)
        except Exception as exc:  # noqa: BLE001  (a misbehaving provider must not fail the page)
            return ProviderStatus.FAILED, [], f"unexpected error: {type(exc).__name__}"
        self._cache.set(key, hits)
        return ProviderStatus.OK, hits, None

    async def _run(
        self,
        session: AsyncSession,
        user_id: int,
        calls: list[tuple[MetadataProvider, MediaType, Fetch, tuple[object, ...]]],
        limit: int,
        *,
        exclude: Iterable[int] = (),
        skipped: list[MetadataProvider] | None = None,
    ) -> DiscoverReport:
        providers = list(dict.fromkeys(p for p, _, _, _ in calls))
        priority = {p.name: i for i, p in enumerate(self._registry.enabled())}
        outcomes = await asyncio.gather(*(self._call(p, fetch, key) for p, _, fetch, key in calls))

        report = DiscoverReport()
        per_provider: dict[str, list[tuple[ProviderStatus, int, str | None]]] = defaultdict(list)
        by_type: dict[MediaType, list[tuple[int, int, SearchResult]]] = defaultdict(list)
        for (p, t, _, _), (status, hits, error) in zip(calls, outcomes, strict=True):
            per_provider[p.name].append((status, len(hits), error))
            for rank, hit in enumerate(hits):
                by_type[t].append((rank, priority[p.name], hit))
        report.providers = [summarise(p, per_provider[p.name]) for p in providers]
        if skipped:
            report.providers.extend(disabled_report(p) for p in skipped)
            if not providers:
                report.message = all_disabled_message(None)

        items: list[SearchItem] = []
        for t in sorted(by_type, key=lambda m: m.value):
            ranked = [h for _, _, h in sorted(by_type[t], key=lambda x: (x[0], x[1]))]
            for group in group_search_results(ranked, threshold=self._settings.match_threshold):
                group.sort(key=lambda r: priority[r.provider])
                items.append(SearchItem(t, group))
        await SearchService.annotate(session, user_id, items)
        items = merge_known(items, priority)
        report.items = await self._without_owned(session, user_id, items, set(exclude))
        report.items = report.items[:limit]
        return report

    @staticmethod
    async def _without_owned(
        session: AsyncSession, user_id: int, items: list[SearchItem], extra: set[int]
    ) -> list[SearchItem]:
        """Drop tracked works, their franchise mates, ``extra`` works and same-titled works."""
        tracked = set(
            await session.scalars(
                select(LibraryEntry.media_id).where(LibraryEntry.user_id == user_id)
            )
        )
        blocked = await franchise_members(session, tracked | extra)
        titles = await _tracked_titles(session, tracked) if items else set()
        kept: list[SearchItem] = []
        for item in items:
            if item.in_library or (item.media_id is not None and item.media_id in blocked):
                continue
            # Works LumTracker has no id mapping for (e.g. a title only known under another
            # provider) are matched by exact normalised title and type as a safety net.
            if item.media_id is None and any(
                (item.media_type, normalize_title(s.title)) in titles for s in item.sources
            ):
                continue
            kept.append(item)
        return kept

    @staticmethod
    async def _source(
        session: AsyncSession, user_id: int, entry_id: int | None, media_id: int | None
    ) -> BecauseSource:
        if entry_id is not None:
            media_id = await session.scalar(
                select(LibraryEntry.media_id).where(
                    LibraryEntry.id == entry_id, LibraryEntry.user_id == user_id
                )
            )
        row = (
            (
                await session.execute(
                    select(Media.id, Media.title, Media.media_type).where(Media.id == media_id)
                )
            ).one_or_none()
            if media_id is not None
            else None
        )
        if row is None:
            raise SourceNotFound("no such library entry or media")
        return BecauseSource(media_id=row[0], title=row[1], media_type=row[2])

    @staticmethod
    async def _external_ids(session: AsyncSession, source: BecauseSource) -> dict[str, str]:
        rows = await session.execute(
            select(ExternalId.provider, ExternalId.external_id).where(
                ExternalId.media_id == source.media_id
            )
        )
        return {canonical_namespace(p): e for p, e in rows}


async def _tracked_titles(session: AsyncSession, media_ids: set[int]) -> set[tuple[MediaType, str]]:
    """``(type, normalised title)`` of every title and alias of the tracked works."""
    if not media_ids:
        return set()
    out: set[tuple[MediaType, str]] = set()
    ids = sorted(media_ids)
    for i in range(0, len(ids), 500):
        chunk = ids[i : i + 500]
        for mtype, title in await session.execute(
            select(Media.media_type, Media.title).where(Media.id.in_(chunk))
        ):
            out.add((mtype, normalize_title(title)))
        for mtype, title in await session.execute(
            select(Media.media_type, MediaTitle.title)
            .join(Media, Media.id == MediaTitle.media_id)
            .where(MediaTitle.media_id.in_(chunk))
        ):
            out.add((mtype, normalize_title(title)))
    return out


def _fetch_limit(limit: int) -> int:
    return min(MAX_FETCH, max(limit, limit * OVERFETCH))
