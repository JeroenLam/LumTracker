"""Group business logic (framework-free; callers commit).

A group is an ordered, labelled set of one user's library entries. Every function takes the
owner's ``user_id`` and refuses entries and groups of other users, so isolation lives here and
not in the HTTP layer. Deleting a group (or a member) never deletes library entries.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.franchise import service as franchise_service
from lumtracker.models import LibraryEntry, LibraryGroup, LibraryGroupMember
from lumtracker.models.types import utcnow

NAME_MAX = 200
LABEL_MAX = 100


class GroupError(Exception):
    """A rule violation; ``code`` lets the HTTP layer pick a status."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not cleaned:
        raise GroupError("invalid_name", "A group needs a name")
    if len(cleaned) > NAME_MAX:
        raise GroupError("invalid_name", f"A group name is at most {NAME_MAX} characters")
    return cleaned


def clean_label(label: str | None) -> str | None:
    if label is None:
        return None
    cleaned = " ".join(label.split())
    if len(cleaned) > LABEL_MAX:
        raise GroupError("invalid_label", f"A label is at most {LABEL_MAX} characters")
    return cleaned or None


# --- progress ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Progress:
    """Aggregate progress of a set of entries."""

    #: Units consumed over members whose total is known (capped at that total).
    completed_units: int
    #: Sum of the known unit counts.
    total_units: int
    #: Members whose unit count is unknown; they add to neither number above.
    unknown_total_members: int


def aggregate_progress(
    entries: Iterable[LibraryEntry], units_out: Mapping[int, int | None] | None = None
) -> Progress:
    """Sum of completed units over sum of units out now (unknown totals skipped).

    ``units_out`` maps media id to its released-unit count
    (:func:`lumtracker.library.released.units_out_for`); a media missing from it falls back
    to the announced ``unit_count``.
    """
    done = total = unknown = 0
    for entry in entries:
        count = (
            units_out[entry.media_id]
            if units_out and entry.media_id in units_out
            else entry.media.unit_count
        )
        if count is None or count <= 0:
            unknown += 1
            continue
        total += count
        done += min(entry.progress, count)
    return Progress(done, total, unknown)


# --- loading -----------------------------------------------------------------------------


async def entries_by_id(session: AsyncSession, ids: Sequence[int]) -> dict[int, LibraryEntry]:
    if not ids:
        return {}
    rows = await session.scalars(select(LibraryEntry).where(LibraryEntry.id.in_(set(ids))))
    return {e.id: e for e in rows.unique()}


async def list_groups(session: AsyncSession, user_id: int) -> list[LibraryGroup]:
    rows = await session.scalars(
        select(LibraryGroup)
        .where(LibraryGroup.user_id == user_id)
        .order_by(func.lower(LibraryGroup.name), LibraryGroup.id)
    )
    return list(rows.unique())


async def get_group(session: AsyncSession, user_id: int, group_id: int) -> LibraryGroup | None:
    """A group, only if it belongs to ``user_id``."""
    return await session.scalar(
        select(LibraryGroup).where(LibraryGroup.id == group_id, LibraryGroup.user_id == user_id)
    )


async def membership(session: AsyncSession, user_id: int) -> dict[int, LibraryGroupMember]:
    """The user's group memberships keyed by entry id."""
    rows = await session.scalars(
        select(LibraryGroupMember)
        .join(LibraryGroup, LibraryGroup.id == LibraryGroupMember.group_id)
        .where(LibraryGroup.user_id == user_id)
    )
    return {m.entry_id: m for m in rows}


async def _owned_entries(
    session: AsyncSession, user_id: int, entry_ids: Sequence[int]
) -> dict[int, LibraryEntry]:
    found = await entries_by_id(session, entry_ids)
    for entry_id in entry_ids:
        entry = found.get(entry_id)
        if entry is None or entry.user_id != user_id:
            raise GroupError("entry_not_found", f"Library entry {entry_id} not found")
    return found


async def _refresh(session: AsyncSession, group: LibraryGroup) -> None:
    group.updated_at = utcnow()
    await session.flush()
    await session.refresh(group, attribute_names=["members", "updated_at"])


# --- mutations ---------------------------------------------------------------------------


async def create_group(
    session: AsyncSession,
    user_id: int,
    name: str,
    members: Sequence[tuple[int, str | None]] = (),
    cover_media_id: int | None = None,
) -> LibraryGroup:
    """Create a group; ``members`` are ``(entry_id, label)`` pairs in display order."""
    group = LibraryGroup(user_id=user_id, name=clean_name(name))
    session.add(group)
    await session.flush()
    await session.refresh(group, attribute_names=["members"])
    for entry_id, label in members:
        await add_member(session, user_id, group, entry_id, label)
    if cover_media_id is not None:
        await set_cover(session, group, cover_media_id)
    await _refresh(session, group)
    return group


async def rename_group(session: AsyncSession, group: LibraryGroup, name: str) -> None:
    group.name = clean_name(name)
    await _refresh(session, group)


async def delete_group(session: AsyncSession, group: LibraryGroup) -> None:
    """Delete the group; its entries stay in the library."""
    await session.delete(group)
    await session.flush()


async def set_cover(session: AsyncSession, group: LibraryGroup, media_id: int | None) -> None:
    """Choose the member whose cover represents the group (``None``: the first member)."""
    if media_id is not None:
        entries = await entries_by_id(session, [m.entry_id for m in group.members])
        if all(entries[m.entry_id].media_id != media_id for m in group.members):
            raise GroupError("cover_not_member", "The cover must be the media of a group member")
    group.cover_media_id = media_id
    await _refresh(session, group)


async def add_member(
    session: AsyncSession,
    user_id: int,
    group: LibraryGroup,
    entry_id: int,
    label: str | None = None,
    position: int | None = None,
) -> None:
    """Add an entry to the group (at ``position``, default last)."""
    await _owned_entries(session, user_id, [entry_id])
    taken = await session.scalar(
        select(LibraryGroupMember.group_id).where(LibraryGroupMember.entry_id == entry_id)
    )
    if taken is not None:
        raise GroupError(
            "already_in_group",
            "This entry is already in this group"
            if taken == group.id
            else "This entry is already in another group",
        )
    ordered = list(group.members)
    member = LibraryGroupMember(
        group_id=group.id, entry_id=entry_id, position=len(ordered), label=clean_label(label)
    )
    session.add(member)
    try:
        await session.flush()
    except IntegrityError as exc:  # a concurrent request added it first
        raise GroupError("already_in_group", "This entry is already in a group") from exc
    await session.refresh(group, attribute_names=["members"])
    if position is not None and 0 <= position < len(ordered):
        order = [m.entry_id for m in ordered]
        order.insert(position, entry_id)
        await _apply_order(session, group, order)
    await _refresh(session, group)


async def _apply_order(session: AsyncSession, group: LibraryGroup, order: Sequence[int]) -> None:
    by_entry = {m.entry_id: m for m in group.members}
    for index, entry_id in enumerate(order):
        by_entry[entry_id].position = index
    await session.flush()


async def remove_member(session: AsyncSession, group: LibraryGroup, entry_id: int) -> None:
    """Take an entry out of the group (the entry itself stays in the library)."""
    member = next((m for m in group.members if m.entry_id == entry_id), None)
    if member is None:
        raise GroupError("member_not_found", "That entry is not in this group")
    await session.delete(member)
    await session.flush()
    await session.refresh(group, attribute_names=["members"])
    await _apply_order(session, group, [m.entry_id for m in group.members])
    if group.cover_media_id is not None:
        entries = await entries_by_id(session, [m.entry_id for m in group.members])
        if all(entries[m.entry_id].media_id != group.cover_media_id for m in group.members):
            group.cover_media_id = None
    await _refresh(session, group)


async def set_label(
    session: AsyncSession, group: LibraryGroup, entry_id: int, label: str | None
) -> None:
    member = next((m for m in group.members if m.entry_id == entry_id), None)
    if member is None:
        raise GroupError("member_not_found", "That entry is not in this group")
    member.label = clean_label(label)
    await _refresh(session, group)


async def reorder(session: AsyncSession, group: LibraryGroup, entry_ids: Sequence[int]) -> None:
    """Set the member order; ``entry_ids`` must list every member exactly once."""
    if sorted(entry_ids) != sorted(m.entry_id for m in group.members):
        raise GroupError("invalid_order", "The order must list every member exactly once")
    await _apply_order(session, group, entry_ids)
    await _refresh(session, group)


# --- suggestion --------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Candidate:
    """A library entry of the franchise of the requested work."""

    entry: LibraryEntry
    #: The group the entry already belongs to, if any.
    group_id: int | None
    #: A starting label guessed from the media format (``None`` when nothing fits).
    label: str | None


_FORMAT_LABELS = {"movie": "Movie", "ova": "OVA", "ona": "ONA", "special": "Special"}


def suggest_labels(entries: Sequence[LibraryEntry]) -> list[str | None]:
    """Labels for entries in franchise order: ``Season N`` for series, format names otherwise."""
    labels: list[str | None] = []
    seasons = 0
    for entry in entries:
        fmt = entry.media.format.value if entry.media.format else None
        if fmt in _FORMAT_LABELS:
            labels.append(_FORMAT_LABELS[fmt])
        elif fmt in ("tv", "tv_short"):
            seasons += 1
            labels.append(f"Season {seasons}")
        elif fmt in ("manga", "manhwa", "manhua", "webtoon", "novel", "one_shot"):
            labels.append(fmt.replace("_", " ").title())
        else:
            labels.append(None)
    return labels


async def suggest(session: AsyncSession, user_id: int, media_id: int) -> list[Candidate]:
    """The user's library entries in the franchise of ``media_id``, in franchise order."""
    franchise = await franchise_service.franchise_of(session, media_id)
    by_media = await franchise_service.user_entries_by_media(session, user_id, franchise.parts)
    ordered = [by_media[m] for m in franchise.parts if m in by_media]
    taken = await membership(session, user_id)
    labels = suggest_labels(ordered)
    return [
        Candidate(e, taken[e.id].group_id if e.id in taken else None, label)
        for e, label in zip(ordered, labels, strict=True)
    ]
