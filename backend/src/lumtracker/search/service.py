"""Search fan-out: ask every enabled provider in parallel, tolerate failures, de-duplicate.

Each provider call has its own timeout; a provider that fails or is slow only affects its own
status entry. Hits describing the same work are grouped with the aggregation matcher and,
when the database already maps several hits onto one ``Media``, merged by that mapping too.
"""

from __future__ import annotations

import asyncio
from collections import defaultdict
from dataclasses import dataclass, field
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.matching import (
    canonical_namespace,
    group_search_results,
    prepare_book_hits,
)
from lumtracker.config import AggregationSettings
from lumtracker.models import ExternalId, LibraryEntry, MediaType
from lumtracker.modules import MediaScope, types_in_scope
from lumtracker.providers import MetadataProvider, ProviderError, ProviderRegistry, SearchResult
from lumtracker.titles import TitleLanguage, display_title


class ProviderStatus(StrEnum):
    """How one provider's search ended."""

    OK = "ok"
    FAILED = "failed"
    TIMED_OUT = "timed_out"
    #: The user turned this source off (settings); it was not asked.
    DISABLED = "disabled"


@dataclass(frozen=True)
class ProviderReport:
    """Per-provider outcome."""

    provider: str
    display_name: str
    status: ProviderStatus
    count: int = 0
    error: str | None = None


@dataclass
class SearchItem:
    """One de-duplicated result: the same work as seen by one or more providers."""

    media_type: MediaType
    #: Hits ordered by provider priority; the first is the preferred source.
    sources: list[SearchResult]
    media_id: int | None = None
    library_entry_id: int | None = None

    @property
    def primary(self) -> SearchResult:
        """The hit from the highest-priority provider."""
        return self.sources[0]

    def display_title(self, language: TitleLanguage) -> str:
        """The primary title in ``language``, using the alternates of every source.

        Sources are tried in priority order, so the preferred provider's english title wins
        over a lower-priority provider's. Falls back to the primary hit's own title.
        """
        alternates = [t for s in self.sources for t in s.titles]
        return display_title(alternates, self.primary.title, language)

    @property
    def in_library(self) -> bool:
        """Whether the user already tracks this work."""
        return self.library_entry_id is not None


@dataclass
class SearchReport:
    """Results plus per-provider status."""

    items: list[SearchItem] = field(default_factory=list)
    providers: list[ProviderReport] = field(default_factory=list)
    #: Set when nothing could be asked, e.g. every source is turned off.
    message: str | None = None


def disabled_report(provider: MetadataProvider) -> ProviderReport:
    """Report for a source the user turned off: skipped, neither failed nor slow."""
    return ProviderReport(provider.name, provider.display_name, ProviderStatus.DISABLED)


def all_disabled_message(media_types: MediaScope) -> str:
    """Explain an empty result caused by the user's own source choices."""
    one = media_types[0] if media_types is not None and len(media_types) == 1 else None
    scope = f"for {one.value}" if one else "for this search"
    return f"All sources {scope} are turned off. Turn one on in Settings to search."


class SearchService:
    """Fan-out search over the enabled providers."""

    def __init__(self, registry: ProviderRegistry, settings: AggregationSettings) -> None:
        self._registry = registry
        self._settings = settings

    async def _call(
        self, provider: MetadataProvider, query: str, media_type: MediaType, limit: int
    ) -> tuple[ProviderStatus, list[SearchResult], str | None]:
        try:
            hits = await asyncio.wait_for(
                provider.search(query, media_type, limit=limit), self._settings.provider_timeout
            )
        except TimeoutError:
            return (
                ProviderStatus.TIMED_OUT,
                [],
                f"timed out after {self._settings.provider_timeout:g}s",
            )
        except ProviderError as exc:
            return ProviderStatus.FAILED, [], str(exc)
        except Exception as exc:  # noqa: BLE001  (a misbehaving provider must not fail the search)
            return ProviderStatus.FAILED, [], f"unexpected error: {type(exc).__name__}"
        if media_type is MediaType.BOOK:
            hits = prepare_book_hits(query, hits)
        return ProviderStatus.OK, hits, None

    async def search(
        self,
        session: AsyncSession,
        user_id: int,
        query: str,
        media_types: MediaScope = None,
        *,
        limit: int = 20,
        disabled: frozenset[str] = frozenset(),
        only: frozenset[str] | None = None,
    ) -> SearchReport:
        """Search all enabled providers (for ``media_types``, or every type they serve).

        ``media_types=()`` (a module without media types) asks no provider.

        ``disabled`` are the user's turned-off sources: skipped and reported as ``disabled``.
        ``only`` restricts this one request to the named providers (those not turned off).
        """
        candidates = [
            p
            for p in self._registry.enabled()
            if media_types is None or types_in_scope(p.capabilities.media_types, media_types)
        ]
        priority = {p.name: i for i, p in enumerate(candidates)}
        if only is not None:
            candidates = [p for p in candidates if p.name in only]
        providers = [p for p in candidates if p.name not in disabled]
        skipped = [disabled_report(p) for p in candidates if p.name in disabled]
        calls = [
            (p, t)
            for p in providers
            for t in types_in_scope(p.capabilities.media_types, media_types)
        ]
        results = await asyncio.gather(*(self._call(p, query, t, limit) for p, t in calls))

        report = SearchReport()
        per_provider: dict[str, list[tuple[ProviderStatus, int, str | None]]] = defaultdict(list)
        by_type: dict[MediaType, list[tuple[int, int, SearchResult]]] = defaultdict(list)
        for (p, t), (status, hits, error) in zip(calls, results, strict=True):
            per_provider[p.name].append((status, len(hits), error))
            for rank, hit in enumerate(hits):
                by_type[t].append((rank, priority[p.name], hit))
        for p in providers:
            report.providers.append(summarise(p, per_provider[p.name]))
        report.providers.extend(skipped)
        if skipped and not providers:
            report.message = all_disabled_message(media_types)

        for t in sorted(by_type, key=lambda m: m.value):
            ranked = [h for _, _, h in sorted(by_type[t], key=lambda x: (x[0], x[1]))]
            for group in group_search_results(ranked, threshold=self._settings.match_threshold):
                group.sort(key=lambda r: priority[r.provider])
                report.items.append(SearchItem(t, group))
        await self.annotate(session, user_id, report.items)
        report.items = merge_known(report.items, priority)[:limit]
        return report

    @staticmethod
    async def annotate(session: AsyncSession, user_id: int, items: list[SearchItem]) -> None:
        """Fill in ``media_id`` / ``library_entry_id`` from the database."""
        refs = {
            (canonical_namespace(s.provider), s.media_type, s.external_id)
            for item in items
            for s in item.sources
        }
        if not refs:
            return
        rows = await session.execute(
            select(
                ExternalId.provider,
                ExternalId.media_type,
                ExternalId.external_id,
                ExternalId.media_id,
            )
            .where(ExternalId.external_id.in_({r[2] for r in refs}))
            .where(ExternalId.provider.in_({r[0] for r in refs}))
        )
        known = {(p, t, e): m for p, t, e, m in rows}
        for item in items:
            for s in item.sources:
                mid = known.get((canonical_namespace(s.provider), s.media_type, s.external_id))
                if mid is not None:
                    item.media_id = mid
                    break
        media_ids = {i.media_id for i in items if i.media_id is not None}
        if media_ids:
            entries = await session.execute(
                select(LibraryEntry.media_id, LibraryEntry.id).where(
                    LibraryEntry.user_id == user_id, LibraryEntry.media_id.in_(media_ids)
                )
            )
            in_library = {m: i for m, i in entries}
            for item in items:
                if item.media_id is not None:
                    item.library_entry_id = in_library.get(item.media_id)


def summarise(
    provider: MetadataProvider, calls: list[tuple[ProviderStatus, int, str | None]]
) -> ProviderReport:
    """Fold one provider's per-media-type calls into a single status."""
    count = sum(c for _, c, _ in calls)
    statuses = {s for s, _, _ in calls}
    if not calls or ProviderStatus.OK in statuses:
        status, error = ProviderStatus.OK, None
    else:
        status = (
            ProviderStatus.TIMED_OUT
            if ProviderStatus.TIMED_OUT in statuses
            else ProviderStatus.FAILED
        )
        error = next(e for s, _, e in calls if s == status)
    return ProviderReport(provider.name, provider.display_name, status, count, error)


def merge_known(items: list[SearchItem], priority: dict[str, int]) -> list[SearchItem]:
    """Merge items the database already knows to be the same ``Media`` (cross-references)."""
    merged: list[SearchItem] = []
    seen: dict[int, SearchItem] = {}
    for item in items:
        if item.media_id is None:
            merged.append(item)
            continue
        first = seen.get(item.media_id)
        if first is None:
            seen[item.media_id] = item
            merged.append(item)
            continue
        have = {s.provider for s in first.sources}
        first.sources.extend(s for s in item.sources if s.provider not in have)
        first.sources.sort(key=lambda r: priority[r.provider])
    return merged
