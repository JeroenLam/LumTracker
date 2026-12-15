"""Matching import items to local media, and deciding how an entry changes.

Matching is by external id only, scoped per media type: ``ExternalId`` is unique on
``(provider, media_type, external_id)``; the ``mal`` id namespace is shared by the official
MyAnimeList provider (``mal``) and the Jikan proxy (``jikan``).
Everything here is read-only; writing is the service's job.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import (
    ExternalId,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaType,
)
from lumtracker.portability.schemas import FieldChange, ImportItem
from lumtracker.providers import ProviderRegistry

#: Id namespace -> providers that can serve it, most preferred first. MAL list imports use the
#: official ``mal`` provider when it is configured (it needs a Client ID) and fall back to Jikan.
NAMESPACE_PROVIDERS: dict[str, tuple[str, ...]] = {"mal": ("mal", "jikan")}
_CHUNK = 250

FIELDS = (
    "status",
    "score",
    "progress",
    "progress_volumes",
    "repeat_count",
    "started_on",
    "completed_on",
    "notes",
)
_NON_NULLABLE = frozenset({"status", "progress", "repeat_count"})

_STATUS_RANK = {
    LibraryStatus.PLANNING: 0,
    LibraryStatus.PAUSED: 1,
    LibraryStatus.DROPPED: 1,
    LibraryStatus.CURRENT: 2,
    LibraryStatus.REPEATING: 2,
    LibraryStatus.COMPLETED: 3,
}


@dataclass(slots=True)
class MediaFacts:
    """The slice of a local media item the importer needs."""

    id: int
    title: str
    unit_count: int | None
    volume_count: int | None


@dataclass(slots=True)
class Resolution:
    """Where an import item stands after looking it up locally."""

    media_id: int | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class FetchPlan:
    """A provider reference that can materialise a missing item."""

    provider: str
    external_id: str


def _chunks[T](items: Sequence[T], size: int = _CHUNK) -> Iterable[Sequence[T]]:
    for start in range(0, len(items), size):
        yield items[start : start + size]


async def resolve_items(session: AsyncSession, items: Sequence[ImportItem]) -> list[Resolution]:
    """Look every item up by external id (batched). Order matches ``items``."""
    keys = sorted(
        {(r.provider, item.media_type, r.external_id) for item in items for r in item.refs}
    )
    found: dict[tuple[str, MediaType, str], int] = {}
    for chunk in _chunks(keys):
        rows = await session.execute(
            select(
                ExternalId.provider,
                ExternalId.media_type,
                ExternalId.external_id,
                ExternalId.media_id,
            ).where(
                tuple_(ExternalId.provider, ExternalId.media_type, ExternalId.external_id).in_(
                    chunk
                )
            )
        )
        for provider, media_type, external_id, media_id in rows:
            found[(provider, media_type, external_id)] = media_id

    resolutions: list[Resolution] = []
    for item in items:
        hits = [
            (ref, found[(ref.provider, item.media_type, ref.external_id)])
            for ref in item.refs
            if (ref.provider, item.media_type, ref.external_id) in found
        ]
        resolution = Resolution()
        if hits:
            resolution.media_id = hits[0][1]
            if len({media_id for _, media_id in hits}) > 1:
                resolution.warnings.append(
                    f"{item.title}: its ids point to different local items; using "
                    f"{hits[0][0].provider}:{hits[0][0].external_id}"
                )
        resolutions.append(resolution)
    return resolutions


async def load_media_facts(
    session: AsyncSession, media_ids: Iterable[int]
) -> dict[int, MediaFacts]:
    """Titles and counts of the given media."""
    wanted = sorted(set(media_ids))
    facts: dict[int, MediaFacts] = {}
    for chunk in _chunks(wanted):
        rows = await session.execute(
            select(Media.id, Media.title, Media.unit_count, Media.volume_count).where(
                Media.id.in_(chunk)
            )
        )
        for media_id, title, unit_count, volume_count in rows:
            facts[media_id] = MediaFacts(media_id, title, unit_count, volume_count)
    return facts


async def load_entries(
    session: AsyncSession, user_id: int, media_ids: Iterable[int]
) -> dict[int, LibraryEntry]:
    """The user's existing entries for the given media, keyed by media id."""
    wanted = sorted(set(media_ids))
    entries: dict[int, LibraryEntry] = {}
    for chunk in _chunks(wanted):
        rows = await session.scalars(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user_id, LibraryEntry.media_id.in_(chunk)
            )
        )
        for entry in rows.unique():
            entries[entry.media_id] = entry
    return entries


def plan_fetch(registry: ProviderRegistry, item: ImportItem) -> tuple[FetchPlan | None, str]:
    """Pick the provider reference that can materialise ``item``.

    Returns ``(plan, reason)``; ``reason`` explains why there is no plan.
    """
    tried: list[str] = []
    for ref in item.refs:
        for name in NAMESPACE_PROVIDERS.get(ref.provider, (ref.provider,)):
            if registry.is_enabled(name) and registry.get(name).supports(item.media_type):
                return FetchPlan(name, ref.external_id), ""
            tried.append(name)
    if item.lookup_reason:  # a book whose provider lookup found nothing
        return None, item.lookup_reason
    if not item.refs:
        return None, "no external ids to look the item up with"
    names = ", ".join(sorted(set(tried)))
    return None, f"not in the local database and no enabled provider can fetch it ({names})"


# --- values and conflicts --------------------------------------------------------------------


def entry_values(item: ImportItem, facts: MediaFacts | None) -> tuple[dict[str, Any], list[str]]:
    """The field values an import would write, adjusted to what is known about the media.

    Non-exact sources never carry ``None`` values (they cannot clear data). Counters are
    clamped to the known unit/volume counts so the library's own validation stays satisfied.
    """
    values: dict[str, Any] = {name: getattr(item, name) for name in FIELDS}
    if not item.exact:
        values = {k: v for k, v in values.items() if v is not None or k in _NON_NULLABLE}
    warnings: list[str] = []
    if facts is not None:
        count = facts.unit_count
        if count is not None and values["progress"] > count:
            warnings.append(f"progress {values['progress']} exceeds {count} units, clamped")
            values["progress"] = count
        vol = values.get("progress_volumes")
        if vol is not None and facts.volume_count is not None and vol > facts.volume_count:
            warnings.append(f"volume progress {vol} exceeds {facts.volume_count}, clamped")
            values["progress_volumes"] = facts.volume_count
        if (
            not item.exact
            and values["status"] is LibraryStatus.COMPLETED
            and values["progress"] == 0
            and count
        ):
            values["progress"] = count  # "completed" without a counter means everything
    started, finished = values.get("started_on"), values.get("completed_on")
    if started and finished and finished < started:
        warnings.append("completion date is before the start date; completion date dropped")
        values.pop("completed_on")
        if item.exact:
            values["completed_on"] = None
    return values, warnings


def _display(value: object) -> str | int | None:
    if value is None or isinstance(value, int):
        return value
    if isinstance(value, date):
        return value.isoformat()
    return str(value)  # strings and string enums


def entry_changes(entry: LibraryEntry, values: Mapping[str, Any]) -> list[FieldChange]:
    """Fields in ``values`` that differ from the existing ``entry``."""
    return [
        FieldChange(field=name, current=_display(getattr(entry, name)), incoming=_display(value))
        for name, value in values.items()
        if getattr(entry, name) != value
    ]


def incoming_is_newer(entry: LibraryEntry, values: Mapping[str, Any]) -> bool:
    """Whether the incoming data is further along than the existing entry."""
    if values["progress"] != entry.progress:
        return bool(values["progress"] > entry.progress)
    if values["repeat_count"] != entry.repeat_count:
        return bool(values["repeat_count"] > entry.repeat_count)
    return _STATUS_RANK[values["status"]] > _STATUS_RANK[entry.status]


def merge_values(entry: LibraryEntry, values: Mapping[str, Any]) -> dict[str, Any]:
    """``merge-newer-progress``: take incoming progress data if it is further along.

    Otherwise keep what the entry has and only fill in what it lacks (score, notes, dates,
    volume progress). The repeat count and volume progress never go down.
    """
    if incoming_is_newer(entry, values):
        merged = dict(values)
    else:
        merged = {
            name: value
            for name, value in values.items()
            if name not in _NON_NULLABLE and getattr(entry, name) is None
        }
    for name in ("repeat_count", "progress_volumes"):
        if name in merged and merged[name] is not None:
            merged[name] = max(merged[name], getattr(entry, name) or 0)
    return merged
