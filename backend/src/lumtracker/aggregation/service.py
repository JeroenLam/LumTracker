"""Aggregation service: search across providers and materialise merged ``Media`` rows.

Flow of :meth:`AggregationService.materialize` for "add this AniList item":

1. Fetch the requested item from its provider (errors propagate: the caller asked for it).
2. Follow ``cross_references`` (e.g. AniList's ``idMal``) to fetch the same work from the
   other enabled providers; for providers that gave no id, fall back to a *fuzzy title
   search* guarded by year/format compatibility and a strict similarity threshold.
3. Merge everything with field-level priorities (:mod:`lumtracker.aggregation.merge`).
4. Upsert one ``Media`` row with all external ids, titles, genres, tags, credits, images,
   units and relations, then (best effort) cache cover images.

A failing secondary provider never fails the operation; it becomes a warning.
"""

from __future__ import annotations

import asyncio
import contextvars
import logging
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.images import ImageCache, ImageFetchError
from lumtracker.aggregation.matching import (
    canonical_namespace,
    group_search_results,
    is_plausible_match,
    prepare_book_hits,
    same_book,
)
from lumtracker.aggregation.merge import (
    BOOK_FIELD_PRIORITY,
    DEFAULT_LATEST_CHAPTER_ORDER,
    FieldPriorities,
    MergedExternalId,
    MergedMedia,
    merge_details,
    merge_units,
    pick_latest_chapter,
)
from lumtracker.aggregation.pins import ISBN_PINS, PINNED_ATTRIBUTES, pinned_fields
from lumtracker.aggregation.policy import RefreshKind, RefreshPolicy
from lumtracker.config import AggregationSettings
from lumtracker.models import (
    Creator,
    ExternalId,
    Genre,
    Media,
    MediaCredit,
    MediaImage,
    MediaRelation,
    MediaTag,
    MediaTitle,
    MediaUnit,
    Tag,
)
from lumtracker.models.enums import CreditRole, ImageKind, MediaSource, MediaType
from lumtracker.models.types import utcnow
from lumtracker.providers import (
    LatestChapter,
    MediaDetails,
    MetadataProvider,
    NotFound,
    ProviderError,
    ProviderRegistry,
    SearchResult,
    UnitInfo,
)

logger = logging.getLogger(__name__)

#: ``MergedMedia`` fields copied verbatim onto the ``Media`` row.
MERGED_SCALARS = (
    "title",
    "format",
    "description",
    "start_date",
    "end_date",
    "season",
    "season_year",
    "unit_count",
    "volume_count",
    "unit_duration_minutes",
    "country_of_origin",
    "subtitle",
    "publisher",
    "language",
    "edition",
    "is_adult",
    "average_score",
)

#: Cross-reference namespaces that hold a book's ISBN (one per edition form).
ISBN_NAMESPACES = frozenset({"isbn10", "isbn13"})

#: Images worth caching locally (one of each kind).
CACHED_IMAGE_KINDS = (ImageKind.COVER, ImageKind.BANNER, ImageKind.POSTER)


async def _owner_of(session: AsyncSession, media: Media, wanted: MergedExternalId) -> int | None:
    """The media that already owns ``wanted`` at its provider (same media type), if any."""
    return await session.scalar(
        select(ExternalId.media_id).where(
            ExternalId.provider == wanted.namespace,
            ExternalId.media_type == media.media_type,
            ExternalId.external_id == wanted.external_id,
        )
    )


@dataclass(frozen=True)
class ProviderOutcome:
    """How one provider fared during a search."""

    provider: str
    ok: bool
    count: int = 0
    error: str | None = None


@dataclass(frozen=True)
class SearchGroup:
    """Search hits from different providers describing the same work.

    ``results`` is ordered by provider priority, so ``primary`` is the preferred source.
    """

    results: tuple[SearchResult, ...]

    @property
    def primary(self) -> SearchResult:
        """The hit from the highest-priority provider."""
        return self.results[0]


@dataclass(frozen=True)
class SearchOutcome:
    """Grouped results plus per-provider status (so the UI can say "AniList failed")."""

    groups: list[SearchGroup]
    providers: list[ProviderOutcome]


@dataclass
class MaterializeResult:
    """Result of materialising or refreshing a media item."""

    media: Media
    created: bool = False
    refreshed: bool = False
    #: Providers whose data went into the merge.
    sources: list[str] = field(default_factory=list)
    #: Non-fatal problems (a secondary provider failed, an id conflicted, ...).
    warnings: list[str] = field(default_factory=list)


#: Providers not to ask during the running ``refresh`` (task-local; see ``refresh(exclude=)``).
_EXCLUDED: contextvars.ContextVar[frozenset[str]] = contextvars.ContextVar(
    "aggregation_excluded_providers", default=frozenset()
)


def _authors(details: MediaDetails) -> list[str]:
    """Author names of a provider record, in credit order."""
    return [c.name for c in details.credits if c.role is CreditRole.AUTHOR]


class AggregationService:
    """Searches providers and keeps merged ``Media`` rows up to date."""

    def __init__(
        self,
        registry: ProviderRegistry,
        settings: AggregationSettings | None = None,
        *,
        images: ImageCache | None = None,
        policy: RefreshPolicy | None = None,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._registry = registry
        self._settings = settings or AggregationSettings()
        self._images = images if self._settings.cache_images else None
        self._policy = policy or RefreshPolicy.from_settings(self._settings)
        self._clock = clock

    # -- helpers ----------------------------------------------------------------------

    @property
    def priorities(self) -> FieldPriorities:
        """Field priorities: provider priority order plus configured overrides."""
        overrides = {
            **BOOK_FIELD_PRIORITY,
            "latest_chapter": DEFAULT_LATEST_CHAPTER_ORDER,
            **self._settings.field_priority,
        }
        return FieldPriorities(tuple(self._registry.names()), overrides)

    def _enabled(self, media_type: MediaType) -> list[MetadataProvider]:
        """Enabled providers for ``media_type`` minus those excluded for the running refresh."""
        excluded = _EXCLUDED.get()
        return [p for p in self._registry.enabled(media_type) if p.name not in excluded]

    async def _timed[T](self, awaitable: Awaitable[T]) -> T:
        return await asyncio.wait_for(awaitable, self._settings.provider_timeout)

    async def _safe_get(
        self, provider: MetadataProvider, external_id: str, media_type: MediaType
    ) -> MediaDetails | str:
        """Fetch details; a failure becomes a warning string instead of an exception."""
        try:
            return await self._timed(provider.get(external_id, media_type))
        except NotFound:
            return f"{provider.display_name}: id {external_id} not found"
        except ProviderError as exc:
            return f"{provider.display_name}: {exc}"
        except TimeoutError:
            return f"{provider.display_name}: timed out after {self._settings.provider_timeout:g}s"

    # -- search -----------------------------------------------------------------------

    async def search(self, query: str, media_type: MediaType, *, limit: int = 20) -> SearchOutcome:
        """Search every enabled provider that serves ``media_type``, merging duplicates.

        Hits are ordered by relevance rank first (each provider's top hit before anyone's
        second), then provider priority, so the best match from every source surfaces first.
        """
        providers = self._registry.enabled(media_type)

        async def one(p: MetadataProvider) -> tuple[ProviderOutcome, list[SearchResult]]:
            try:
                hits = await self._timed(p.search(query, media_type, limit=limit))
                if media_type is MediaType.BOOK:
                    hits = prepare_book_hits(query, hits)
            except ProviderError as exc:
                return ProviderOutcome(p.name, False, error=str(exc)), []
            except TimeoutError:
                return ProviderOutcome(
                    p.name, False, error=f"timed out after {self._settings.provider_timeout:g}s"
                ), []
            return ProviderOutcome(p.name, True, count=len(hits)), hits

        outcomes = await asyncio.gather(*(one(p) for p in providers))
        priority = {p.name: i for i, p in enumerate(providers)}
        ranked = sorted(
            (
                (rank, priority[hit.provider], hit)
                for _, hits in outcomes
                for rank, hit in enumerate(hits)
            ),
            key=lambda t: (t[0], t[1]),
        )
        grouped = group_search_results(
            [hit for _, _, hit in ranked], threshold=self._settings.match_threshold
        )
        groups = [
            SearchGroup(tuple(sorted(g, key=lambda r: priority[r.provider]))) for g in grouped
        ]
        return SearchOutcome(groups[:limit], [o for o, _ in outcomes])

    # -- materialise ------------------------------------------------------------------

    def is_stale(self, media: Media, kind: RefreshKind) -> bool:
        """Whether ``media``'s metadata or units should be refreshed now."""
        refreshed = (
            media.metadata_refreshed_at
            if kind is RefreshKind.METADATA
            else media.units_refreshed_at
        )
        return self._policy.is_stale(kind, media.release_status, refreshed, self._clock())

    async def materialize(
        self,
        session: AsyncSession,
        provider: str,
        external_id: str,
        media_type: MediaType,
        *,
        force: bool = False,
    ) -> MaterializeResult:
        """Return the local ``Media`` for a provider item, creating or refreshing it.

        Does not commit; the caller owns the transaction.
        """
        source = self._registry.get(provider)
        source.require_support(media_type)
        namespace = canonical_namespace(provider)
        existing = await self._find_existing(session, media_type, [(namespace, external_id)])
        if existing and not force and not self.is_stale(existing[0], RefreshKind.METADATA):
            return MaterializeResult(existing[0])
        primary = await self._timed(source.get(external_id, media_type))  # errors propagate
        return await self._build(session, media_type, {namespace: external_id}, {provider: primary})

    async def refresh(
        self,
        session: AsyncSession,
        media_id: int,
        *,
        force: bool = False,
        exclude: frozenset[str] = frozenset(),
    ) -> MaterializeResult:
        """Refresh a stored item using the ids it already has.

        ``force`` ignores the staleness policy (full rebuild); ``exclude`` names providers not
        to ask (a user's disabled sources).

        Metadata and episode/chapter lists have separate staleness clocks: a releasing series
        refreshes its unit list far more often than its synopsis.
        """
        media = await session.get(Media, media_id)
        if media is None:
            raise LookupError(f"media {media_id} does not exist")
        if media.source is MediaSource.MANUAL:
            # Books typed in by hand have no provider to ask: nothing to refresh (issue #88).
            return MaterializeResult(media)
        known = {e.provider: e.external_id for e in media.external_ids}
        token = _EXCLUDED.set(exclude)
        try:
            if force or self.is_stale(media, RefreshKind.METADATA):
                return await self._build(session, media.media_type, known, {})
            if self.is_stale(media, RefreshKind.UNITS):
                return await self._refresh_units(session, media, known)
            return MaterializeResult(media)
        finally:
            _EXCLUDED.reset(token)

    async def _collect(
        self,
        media_type: MediaType,
        known: Mapping[str, str],
        preloaded: Mapping[str, MediaDetails],
    ) -> tuple[dict[str, MediaDetails], dict[str, str], list[str]]:
        """Gather details from every provider that has (or can be matched to) this work.

        Returns ``(details by provider name, {namespace: id} actually used, warnings)``.
        """
        providers = self._enabled(media_type)
        by_namespace = {canonical_namespace(p.name): p for p in providers}
        sources: dict[str, MediaDetails] = dict(preloaded)
        ids: dict[str, str] = dict(known)
        warnings: list[str] = []
        tried: set[str] = set(preloaded)
        for details in preloaded.values():
            for ns, ref in details.cross_references.items():
                ids.setdefault(canonical_namespace(ns), ref)

        for _ in range(3):  # a fetched provider may reveal ids for further providers
            todo = [
                (by_namespace[ns], ref)
                for ns, ref in ids.items()
                if ns in by_namespace and by_namespace[ns].name not in tried
            ]
            if not todo:
                break
            tried.update(p.name for p, _ in todo)
            results = await asyncio.gather(*(self._safe_get(p, ref, media_type) for p, ref in todo))
            for (p, _), result in zip(todo, results, strict=True):
                if isinstance(result, str):
                    warnings.append(result)
                    continue
                sources[p.name] = result
                for ns, ref in result.cross_references.items():
                    ids.setdefault(canonical_namespace(ns), ref)

        if self._settings.fuzzy_matching and sources:
            reference = sources[self.priorities.ranked("title", sources)[0]]
            for p in providers:
                if p.name in tried:
                    continue
                match = await self._fuzzy_lookup(p, reference, media_type, warnings)
                if match is not None:
                    sources[p.name] = match
                    ids.setdefault(canonical_namespace(p.name), match.external_id)
        return sources, ids, warnings

    async def _fuzzy_lookup(
        self,
        provider: MetadataProvider,
        reference: MediaDetails,
        media_type: MediaType,
        warnings: list[str],
    ) -> MediaDetails | None:
        """Find ``reference`` at ``provider`` by title when no id is known (conservative)."""
        if media_type is MediaType.BOOK:
            return await self._fuzzy_book(provider, reference, warnings)
        ref_titles = [reference.title, *(t.title for t in reference.titles)]
        ref_year = reference.start_date.year if reference.start_date else reference.season_year
        try:
            hits = await self._timed(provider.search(reference.title, media_type, limit=5))
        except (ProviderError, TimeoutError) as exc:
            warnings.append(f"{provider.display_name}: title search failed ({exc})")
            return None
        threshold = self._settings.match_threshold
        for hit in hits:
            if not is_plausible_match(
                ref_titles,
                [hit.title],
                a_year=ref_year,
                b_year=hit.year,
                a_format=reference.format,
                b_format=hit.format,
                threshold=threshold,
            ):
                continue
            details = await self._safe_get(provider, hit.external_id, media_type)
            if isinstance(details, str):
                warnings.append(details)
                return None
            # Re-check with the full title set of the candidate before trusting it.
            candidate_titles = [details.title, *(t.title for t in details.titles)]
            if is_plausible_match(ref_titles, candidate_titles, threshold=threshold):
                return details
        return None

    async def _fuzzy_book(
        self, provider: MetadataProvider, reference: MediaDetails, warnings: list[str]
    ) -> MediaDetails | None:
        """Book twin of the fuzzy lookup: same work = shared ISBN, or same author and title.

        Years are not compared (the first publication and an edition differ), see
        :mod:`lumtracker.aggregation.matching`.
        """
        titles = [reference.title, *(t.title for t in reference.titles)]
        authors = _authors(reference)
        isbns = list(reference.cross_references.values())
        threshold = self._settings.match_threshold
        try:
            hits = await self._timed(provider.search(reference.title, MediaType.BOOK, limit=5))
        except (ProviderError, TimeoutError) as exc:
            warnings.append(f"{provider.display_name}: title search failed ({exc})")
            return None
        for hit in hits:
            if not same_book(
                titles, authors, isbns, [hit.title], hit.authors, hit.isbns, threshold=threshold
            ):
                continue
            details = await self._safe_get(provider, hit.external_id, MediaType.BOOK)
            if isinstance(details, str):
                warnings.append(details)
                return None
            # Re-check with the candidate's full title and author set before trusting it.
            if same_book(
                titles,
                authors,
                isbns,
                [details.title, *(t.title for t in details.titles)],
                _authors(details),
                details.cross_references.values(),
                threshold=threshold,
            ):
                return details
        return None

    async def _fetch_units(
        self, media_type: MediaType, ids: Mapping[str, str]
    ) -> tuple[dict[str, Sequence[UnitInfo]], list[str]]:
        """Fetch unit lists from every provider that has them and an id for this work."""
        warnings: list[str] = []
        targets = [
            (p, ids[canonical_namespace(p.name)])
            for p in self._enabled(media_type)
            if p.capabilities.has_units and canonical_namespace(p.name) in ids
        ]

        async def one(p: MetadataProvider, ref: str) -> Sequence[UnitInfo] | str:
            try:
                return await self._timed(p.get_units(ref, media_type))
            except (ProviderError, TimeoutError) as exc:
                return f"{p.display_name}: units unavailable ({exc})"

        results = await asyncio.gather(*(one(p, ref) for p, ref in targets))
        per_provider: dict[str, Sequence[UnitInfo]] = {}
        for (p, _), result in zip(targets, results, strict=True):
            if isinstance(result, str):
                warnings.append(result)
            else:
                per_provider[p.name] = result
        return per_provider, warnings

    async def _fetch_latest(
        self, media_type: MediaType, ids: Mapping[str, str]
    ) -> tuple[dict[str, LatestChapter], list[str]]:
        """Ask every provider that reports a latest chapter and knows this work."""
        warnings: list[str] = []
        targets = [
            (p, ids[canonical_namespace(p.name)])
            for p in self._enabled(media_type)
            if p.capabilities.has_latest_chapter and canonical_namespace(p.name) in ids
        ]

        async def one(p: MetadataProvider, ref: str) -> LatestChapter | None | str:
            try:
                return await self._timed(p.latest_chapter(ref, media_type))
            except (ProviderError, TimeoutError) as exc:
                return f"{p.display_name}: latest chapter unavailable ({exc})"

        results = await asyncio.gather(*(one(p, ref) for p, ref in targets))
        found: dict[str, LatestChapter] = {}
        for (p, _), result in zip(targets, results, strict=True):
            if isinstance(result, str):
                warnings.append(result)
            elif result is not None:
                found[p.name] = result
        return found, warnings

    def _apply_latest(self, media: Media, found: Mapping[str, LatestChapter]) -> bool:
        """Store the preferred latest chapter on ``media``; ``True`` when one was available.

        Nothing found leaves the stored value alone (a failed source must not erase it). A
        different source that reports a *lower* number than the stored one does not replace it:
        the fallback would otherwise drag the count down whenever the better source is down.
        """
        chosen = pick_latest_chapter(found, self.priorities)
        if chosen is None:
            return False
        stored = media.latest_chapter
        if (
            stored is not None
            and chosen.number < stored
            and chosen.provider != media.latest_chapter_source
        ):
            return True
        media.latest_chapter = chosen.number
        media.latest_chapter_source = chosen.provider
        media.latest_chapter_at = chosen.released_at
        return True

    async def _build(
        self,
        session: AsyncSession,
        media_type: MediaType,
        known: Mapping[str, str],
        preloaded: Mapping[str, MediaDetails],
    ) -> MaterializeResult:
        sources, ids, warnings = await self._collect(media_type, known, preloaded)
        if not sources:
            raise NotFound("no provider could supply this item")
        merged = merge_details(list(sources.values()), self.priorities)
        all_ids = [(e.namespace, e.external_id) for e in merged.external_ids]
        existing = await self._find_existing(session, media_type, all_ids)
        if len(existing) > 1:
            warnings.append(
                f"media {[m.id for m in existing]} share external ids; using {existing[0].id}"
            )
        per_provider_units, unit_warnings = await self._fetch_units(media_type, ids)
        warnings.extend(unit_warnings)
        units = merge_units(per_provider_units, self.priorities)
        latest, latest_warnings = await self._fetch_latest(media_type, ids)
        warnings.extend(latest_warnings)

        now = self._clock()
        media = existing[0] if existing else None
        created = media is None
        media = await self._persist(session, media, merged, warnings, now)
        self._apply_latest(media, latest)
        if per_provider_units or not any(
            p.capabilities.has_units for p in self._enabled(media_type)
        ):
            await self._upsert_units(
                session, media, units, now=now, baseline=media.units_refreshed_at is None
            )
            media.units_refreshed_at = now
        await self._cache_images(media)
        await session.flush()
        return MaterializeResult(
            media,
            created=created,
            refreshed=not created,
            sources=sorted(sources),
            warnings=warnings,
        )

    async def _refresh_units(
        self, session: AsyncSession, media: Media, known: Mapping[str, str]
    ) -> MaterializeResult:
        per_provider, warnings = await self._fetch_units(media.media_type, known)
        latest, latest_warnings = await self._fetch_latest(media.media_type, known)
        warnings.extend(latest_warnings)
        has_latest = self._apply_latest(media, latest)
        if has_latest and not per_provider and self._no_unit_sources(media.media_type):
            media.units_refreshed_at = self._clock()  # nothing else would ever mark it fresh
        if per_provider:
            now = self._clock()
            await self._upsert_units(
                session,
                media,
                merge_units(per_provider, self.priorities),
                now=now,
                baseline=media.units_refreshed_at is None,
            )
            media.units_refreshed_at = now
        await session.flush()
        return MaterializeResult(
            media,
            refreshed=bool(per_provider) or has_latest,
            sources=sorted({*per_provider, *latest}),
            warnings=warnings,
        )

    def _no_unit_sources(self, media_type: MediaType) -> bool:
        return not any(p.capabilities.has_units for p in self._enabled(media_type))

    # -- persistence ------------------------------------------------------------------

    async def _find_existing(
        self, session: AsyncSession, media_type: MediaType, ids: Iterable[tuple[str, str]]
    ) -> list[Media]:
        conditions = [
            and_(ExternalId.provider == ns, ExternalId.external_id == ref) for ns, ref in ids
        ]
        if not conditions:
            return []
        stmt = (
            select(Media)
            .join(ExternalId, ExternalId.media_id == Media.id)
            .where(Media.media_type == media_type, or_(*conditions))
            .distinct()
            .order_by(Media.id)
        )
        return list((await session.execute(stmt)).scalars().all())

    async def _persist(
        self,
        session: AsyncSession,
        media: Media | None,
        merged: MergedMedia,
        warnings: list[str],
        now: datetime,
    ) -> Media:
        if media is None:
            # Collections are initialised empty so that touching them after the flush does
            # not trigger a (forbidden) implicit lazy load on the async session.
            media = Media(
                media_type=merged.media_type,
                title=merged.title,
                titles=[],
                external_ids=[],
                genres=[],
                tag_links=[],
                credits=[],
                images=[],
                pinned_fields=[],
            )
            session.add(media)
        # Fields a user edited by hand keep their stored values (issue #121, aggregation/pins.py).
        pinned = pinned_fields(media)
        kept_attributes = {PINNED_ATTRIBUTES[name] for name in pinned & PINNED_ATTRIBUTES.keys()}
        for name in MERGED_SCALARS:
            if name not in kept_attributes:
                setattr(media, name, getattr(merged, name))
        if merged.release_status is not None:
            media.release_status = merged.release_status
        media.metadata_refreshed_at = now
        await session.flush()  # we need media.id below

        if "title" not in pinned:
            self._sync_titles(media, merged)
        await self._sync_external_ids(
            session, media, merged, warnings, kept=pinned & frozenset(ISBN_PINS)
        )
        await self._sync_genres(session, media, merged)
        await self._sync_tags(session, media, merged)
        await self._sync_credits(session, media, merged, keep_authors="authors" in pinned)
        self._sync_images(media, merged, keep_cover="cover" in pinned)
        await self._sync_relations(session, media, merged)
        await session.flush()
        return media

    @staticmethod
    def _sync_titles(media: Media, merged: MergedMedia) -> None:
        wanted = {(t.kind, t.title): t for t in merged.titles}
        media.titles = [t for t in media.titles if (t.kind, t.title) in wanted]
        have = {(t.kind, t.title) for t in media.titles}
        media.titles.extend(
            MediaTitle(kind=t.kind, title=t.title, language=t.language)
            for key, t in wanted.items()
            if key not in have
        )

    @staticmethod
    async def _sync_external_ids(
        session: AsyncSession,
        media: Media,
        merged: MergedMedia,
        warnings: list[str],
        *,
        kept: frozenset[str] = frozenset(),
    ) -> None:
        """Bring the stored external ids in line with the merge; ``kept`` namespaces are pinned."""
        by_namespace = {e.provider: e for e in media.external_ids}
        for wanted in merged.external_ids:
            if wanted.namespace in kept:
                continue
            current = by_namespace.get(wanted.namespace)
            if current is not None:
                if wanted.authoritative or current.external_id == wanted.external_id:
                    if current.external_id != wanted.external_id:
                        warnings.append(
                            f"{wanted.namespace} id changed {current.external_id} -> "
                            f"{wanted.external_id}"
                        )
                    current.external_id = wanted.external_id
                    current.url = wanted.url or current.url
                    continue
                if media.media_type is MediaType.BOOK and wanted.namespace in ISBN_NAMESPACES:
                    # A book's ISBNs follow the edition the merge picks now (a provider that
                    # joined later may supply the page count), unless another work owns it.
                    owner = await _owner_of(session, media, wanted)
                    if owner in (None, media.id):
                        current.external_id = wanted.external_id
                    else:
                        warnings.append(
                            f"{wanted.namespace}:{wanted.external_id} already belongs to "
                            f"media {owner}"
                        )
                continue
            owner = await _owner_of(session, media, wanted)
            if owner is not None and owner != media.id:
                warnings.append(
                    f"{wanted.namespace}:{wanted.external_id} already belongs to media {owner}"
                )
                continue
            media.external_ids.append(
                ExternalId(
                    media_type=media.media_type,
                    provider=wanted.namespace,
                    external_id=wanted.external_id,
                    url=wanted.url,
                )
            )

    @staticmethod
    async def _sync_genres(session: AsyncSession, media: Media, merged: MergedMedia) -> None:
        if not merged.genres:
            return
        existing = {
            g.name.casefold(): g for g in (await session.execute(select(Genre))).scalars().all()
        }
        genres: list[Genre] = []
        for name in merged.genres:
            genre = existing.get(name.casefold())
            if genre is None:
                genre = existing[name.casefold()] = Genre(name=name)
                session.add(genre)
            genres.append(genre)
        media.genres = genres

    @staticmethod
    async def _sync_tags(session: AsyncSession, media: Media, merged: MergedMedia) -> None:
        names = [t.name for t in merged.tags]
        existing = (
            {
                t.name: t
                for t in (await session.execute(select(Tag).where(Tag.name.in_(names)))).scalars()
            }
            if names
            else {}
        )
        links = {link.tag.name: link for link in media.tag_links}
        wanted_names = set(names)
        media.tag_links = [link for link in media.tag_links if link.tag.name in wanted_names]
        for dto in merged.tags:
            link = links.get(dto.name)
            if link is not None and link in media.tag_links:
                link.rank = dto.rank
                continue
            tag = existing.get(dto.name)
            if tag is None:
                tag = existing[dto.name] = Tag(
                    name=dto.name, category=dto.category, is_adult=dto.is_adult
                )
                session.add(tag)
            media.tag_links.append(MediaTag(tag=tag, rank=dto.rank))

    @staticmethod
    async def _sync_credits(
        session: AsyncSession, media: Media, merged: MergedMedia, *, keep_authors: bool = False
    ) -> None:
        """Sync the credits; with ``keep_authors`` (authors pinned) the author roles are left as
        stored, and the merge's author credits are not written."""
        credits = [c for c in merged.credits if not (keep_authors and c.role is CreditRole.AUTHOR)]
        creators: dict[tuple[str, str], Creator] = {}
        for dto in credits:
            key = (dto.kind.value, dto.name)
            if key not in creators:
                found = await session.scalar(
                    select(Creator).where(Creator.kind == dto.kind, Creator.name == dto.name)
                )
                if found is None:
                    found = Creator(kind=dto.kind, name=dto.name)
                    session.add(found)
                creators[key] = found
        wanted = {(c.kind.value, c.name, c.role) for c in credits}
        media.credits = [
            c
            for c in media.credits
            if (keep_authors and c.role is CreditRole.AUTHOR)
            or (c.creator.kind.value, c.creator.name, c.role) in wanted
        ]
        have = {(c.creator.kind.value, c.creator.name, c.role) for c in media.credits}
        for dto in credits:
            if (dto.kind.value, dto.name, dto.role) not in have:
                media.credits.append(
                    MediaCredit(
                        creator=creators[(dto.kind.value, dto.name)],
                        role=dto.role,
                        is_main=dto.is_main,
                    )
                )

    @staticmethod
    def _sync_images(media: Media, merged: MergedMedia, *, keep_cover: bool = False) -> None:
        """Sync the images; with ``keep_cover`` (cover pinned) the stored covers are left alone."""

        def pinned_cover(kind: ImageKind) -> bool:
            return keep_cover and kind is ImageKind.COVER

        wanted = {(i.kind, i.url): i for i in merged.images if not pinned_cover(i.kind)}
        media.images = [  # keeps local_path
            i for i in media.images if pinned_cover(i.kind) or (i.kind, i.url) in wanted
        ]
        have = {(i.kind, i.url) for i in media.images}
        media.images.extend(
            MediaImage(kind=i.kind, url=i.url, width=i.width, height=i.height)
            for key, i in wanted.items()
            if key not in have
        )

    async def _sync_relations(
        self, session: AsyncSession, media: Media, merged: MergedMedia
    ) -> None:
        """Store relations whose target already exists locally; others are skipped.

        Targets are only linked when the related work is in the library/database already, so
        refreshing never fans out into fetching an entire franchise.
        """
        if not merged.relations:
            return
        existing = {
            (r.target_id, r.relation_type)
            for r in (
                await session.execute(
                    select(MediaRelation).where(MediaRelation.source_id == media.id)
                )
            ).scalars()
        }
        for rel in merged.relations:
            target_type = rel.media_type or media.media_type
            target_id = await session.scalar(
                select(ExternalId.media_id).where(
                    ExternalId.provider == rel.namespace,
                    ExternalId.media_type == target_type,
                    ExternalId.external_id == rel.external_id,
                )
            )
            if target_id is None or target_id == media.id:
                continue
            if (target_id, rel.relation_type) not in existing:
                session.add(
                    MediaRelation(
                        source_id=media.id, target_id=target_id, relation_type=rel.relation_type
                    )
                )
                existing.add((target_id, rel.relation_type))

    @staticmethod
    async def _upsert_units(
        session: AsyncSession,
        media: Media,
        units: Sequence[UnitInfo],
        *,
        now: datetime,
        baseline: bool = False,
    ) -> None:
        """Insert or update units by ``(kind, season, number)``. Units are never deleted:
        a provider dropping an episode must not erase the user's progress on it.

        ``baseline`` is set for the first unit fetch of an item: its existing catalogue is
        stamped as announced so that importing a series never fires ``new_unit_available``.
        """
        current = {
            (u.kind, u.season_number, u.number): u
            for u in (
                await session.execute(select(MediaUnit).where(MediaUnit.media_id == media.id))
            ).scalars()
        }
        for dto in units:
            row = current.get((dto.kind, dto.season_number, dto.number))
            if row is None:
                session.add(
                    MediaUnit(
                        media_id=media.id,
                        kind=dto.kind,
                        season_number=dto.season_number,
                        number=dto.number,
                        title=dto.title,
                        released_at=dto.released_at,
                        duration_minutes=dto.duration_minutes,
                        first_seen_at=now,
                        announced_at=now if baseline else None,
                    )
                )
            else:
                row.title = dto.title or row.title
                row.released_at = dto.released_at or row.released_at
                row.duration_minutes = dto.duration_minutes or row.duration_minutes

    async def _cache_images(self, media: Media) -> None:
        """Best-effort download of one cover/banner/poster; failures are only logged.

        Books keep one cover: the candidates are tried in merge order (Open Library first),
        the first that caches wins, and the others are dropped so the API never serves a
        cover that was not cached (for example Open Library's 1x1 placeholder).
        """
        if self._images is None:
            return
        cache = self._images
        if media.media_type is MediaType.BOOK:
            if "cover" not in pinned_fields(media):  # a pinned cover is the user's choice
                await self._cache_book_cover(media, cache)
            return
        chosen: dict[ImageKind, MediaImage] = {}
        for image in media.images:
            if image.kind in CACHED_IMAGE_KINDS and image.kind not in chosen:
                chosen[image.kind] = image
        todo = [i for i in chosen.values() if not (i.local_path and cache.exists(i.local_path))]

        async def one(image: MediaImage) -> None:
            try:
                image.local_path = await cache.fetch(image.url)
            except Exception as exc:  # image problems must never break an import
                logger.warning("Could not cache image %s: %s", image.url, exc)

        await asyncio.gather(*(one(i) for i in todo))

    @staticmethod
    async def _cache_book_cover(media: Media, cache: ImageCache) -> None:
        candidates = [i for i in media.images if i.kind is ImageKind.COVER]
        chosen: MediaImage | None = None
        for image in candidates:
            if image.local_path and cache.exists(image.local_path):
                chosen = image
                break
            try:
                image.local_path = await cache.fetch(image.url)
            except ImageFetchError as exc:
                logger.info("Skipping cover %s: %s", image.url, exc)
                continue
            except Exception as exc:  # image problems must never break an import
                logger.warning("Could not cache image %s: %s", image.url, exc)
                continue
            chosen = image
            break
        if chosen is not None:
            media.images = [i for i in media.images if i.kind is not ImageKind.COVER or i is chosen]
