"""HTTP API for the signed-in user's library groups."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.groups import service
from lumtracker.groups.service import GroupError
from lumtracker.library import service as library_service
from lumtracker.library.released import units_out_for
from lumtracker.library.router import EntryOut, attach_derived
from lumtracker.library.service import LibraryFilter, SortKey
from lumtracker.models import LibraryEntry, LibraryGroup, LibraryStatus, Media, MediaType, User
from lumtracker.modules import ModuleScope, narrow
from lumtracker.preferences.deps import TitlePreference
from lumtracker.titles import TitleLanguage

router = APIRouter(prefix="/api/groups", tags=["groups"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]

_ERROR_STATUS = {
    "entry_not_found": 404,
    "member_not_found": 404,
    "already_in_group": 409,
}


def _http(exc: GroupError) -> HTTPException:
    return HTTPException(status_code=_ERROR_STATUS.get(exc.code, 400), detail=exc.message)


# --- schemas -----------------------------------------------------------------------------


class GroupMemberOut(BaseModel):
    """One member of a group: the user's library entry plus its place and label."""

    #: 0-based place in the group.
    position: int
    label: str | None
    entry: EntryOut


class GroupOut(BaseModel):
    """A group with its aggregate progress."""

    id: int
    name: str
    #: Media whose cover represents the group (explicit choice, else the first member).
    cover_media_id: int | None
    cover_url: str | None
    #: Members of the group (not only the ones in ``members`` of a filtered listing).
    member_count: int
    #: Members whose status is ``completed``.
    completed_members: int
    #: Units consumed, over members whose unit count is known.
    completed_units: int
    #: Sum of the known unit counts.
    total_units: int
    #: Members with an unknown unit count (not part of the two numbers above).
    unknown_total_members: int
    members: list[GroupMemberOut]
    created_at: datetime
    updated_at: datetime


class GroupList(BaseModel):
    """All of the user's groups."""

    items: list[GroupOut]


class NewMember(BaseModel):
    entry_id: int
    label: str | None = Field(default=None, max_length=service.LABEL_MAX * 2)


class GroupCreate(BaseModel):
    """A new group, optionally with its first members in order."""

    name: str = Field(max_length=service.NAME_MAX * 2)
    members: list[NewMember] = Field(default_factory=list, max_length=500)
    cover_media_id: int | None = None


class GroupUpdate(BaseModel):
    """Fields to change; send only what changes (``cover_media_id: null`` resets the cover)."""

    name: str | None = Field(default=None, max_length=service.NAME_MAX * 2)
    cover_media_id: int | None = None


class MemberAdd(NewMember):
    #: 0-based place to insert at; omitted means last.
    position: int | None = Field(default=None, ge=0)


class MemberUpdate(BaseModel):
    """``label: null`` (or blank) clears the label."""

    label: str | None = Field(default=None, max_length=service.LABEL_MAX * 2)


class OrderBody(BaseModel):
    """Every member's entry id exactly once, in the new order."""

    entry_ids: list[int] = Field(max_length=500)


class SuggestedMember(BaseModel):
    """A library entry of the requested work's franchise."""

    entry: EntryOut
    #: The group the entry is already in; such entries cannot be added to another group.
    group_id: int | None
    #: A label guessed from the format ("Season 2", "Movie", ...).
    suggested_label: str | None


class Suggestion(BaseModel):
    """Candidate members for a group, from the computed franchise (``docs/franchise.md``)."""

    media_id: int
    candidates: list[SuggestedMember]


class GroupedGroupItem(BaseModel):
    kind: Literal["group"] = "group"
    #: ``members`` lists only the members matching the filters; the totals cover all of them.
    group: GroupOut


class GroupedEntryItem(BaseModel):
    kind: Literal["entry"] = "entry"
    entry: EntryOut


class GroupedPage(BaseModel):
    """A page of the library with grouped entries collapsed into their group."""

    items: list[Annotated[GroupedGroupItem | GroupedEntryItem, Field(discriminator="kind")]]
    #: Number of items (groups and loose entries) matching the filters.
    total: int
    limit: int
    offset: int


async def _groups_out(
    session: AsyncSession,
    groups: Sequence[LibraryGroup],
    language: TitleLanguage,
    *,
    only: Mapping[int, set[int]] | None = None,
) -> list[GroupOut]:
    """Build the output of many groups with a constant number of queries.

    Entries, released-unit counts and season rows are loaded once for all groups together.
    ``only`` maps a group id to the entry ids to list (default: every member).
    """
    entries = await service.entries_by_id(session, [m.entry_id for g in groups for m in g.members])
    per_group = [
        (g, [(m, entries[m.entry_id]) for m in g.members if m.entry_id in entries]) for g in groups
    ]
    outs = await units_out_for(
        session, {e.media_id: e.media for _, members in per_group for _, e in members}.values()
    )
    result: list[GroupOut] = []
    for group, members in per_group:
        progress = service.aggregate_progress((e for _, e in members), outs)
        cover = group.cover_media_id
        cover_entry = next((e for _, e in members if e.media_id == cover), None) if cover else None
        if cover_entry is None and members:
            cover_entry = members[0][1]
        keep = only.get(group.id) if only is not None else None
        shown = [(m, e) for m, e in members if keep is None or e.id in keep]
        result.append(
            GroupOut(
                id=group.id,
                name=group.name,
                cover_media_id=group.cover_media_id,
                cover_url=EntryOut.of(cover_entry, language).media.cover_url
                if cover_entry
                else None,
                member_count=len(members),
                completed_members=sum(1 for _, e in members if e.status == LibraryStatus.COMPLETED),
                completed_units=progress.completed_units,
                total_units=progress.total_units,
                unknown_total_members=progress.unknown_total_members,
                members=[
                    GroupMemberOut(
                        position=m.position, label=m.label, entry=EntryOut.of(e, language)
                    )
                    for m, e in shown
                ],
                created_at=group.created_at,
                updated_at=group.updated_at,
            )
        )
    # Season rows for series members (one batched lookup for all groups).
    await attach_derived(session, [m.entry for out in result for m in out.members])
    return result


async def _group_out(
    session: AsyncSession, group: LibraryGroup, language: TitleLanguage
) -> GroupOut:
    return (await _groups_out(session, [group], language))[0]


async def _owned(session: AsyncSession, user: User, group_id: int) -> LibraryGroup:
    group = await service.get_group(session, user.id, group_id)
    if group is None:
        raise HTTPException(status_code=404, detail="Group not found")
    return group


# --- endpoints ---------------------------------------------------------------------------
# Static paths (``/library``, ``/suggest``) are declared before ``/{group_id}``.


@router.get("", response_model=GroupList)
async def list_groups(
    session: DbSession, user: CurrentUser, language: TitlePreference
) -> GroupList:
    """All of the user's groups (by name) with members and aggregate progress."""
    groups = await service.list_groups(session, user.id)
    return GroupList(items=await _groups_out(session, groups, language))


@router.get("/library", response_model=GroupedPage)
async def grouped_library(
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
    scope: ModuleScope,
    media_type: MediaType | None = None,
    status: LibraryStatus | None = None,
    hide_completed: Annotated[
        bool, Query(description="Leave out completed entries (ignored when status is set)")
    ] = False,
    genre: Annotated[str | None, Query(max_length=64)] = None,
    q: Annotated[str | None, Query(max_length=200, description="Title search")] = None,
    sort: SortKey = SortKey.UPDATED,
    descending: bool | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> GroupedPage:
    """The library with each group collapsed into one item; ``limit``/``offset`` count items.

    Same filters and sort keys as ``GET /api/library``. A group appears where its first
    matching member would in the plain listing and lists the matching members in group order;
    its totals always cover every member. Entries in no group appear as usual.
    """
    desc = descending if descending is not None else sort != SortKey.TITLE
    entries, _ = await library_service.list_entries(
        session,
        user.id,
        LibraryFilter(
            narrow(scope, media_type),
            status,
            genre,
            q,
            sort,
            desc,
            None,
            0,
            language,
            hide_completed,
        ),
    )
    member_of = await service.membership(session, user.id)
    groups = {g.id: g for g in await service.list_groups(session, user.id)}
    matching: dict[int, set[int]] = {}
    for entry in entries:
        link = member_of.get(entry.id)
        if link is not None:
            matching.setdefault(link.group_id, set()).add(entry.id)
    slots: list[LibraryEntry | int] = []  # a loose entry, or the id of a group
    placed: set[int] = set()
    for entry in entries:
        link = member_of.get(entry.id)
        if link is None:
            slots.append(entry)
        elif link.group_id not in placed:
            placed.add(link.group_id)
            slots.append(link.group_id)
    page = slots[offset : offset + limit]
    page_groups = [groups[s] for s in page if isinstance(s, int)]
    outs = {out.id: out for out in await _groups_out(session, page_groups, language, only=matching)}
    items: list[GroupedGroupItem | GroupedEntryItem] = [
        GroupedGroupItem(group=outs[slot])
        if isinstance(slot, int)
        else GroupedEntryItem(entry=EntryOut.of(slot, language))
        for slot in page
    ]
    await attach_derived(session, [i.entry for i in items if isinstance(i, GroupedEntryItem)])
    return GroupedPage(items=items, total=len(slots), limit=limit, offset=offset)


@router.post("/suggest", response_model=Suggestion)
async def suggest_members(
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
    media_id: Annotated[int, Query(description="A media item whose franchise to look at")],
) -> Suggestion:
    """The user's library entries in the franchise of ``media_id``, in watch/read order.

    Nothing is created; the caller picks from the candidates and creates a group or adds
    members. Entries already in a group are flagged with ``group_id``.
    """
    if await session.get(Media, media_id) is None:
        raise HTTPException(status_code=404, detail="Media not found")
    found = await service.suggest(session, user.id, media_id)
    return Suggestion(
        media_id=media_id,
        candidates=[
            SuggestedMember(
                entry=EntryOut.of(c.entry, language), group_id=c.group_id, suggested_label=c.label
            )
            for c in found
        ],
    )


@router.post("", response_model=GroupOut, status_code=201)
async def create_group(
    body: GroupCreate, session: DbSession, user: CurrentUser, language: TitlePreference
) -> GroupOut:
    """Create a group, optionally with members (in the given order)."""
    try:
        group = await service.create_group(
            session,
            user.id,
            body.name,
            [(m.entry_id, m.label) for m in body.members],
            body.cover_media_id,
        )
        out = await _group_out(session, group, language)
    except GroupError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return out


@router.get("/{group_id}", response_model=GroupOut)
async def get_group(
    group_id: int, session: DbSession, user: CurrentUser, language: TitlePreference
) -> GroupOut:
    """One group with all its members."""
    return await _group_out(session, await _owned(session, user, group_id), language)


@router.patch("/{group_id}", response_model=GroupOut)
async def update_group(
    group_id: int,
    body: GroupUpdate,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> GroupOut:
    """Rename a group and/or choose its cover."""
    group = await _owned(session, user, group_id)
    sent = body.model_dump(exclude_unset=True)
    try:
        if sent.get("name") is not None:
            await service.rename_group(session, group, sent["name"])
        if "cover_media_id" in sent:
            await service.set_cover(session, group, sent["cover_media_id"])
        out = await _group_out(session, group, language)
    except GroupError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return out


@router.delete("/{group_id}", status_code=204)
async def delete_group(group_id: int, session: DbSession, user: CurrentUser) -> Response:
    """Delete a group. Its entries stay in the library."""
    await service.delete_group(session, await _owned(session, user, group_id))
    await session.commit()
    return Response(status_code=204)


@router.post("/{group_id}/members", response_model=GroupOut, status_code=201)
async def add_member(
    group_id: int,
    body: MemberAdd,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> GroupOut:
    """Add a library entry to the group. An entry can be in one group at a time (409)."""
    group = await _owned(session, user, group_id)
    try:
        await service.add_member(session, user.id, group, body.entry_id, body.label, body.position)
        out = await _group_out(session, group, language)
    except GroupError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return out


@router.patch("/{group_id}/members/{entry_id}", response_model=GroupOut)
async def update_member(
    group_id: int,
    entry_id: int,
    body: MemberUpdate,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> GroupOut:
    """Set or clear a member's label."""
    group = await _owned(session, user, group_id)
    try:
        await service.set_label(session, group, entry_id, body.label)
        out = await _group_out(session, group, language)
    except GroupError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return out


@router.delete("/{group_id}/members/{entry_id}", response_model=GroupOut)
async def remove_member(
    group_id: int,
    entry_id: int,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> GroupOut:
    """Take an entry out of the group (it stays in the library)."""
    group = await _owned(session, user, group_id)
    try:
        await service.remove_member(session, group, entry_id)
        out = await _group_out(session, group, language)
    except GroupError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return out


@router.put("/{group_id}/order", response_model=GroupOut)
async def reorder_members(
    group_id: int,
    body: OrderBody,
    session: DbSession,
    user: CurrentUser,
    language: TitlePreference,
) -> GroupOut:
    """Set the member order: every member's entry id exactly once."""
    group = await _owned(session, user, group_id)
    try:
        await service.reorder(session, group, body.entry_ids)
        out = await _group_out(session, group, language)
    except GroupError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return out
