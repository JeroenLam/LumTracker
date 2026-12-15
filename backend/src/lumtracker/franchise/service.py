"""Franchise grouping computed from stored ``MediaRelation`` rows (see ``docs/franchise.md``).

A franchise is a connected component of the undirected graph whose edges are the relations
in :data:`FRANCHISE_RELATIONS`. Nothing is stored: components are recomputed on every read
from one query over the (small, integer-only) relation edges, so there is no migration and
no stale grouping when relations are refreshed or media is deleted.

Parts of a franchise are put in a deterministic order by :func:`order_parts`.
"""

from __future__ import annotations

import heapq
from collections import defaultdict, deque
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import LibraryEntry, Media, MediaRelation, RelationType

#: Relation kinds that tie works into one franchise. ``character`` (crossover appearances) and
#: ``other`` (provider catch-all) are left out on purpose: they link otherwise unrelated works
#: and would merge distinct franchises into huge components.
FRANCHISE_RELATIONS: frozenset[RelationType] = frozenset(
    {
        RelationType.SEQUEL,
        RelationType.PREQUEL,
        RelationType.SIDE_STORY,
        RelationType.PARENT_STORY,
        RelationType.SPIN_OFF,
        RelationType.ALTERNATIVE,
        RelationType.SUMMARY,
        RelationType.ADAPTATION,
        RelationType.SOURCE,
    }
)

#: At most this many parts are returned for one franchise; the rest are dropped (nearest
#: relations first) and the result is flagged ``truncated``.
MAX_FRANCHISE_SIZE = 100

_CHUNK = 500

SortKey = tuple[date, int]
Edge = tuple[int, int, RelationType]


@dataclass(frozen=True, slots=True)
class PartInfo:
    """The few media columns needed to order and label a part."""

    id: int
    title: str
    start_date: date | None

    @property
    def sort_key(self) -> SortKey:
        return (self.start_date or date.max, self.id)


@dataclass(frozen=True, slots=True)
class Franchise:
    """One franchise: its parts in watch/read order."""

    parts: list[int]
    #: Number of works in the connected component (>= ``len(parts)`` when truncated).
    size: int
    truncated: bool


def order_parts(parts: Mapping[int, PartInfo], edges: Iterable[Edge]) -> list[int]:
    """Deterministic watch/read order of ``parts``.

    ``sequel`` / ``prequel`` edges are "comes before" constraints, applied as a topological
    sort. Whenever several parts are available the earliest start date wins (unknown dates
    last), then the lowest id. Other relations do not constrain order. A cycle (inconsistent
    provider data) is broken by emitting the best remaining part, so every part appears once.
    """
    successors: dict[int, set[int]] = defaultdict(set)
    indegree = dict.fromkeys(parts, 0)
    for source, target, kind in edges:
        if kind == RelationType.SEQUEL:
            before, after = source, target
        elif kind == RelationType.PREQUEL:
            before, after = target, source
        else:
            continue
        if before == after or before not in parts or after not in parts:
            continue
        if after not in successors[before]:
            successors[before].add(after)
            indegree[after] += 1

    heap = [(parts[n].sort_key, n) for n, d in indegree.items() if d == 0]
    heapq.heapify(heap)
    # Cycle fallback order: every part, best first.
    fallback = deque(sorted(parts, key=lambda n: parts[n].sort_key))
    emitted: set[int] = set()
    order: list[int] = []
    while len(order) < len(parts):
        node: int | None = None
        while heap:
            _, candidate = heapq.heappop(heap)
            if candidate not in emitted:
                node = candidate
                break
        if node is None:  # only cycles remain
            while fallback[0] in emitted:
                fallback.popleft()
            node = fallback[0]
        emitted.add(node)
        order.append(node)
        for nxt in successors.get(node, ()):
            indegree[nxt] -= 1
            if indegree[nxt] == 0 and nxt not in emitted:
                heapq.heappush(heap, (parts[nxt].sort_key, nxt))
    return order


class Graph:
    """The franchise relation edges, loaded once and queried in memory."""

    def __init__(self, edges: Sequence[Edge]) -> None:
        self.edges = edges
        self._adjacent: dict[int, set[int]] = defaultdict(set)
        for source, target, _ in edges:
            self._adjacent[source].add(target)
            self._adjacent[target].add(source)

    @classmethod
    async def load(cls, session: AsyncSession) -> Graph:
        rows = await session.execute(
            select(
                MediaRelation.source_id, MediaRelation.target_id, MediaRelation.relation_type
            ).where(MediaRelation.relation_type.in_(FRANCHISE_RELATIONS))
        )
        return cls([(s, t, k) for s, t, k in rows.all()])

    def component(self, start: int, limit: int | None = None) -> tuple[list[int], bool]:
        """Works connected to ``start`` (breadth first, nearest first, ids ascending).

        With ``limit`` the walk stops at that many works; the flag says it was cut short.
        """
        seen = {start}
        queue = deque([start])
        found = [start]
        while queue:
            for nxt in sorted(self._adjacent.get(queue.popleft(), ())):
                if nxt in seen:
                    continue
                if limit is not None and len(found) >= limit:
                    return found, True
                seen.add(nxt)
                found.append(nxt)
                queue.append(nxt)
        return found, False

    def edges_within(self, members: Iterable[int]) -> list[Edge]:
        keep = set(members)
        return [e for e in self.edges if e[0] in keep and e[1] in keep]


async def _part_info(session: AsyncSession, ids: Sequence[int]) -> dict[int, PartInfo]:
    out: dict[int, PartInfo] = {}
    for i in range(0, len(ids), _CHUNK):
        rows = await session.execute(
            select(Media.id, Media.title, Media.start_date).where(Media.id.in_(ids[i : i + _CHUNK]))
        )
        out.update({r[0]: PartInfo(r[0], r[1], r[2]) for r in rows.all()})
    return out


async def franchise_of(session: AsyncSession, media_id: int) -> Franchise:
    """The franchise ``media_id`` belongs to (a single part when it has no related works).

    Components over :data:`MAX_FRANCHISE_SIZE` are cut to the works nearest to ``media_id``.
    """
    graph = await Graph.load(session)
    full, _ = graph.component(media_id)
    members, truncated = graph.component(media_id, MAX_FRANCHISE_SIZE)
    info = await _part_info(session, members)
    members = [m for m in members if m in info]
    parts = order_parts(info, graph.edges_within(members))
    return Franchise(parts=parts, size=len(full), truncated=truncated)


@dataclass(frozen=True, slots=True)
class FranchiseGroup:
    """A user's library entries belonging to one franchise, in franchise order."""

    #: Smallest media id of the whole franchise: stable as long as the franchise is.
    key: int
    #: Title of the first part of the franchise (whether or not the user tracks it), as stored.
    title: str
    #: The media item ``title`` belongs to, so callers can localise it.
    title_media_id: int
    #: Number of works in the franchise (tracked or not).
    size: int
    entries: list[LibraryEntry]


async def group_entries(
    session: AsyncSession, entries: Sequence[LibraryEntry]
) -> list[FranchiseGroup]:
    """Group ``entries`` by franchise.

    Groups appear in the order their first entry appears in ``entries`` (so the caller's
    sort decides group order); entries inside a group follow franchise order. The whole
    connected component is used for ordering, so an untracked middle part still links its
    neighbours. Components are not capped here: a group never holds more entries than the
    user has in their library.
    """
    graph = await Graph.load(session)
    component_of: dict[int, int] = {}  # media id -> index into components
    components: list[list[int]] = []
    for entry in entries:
        if entry.media_id in component_of:
            continue
        members, _ = graph.component(entry.media_id)
        for m in members:
            component_of[m] = len(components)
        components.append(members)

    by_component: dict[int, list[LibraryEntry]] = defaultdict(list)
    for entry in entries:
        by_component[component_of[entry.media_id]].append(entry)

    component_edges: dict[int, list[Edge]] = defaultdict(list)
    for edge in graph.edges:  # one pass, not one scan per component
        if edge[0] in component_of:
            component_edges[component_of[edge[0]]].append(edge)

    all_info = await _part_info(session, list(component_of))  # one batched lookup, not per group
    groups: list[FranchiseGroup] = []
    for index, members_entries in by_component.items():  # insertion order = first appearance
        members = components[index]
        info = {m: all_info[m] for m in members if m in all_info}
        order = order_parts(info, component_edges[index])
        position = {m: i for i, m in enumerate(order)}
        members_entries.sort(key=lambda e: position.get(e.media_id, len(position)))
        groups.append(
            FranchiseGroup(
                key=min(members),
                title=info[order[0]].title if order else members_entries[0].media.title,
                title_media_id=order[0] if order else members_entries[0].media_id,
                size=len(members),
                entries=members_entries,
            )
        )
    return groups


async def user_entries_by_media(
    session: AsyncSession, user_id: int, media_ids: Sequence[int]
) -> dict[int, LibraryEntry]:
    """The user's library entries for ``media_ids``, keyed by media id."""
    out: dict[int, LibraryEntry] = {}
    for i in range(0, len(media_ids), _CHUNK):
        rows = await session.scalars(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user_id,
                LibraryEntry.media_id.in_(media_ids[i : i + _CHUNK]),
            )
        )
        out.update({e.media_id: e for e in rows.unique().all()})
    return out


async def franchise_members(session: AsyncSession, media_ids: Iterable[int]) -> set[int]:
    """Every work in the same franchise as any of ``media_ids`` (the ids themselves included).

    Uncapped, unlike :func:`franchise_of`: used to *exclude* related works (for example from
    discovery lists), where a missing member would let a sequel of a tracked work through.
    """
    graph = await Graph.load(session)
    covered: set[int] = set()
    for media_id in media_ids:
        if media_id not in covered:
            covered.update(graph.component(media_id)[0])
    return covered
