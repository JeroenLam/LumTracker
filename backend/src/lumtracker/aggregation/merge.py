"""Pure merging of per-provider metadata into one record.

Nothing here touches the database or the network: :func:`merge_details` takes the
:class:`~lumtracker.providers.dto.MediaDetails` each provider returned for the *same work* and
produces a single :class:`MergedMedia`; :func:`merge_units` does the same for episode/chapter
lists. Which provider wins a field is decided by :class:`FieldPriorities`.

Rules, by kind of field:

* **Scalars** (title, description, status, counts, score, ...): the first provider, in
  priority order for that field group, that has a value wins. Missing values are filled from
  lower-priority providers.
* **Collections** (titles, genres, tags, credits, images, relations): unioned and
  de-duplicated, ordered by priority.
* **Paired fields** that must stay consistent come from a single provider: ``start_date`` with
  ``end_date``, and ``season`` with ``season_year``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date

from lumtracker.aggregation.matching import canonical_namespace
from lumtracker.models.enums import (
    MediaFormat,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
)
from lumtracker.providers.dto import (
    CreditDTO,
    ImageDTO,
    LatestChapter,
    MediaDetails,
    TagDTO,
    TitleDTO,
    UnitInfo,
)

#: Field groups whose winner can be configured (``aggregation.field_priority``).
FIELD_GROUPS: tuple[str, ...] = (
    "title",
    "description",
    "status",
    "format",
    "dates",
    "season",
    "counts",
    "duration",
    "country",
    "score",
    "units",
    "latest_chapter",
    "edition",
)

#: Built-in provider order for book field groups (``media_type == book``), used under the
#: user's ``aggregation.field_priority``. Only book providers appear here, so anime, manga and
#: video merges are unaffected. ``title`` also orders the collections (genres, credits,
#: covers), so Open Library leads for those too. ``isbn`` is not a group: ISBNs follow the
#: edition that supplied the page count, see :func:`merge_details`.
BOOK_FIELD_PRIORITY: dict[str, tuple[str, ...]] = {
    "title": ("openlibrary", "googlebooks"),
    "dates": ("openlibrary", "googlebooks"),
    "status": ("openlibrary", "googlebooks"),
    "description": ("googlebooks", "openlibrary"),
    "counts": ("googlebooks", "openlibrary"),
    "edition": ("googlebooks", "openlibrary"),
}

#: Provider order for the ``latest_chapter`` group unless ``aggregation.field_priority`` sets
#: one: MangaUpdates tracks releases of running series, MangaDex is the fallback.
DEFAULT_LATEST_CHAPTER_ORDER: tuple[str, ...] = ("mangaupdates", "mangadex")


@dataclass(frozen=True)
class FieldPriorities:
    """Provider preference per field group.

    ``default`` is the global order (normally the providers' configured priorities);
    ``overrides`` maps a field group to a preferred order. Providers an override does not
    mention still participate, after the listed ones, in ``default`` order.
    """

    default: tuple[str, ...] = ()
    overrides: Mapping[str, Sequence[str]] = field(default_factory=dict)

    def ranked(self, group: str, providers: Iterable[str]) -> list[str]:
        """``providers`` sorted by preference for ``group`` (unknown ones last, by name)."""
        index: dict[str, int] = {}
        for name in (*self.overrides.get(group, ()), *self.default):
            index.setdefault(name, len(index))  # first mention wins, so overrides beat default
        return sorted(set(providers), key=lambda p: (index.get(p, len(index)), p))


@dataclass(frozen=True)
class MergedRelation:
    """A relation to another work, expressed in a provider namespace id."""

    namespace: str
    external_id: str
    relation_type: RelationType
    media_type: MediaType | None = None
    title: str | None = None


@dataclass(frozen=True)
class MergedExternalId:
    """One identifier of the merged work at some provider namespace."""

    namespace: str
    external_id: str
    url: str | None = None
    #: True when a provider reported its *own* id (as opposed to a cross-reference).
    authoritative: bool = False


@dataclass
class MergedMedia:
    """The merged record, ready to be persisted."""

    media_type: MediaType
    title: str
    format: MediaFormat | None = None
    release_status: ReleaseStatus | None = None
    titles: list[TitleDTO] = field(default_factory=list)
    description: str | None = None
    start_date: date | None = None
    end_date: date | None = None
    season: str | None = None
    season_year: int | None = None
    unit_count: int | None = None
    volume_count: int | None = None
    unit_duration_minutes: int | None = None
    country_of_origin: str | None = None
    subtitle: str | None = None
    publisher: str | None = None
    language: str | None = None
    edition: str | None = None
    is_adult: bool = False
    average_score: float | None = None
    genres: list[str] = field(default_factory=list)
    tags: list[TagDTO] = field(default_factory=list)
    credits: list[CreditDTO] = field(default_factory=list)
    images: list[ImageDTO] = field(default_factory=list)
    relations: list[MergedRelation] = field(default_factory=list)
    external_ids: list[MergedExternalId] = field(default_factory=list)
    #: Which provider supplied the winning value for each scalar field group (diagnostics).
    sources: dict[str, str] = field(default_factory=dict)


def _first[T](
    ranked: Sequence[MediaDetails], getter: Callable[[MediaDetails], T | None]
) -> tuple[T | None, str | None]:
    """First non-empty value in ``ranked`` and the provider it came from."""
    for details in ranked:
        value = getter(details)
        if value is not None and value != "":
            return value, details.provider
    return None, None


def merge_details(sources: Sequence[MediaDetails], priorities: FieldPriorities) -> MergedMedia:
    """Merge details of the same work from several providers.

    Raises :class:`ValueError` for no sources or sources of different media types.
    """
    if not sources:
        raise ValueError("merge_details needs at least one source")
    media_type = sources[0].media_type
    if any(s.media_type != media_type for s in sources):
        raise ValueError("cannot merge sources of different media types")
    by_provider = {s.provider: s for s in sources}
    if len(by_provider) != len(sources):
        raise ValueError("duplicate provider among sources")

    def ranked(group: str) -> list[MediaDetails]:
        return [by_provider[p] for p in priorities.ranked(group, by_provider)]

    used: dict[str, str] = {}

    def pick[T](
        group: str, getter: Callable[[MediaDetails], T | None], key: str | None = None
    ) -> T | None:
        value, provider = _first(ranked(group), getter)
        if provider is not None:
            used[key or group] = provider
        return value

    title = pick("title", lambda d: d.title)
    assert title is not None  # every DTO has a non-empty title

    merged = MergedMedia(media_type=media_type, title=title)
    merged.description = pick("description", lambda d: d.description)
    merged.release_status = pick("status", lambda d: d.release_status)
    merged.format = pick("format", lambda d: d.format)
    merged.unit_count = pick("counts", lambda d: d.unit_count, "unit_count")
    merged.volume_count = pick("counts", lambda d: d.volume_count, "volume_count")
    merged.unit_duration_minutes = pick("duration", lambda d: d.unit_duration_minutes)
    merged.country_of_origin = pick("country", lambda d: d.country_of_origin)
    merged.average_score = pick("score", lambda d: d.average_score)
    merged.subtitle = pick("edition", lambda d: d.subtitle, "subtitle")
    merged.publisher = pick("edition", lambda d: d.publisher, "publisher")
    merged.language = pick("edition", lambda d: d.language, "language")
    merged.edition = pick("edition", lambda d: d.edition, "edition")
    merged.is_adult = any(s.is_adult for s in sources)

    # Dates come as a pair from one provider so start/end stay consistent.
    dated = next((d for d in ranked("dates") if d.start_date is not None), None)
    if dated is not None:
        merged.start_date, merged.end_date = dated.start_date, dated.end_date
        used["dates"] = dated.provider
    else:
        merged.end_date = pick("dates", lambda d: d.end_date)
    seasoned = next((d for d in ranked("season") if d.season_year is not None), None)
    if seasoned is not None:
        merged.season, merged.season_year = seasoned.season, seasoned.season_year
        used["season"] = seasoned.provider

    order = ranked("title")
    merged.titles = _merge_titles(order, merged.title)
    merged.genres = _merge_genres(order)
    merged.tags = _merge_tags(order)
    merged.credits = _merge_credits(order)
    merged.images = _merge_images(order)
    merged.relations = _merge_relations(order)
    cross_order = order
    if media_type is MediaType.BOOK:
        # The edition that gave the page count gives the ISBNs first (the same book), then
        # the other providers fill the keys it lacks.
        names = priorities.ranked("edition", by_provider)
        count_provider = used.get("unit_count")
        if count_provider in by_provider:
            names = [count_provider, *(p for p in names if p != count_provider)]
        cross_order = [by_provider[p] for p in names]
    merged.external_ids = _merge_external_ids(order, cross_order)
    merged.sources = used
    return merged


def _merge_titles(order: Sequence[MediaDetails], display: str) -> list[TitleDTO]:
    seen: set[tuple[TitleKind, str]] = set()
    out: list[TitleDTO] = []
    for details in order:
        for t in details.titles:
            key = (t.kind, t.title.casefold())
            if key not in seen:
                seen.add(key)
                out.append(t)
    if not any(t.title.casefold() == display.casefold() for t in out):
        out.insert(0, TitleDTO(kind=TitleKind.ROMAJI, title=display))
    return out


def _merge_genres(order: Sequence[MediaDetails]) -> list[str]:
    seen: dict[str, str] = {}
    for details in order:
        for genre in details.genres:
            name = genre.strip()
            if name:
                seen.setdefault(name.casefold(), name)
    return list(seen.values())


def _merge_tags(order: Sequence[MediaDetails]) -> list[TagDTO]:
    merged: dict[str, TagDTO] = {}
    for details in order:
        for tag in details.tags:
            key = tag.name.casefold()
            current = merged.get(key)
            if current is None:
                merged[key] = tag
                continue
            rank = max((r for r in (current.rank, tag.rank) if r is not None), default=None)
            merged[key] = current.model_copy(
                update={
                    "rank": rank,
                    "category": current.category or tag.category,
                    "is_adult": current.is_adult or tag.is_adult,
                }
            )
    return list(merged.values())


def _merge_credits(order: Sequence[MediaDetails]) -> list[CreditDTO]:
    merged: dict[tuple[str, str, str], CreditDTO] = {}
    for details in order:
        for credit in details.credits:
            key = (credit.name.casefold(), credit.kind.value, credit.role.value)
            current = merged.get(key)
            if current is None:
                merged[key] = credit
            elif credit.is_main and not current.is_main:
                merged[key] = current.model_copy(update={"is_main": True})
    return list(merged.values())


def _merge_images(order: Sequence[MediaDetails]) -> list[ImageDTO]:
    seen: set[tuple[str, str]] = set()
    out: list[ImageDTO] = []
    for details in order:
        for image in details.images:
            key = (image.kind.value, image.url)
            if key not in seen:
                seen.add(key)
                out.append(image)
    return out


def _merge_relations(order: Sequence[MediaDetails]) -> list[MergedRelation]:
    seen: set[tuple[str, str, RelationType]] = set()
    out: list[MergedRelation] = []
    for details in order:
        namespace = canonical_namespace(details.provider)
        for rel in details.relations:
            key = (namespace, rel.external_id, rel.relation_type)
            if key not in seen:
                seen.add(key)
                out.append(
                    MergedRelation(
                        namespace, rel.external_id, rel.relation_type, rel.media_type, rel.title
                    )
                )
    return out


def _merge_external_ids(
    order: Sequence[MediaDetails], cross_order: Sequence[MediaDetails] | None = None
) -> list[MergedExternalId]:
    """Own ids win over cross-references; among cross-references the higher priority wins.

    ``cross_order`` (default ``order``) decides which provider's cross-reference wins a
    namespace; for books it is the edition order, so ISBNs come from one edition.
    """
    own: dict[str, MergedExternalId] = {}
    cross: dict[str, MergedExternalId] = {}
    for details in order:
        namespace = canonical_namespace(details.provider)
        own.setdefault(
            namespace,
            MergedExternalId(namespace, details.external_id, details.url, authoritative=True),
        )
    for details in cross_order if cross_order is not None else order:
        for namespace, external_id in details.cross_references.items():
            ns = canonical_namespace(namespace)
            if ns not in own:
                cross.setdefault(ns, MergedExternalId(ns, external_id))
    return [*own.values(), *cross.values()]


# --- Units ----------------------------------------------------------------------------


def merge_units(
    per_provider: Mapping[str, Sequence[UnitInfo]], priorities: FieldPriorities
) -> list[UnitInfo]:
    """Merge episode/chapter lists from several providers.

    Units are identified by ``(kind, season_number, number)``. For each unit, every field
    (title, release date, duration) is taken from the highest-priority provider (group
    ``"units"``) that has it, so e.g. AniList's airing dates and Jikan's episode titles
    combine. The result is sorted by season then number.
    """
    order = priorities.ranked("units", per_provider)
    merged: dict[tuple[str, int, float], UnitInfo] = {}
    for provider in order:
        for unit in per_provider[provider]:
            key = (unit.kind.value, unit.season_number, unit.number)
            current = merged.get(key)
            if current is None:
                merged[key] = unit
                continue
            fill = {
                name: getattr(unit, name)
                for name in ("title", "released_at", "duration_minutes")
                if getattr(current, name) is None and getattr(unit, name) is not None
            }
            if fill:
                merged[key] = current.model_copy(update=fill)
    return sorted(merged.values(), key=lambda u: (u.kind.value, u.season_number, u.number))


def pick_latest_chapter(
    per_provider: Mapping[str, LatestChapter], priorities: FieldPriorities
) -> LatestChapter | None:
    """The latest chapter of the highest-priority provider (group ``"latest_chapter"``).

    Providers are tried in order and the first one that has a number wins; a lower-priority
    provider is only a fallback, never a tie-break on the bigger number (a source that tracks
    releases of the series beats one that merely lists a feed).
    """
    ranked = priorities.ranked("latest_chapter", per_provider)
    return per_provider[ranked[0]] if ranked else None
