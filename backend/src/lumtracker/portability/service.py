"""Export, dry-run preview and commit of imports.

The commit never aborts on a bad item: every entry is processed in its own transaction and
ends as ``created``/``updated``/``skipped``/``unmatched``/``failed``. Entries missing locally
are materialised through :class:`AggregationService` with bounded concurrency.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections import defaultdict
from collections.abc import Coroutine, Iterable, Iterator, Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

from sqlalchemy import delete, select
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lumtracker.aggregation.service import AggregationService
from lumtracker.groups import service as groups_service
from lumtracker.library.service import PROGRESS_KINDS
from lumtracker.media_api.manual import ManualBookIn, add_manual_media, find_manual_book
from lumtracker.models import (
    CreditRole,
    LibraryEntry,
    LibraryGroup,
    LibrarySeasonScore,
    Media,
    MediaSource,
    MediaType,
    MediaUnit,
    ProgressSource,
    UnitKind,
    UnitProgress,
    User,
)
from lumtracker.models.types import utcnow
from lumtracker.portability import limits
from lumtracker.portability.book_lookup import lookup_book
from lumtracker.portability.games_backup import export_games, restore_games, to_preview
from lumtracker.portability.matching import (
    MediaFacts,
    Resolution,
    entry_changes,
    entry_values,
    load_entries,
    load_media_facts,
    merge_values,
    plan_fetch,
    resolve_items,
)
from lumtracker.portability.parsers import parse_anilist
from lumtracker.portability.schemas import (
    BACKUP_VERSION,
    BackupBook,
    BackupDocument,
    BackupEntry,
    BackupExternalId,
    BackupGames,
    BackupGroup,
    BackupGroupMember,
    BackupMedia,
    BackupSeasonScore,
    BackupUnit,
    CommitReport,
    ConflictOut,
    ConflictPolicy,
    Counters,
    ExternalRef,
    GamesPreview,
    GamesRestored,
    ImportItem,
    ImportOptions,
    ImportReport,
    ImportSource,
    MatchedOut,
    Outcome,
    ParsedGroup,
    ParsedImport,
    ProblemOut,
    RefOut,
    ToCreateOut,
    ToFetchOut,
    UnitMark,
    UnmatchedOut,
)
from lumtracker.preferences.service import get_title_language, localized_titles
from lumtracker.providers import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderRegistry,
    UnsupportedMediaType,
)

logger = logging.getLogger(__name__)

#: How many entries are imported at the same time.
DEFAULT_CONCURRENCY = 4
#: Transient failures (a concurrent writer, a duplicate created meanwhile) are retried.
_ATTEMPTS = 3
_MAX_WARNINGS = 500


class UnmatchedItemsError(Exception):
    """``skip_unmatched`` is off and the import contains entries that cannot be matched."""

    def __init__(self, count: int) -> None:
        super().__init__(f"{count} entries cannot be matched")
        self.count = count


class AniListListSource(Protocol):
    """What the importer needs from the AniList provider."""

    async def fetch_media_list(
        self, username: str, media_type: MediaType
    ) -> list[dict[str, Any]]: ...


# --- export ----------------------------------------------------------------------------------


def _backup_book(media: Media) -> BackupBook:
    """The book facts of a manual book, enough to create it again on a restore."""
    return BackupBook(
        subtitle=media.subtitle,
        authors=[c.creator.name for c in media.credits if c.role is CreditRole.AUTHOR],
        publisher=media.publisher,
        year=media.start_date.year if media.start_date else None,
        language=media.language,
        edition=media.edition,
        page_count=media.unit_count,
        description=media.description,
    )


async def export_backup(session: AsyncSession, user_id: int) -> BackupDocument:
    """The user's whole library as a native backup document."""
    entries = list(
        (
            await session.scalars(
                select(LibraryEntry)
                .where(LibraryEntry.user_id == user_id)
                .order_by(LibraryEntry.media_id)
            )
        ).unique()
    )
    units: dict[int, list[BackupUnit]] = {}
    rows = await session.execute(
        select(UnitProgress, MediaUnit)
        .join(MediaUnit, MediaUnit.id == UnitProgress.unit_id)
        .join(LibraryEntry, LibraryEntry.id == UnitProgress.entry_id)
        .where(LibraryEntry.user_id == user_id)
        .order_by(MediaUnit.kind, MediaUnit.season_number, MediaUnit.number)
    )
    for progress, unit in rows:
        units.setdefault(progress.entry_id, []).append(
            BackupUnit(
                kind=unit.kind,
                season_number=unit.season_number,
                number=unit.number,
                source=progress.source,
                completed_at=progress.completed_at,
            )
        )
    index_of = {e.id: i for i, e in enumerate(entries)}
    media_of = {e.id: e.media_id for e in entries}
    groups = (
        await session.scalars(
            select(LibraryGroup).where(LibraryGroup.user_id == user_id).order_by(LibraryGroup.id)
        )
    ).unique()
    backup_groups: list[BackupGroup] = []
    for group in groups:
        members = [m for m in group.members if m.entry_id in index_of]
        cover = next((m for m in members if media_of[m.entry_id] == group.cover_media_id), None)
        backup_groups.append(
            BackupGroup(
                name=group.name,
                cover_entry_index=index_of[cover.entry_id] if cover else None,
                members=[
                    BackupGroupMember(entry_index=index_of[m.entry_id], label=m.label)
                    for m in members
                ],
            )
        )
    season_scores: dict[int, list[BackupSeasonScore]] = {}
    score_rows = await session.scalars(
        select(LibrarySeasonScore)
        .join(LibraryEntry, LibraryEntry.id == LibrarySeasonScore.entry_id)
        .where(LibraryEntry.user_id == user_id)
        .order_by(LibrarySeasonScore.season_number)
    )
    for row in score_rows:
        season_scores.setdefault(row.entry_id, []).append(
            BackupSeasonScore(season_number=row.season_number, score=row.score)
        )
    return BackupDocument(
        version=BACKUP_VERSION,
        exported_at=utcnow(),
        groups=backup_groups,
        games=await export_games(session, user_id),
        entries=[
            BackupEntry(
                media=BackupMedia(
                    media_type=e.media.media_type,
                    title=e.media.title,
                    format=e.media.format.value if e.media.format else None,
                    source=e.media.source.value if e.media.source else None,
                    book=_backup_book(e.media) if e.media.source == MediaSource.MANUAL else None,
                    external_ids=[
                        BackupExternalId(
                            provider=x.provider, media_type=x.media_type, external_id=x.external_id
                        )
                        for x in sorted(e.media.external_ids, key=lambda x: x.provider)
                    ],
                ),
                status=e.status,
                score=e.score,
                progress=e.progress,
                progress_volumes=e.progress_volumes,
                repeat_count=e.repeat_count,
                started_on=e.started_on,
                completed_on=e.completed_on,
                notes=e.notes,
                completed_units=units.get(e.id, []),
                season_scores=season_scores.get(e.id, []),
            )
            for e in entries
        ],
    )


async def restore_groups(
    session: AsyncSession,
    user_id: int,
    groups: Sequence[ParsedGroup],
    media_by_index: dict[int, int],
    warnings: list[str],
) -> int:
    """Recreate the groups of a backup; returns how many were created or extended.

    A group is matched to an existing one of the same name, so restoring twice changes nothing.
    Members whose entry could not be restored, or that already sit in a group, are skipped
    with a warning.
    """
    entries = await load_entries(session, user_id, set(media_by_index.values()))
    existing = {g.name: g for g in await groups_service.list_groups(session, user_id)}
    taken = await groups_service.membership(session, user_id)
    restored = 0
    for parsed in groups:
        group = existing.get(parsed.name)
        changed = group is None
        if group is None:
            group = await groups_service.create_group(session, user_id, parsed.name)
            existing[parsed.name] = group
        for index, label in parsed.members:
            entry = entries.get(media_by_index.get(index, -1))
            if entry is None:
                warnings.append(f"group {parsed.name!r}: a member was not restored and is skipped")
            elif entry.id in taken:
                if taken[entry.id].group_id != group.id:
                    warnings.append(
                        f"group {parsed.name!r}: {entry.media.title!r} is already in another group"
                    )
            else:
                await groups_service.add_member(session, user_id, group, entry.id, label)
                taken[entry.id] = group.members[-1]
                changed = True
        cover = media_by_index.get(parsed.cover_index) if parsed.cover_index is not None else None
        if cover is not None and group.cover_media_id is None:
            with contextlib.suppress(groups_service.GroupError):
                await groups_service.set_cover(session, group, cover)
        restored += changed
    return restored


# --- helpers ---------------------------------------------------------------------------------


def _item_out(item: ImportItem) -> dict[str, Any]:
    return {
        "index": item.index,
        "title": item.title,
        "media_type": item.media_type,
        "refs": [RefOut(provider=r.provider, external_id=r.external_id) for r in item.refs],
    }


def _cap(warnings: list[str]) -> list[str]:
    if len(warnings) <= _MAX_WARNINGS:
        return warnings
    extra = len(warnings) - _MAX_WARNINGS
    return [*warnings[:_MAX_WARNINGS], f"... and {extra} more warnings"]


@dataclass(slots=True)
class _Outcome:
    kind: Outcome
    reason: str = ""
    warnings: list[str] = field(default_factory=list)
    #: The local media the entry resolved to (when it did).
    media_id: int | None = None


def merge_parsed(source: ImportSource, parts: Sequence[ParsedImport]) -> ParsedImport:
    """Concatenate parsed lists, renumbering entries so indexes stay unique."""
    merged = ParsedImport(source)
    offset = 0
    for part in parts:
        for item in part.items:
            item.index += offset
            merged.items.append(item)
        for rejected in part.rejected:
            merged.rejected.append(
                type(rejected)(
                    rejected.index + offset, rejected.title, rejected.media_type, rejected.reason
                )
            )
        merged.warnings.extend(w for w in part.warnings if w not in merged.warnings)
        offset += part.total
    return merged


async def _run_all(coros: Iterable[Coroutine[Any, Any, None]]) -> None:
    """Run ``coros`` concurrently and return only once every one of them has finished.

    ``asyncio.gather`` completes as soon as the *first* child fails or is cancelled and leaves
    its siblings running. For an import job that means the job could be reported as stopped
    while workers were still unwinding (closing their database sessions), which then raced
    the engine being disposed at shutdown. Here a failure or a cancellation cancels the
    siblings and waits for all of them before it is re-raised.
    """
    tasks = [asyncio.ensure_future(c) for c in coros]
    try:
        await asyncio.gather(*tasks)
    except BaseException:
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        raise


class PortabilityService:
    """Preview and commit imports for a user."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        aggregation: AggregationService,
        registry: ProviderRegistry,
        *,
        concurrency: int = DEFAULT_CONCURRENCY,
    ) -> None:
        self._factory = session_factory
        self._aggregation = aggregation
        self._registry = registry
        self._concurrency = max(concurrency, 1)

    # -- AniList by username -----------------------------------------------------------------

    async def fetch_anilist(self, username: str) -> ParsedImport:
        """Download a user's public AniList anime and manga lists through the provider."""
        provider: Any = self._registry.get("anilist")
        if not hasattr(provider, "fetch_media_list"):
            raise ProviderConfigError("the AniList provider cannot read user lists")
        source: AniListListSource = provider
        parts = []
        for media_type in (MediaType.ANIME, MediaType.MANGA):
            entries = await source.fetch_media_list(username, media_type)
            parts.append(
                parse_anilist(
                    {"entries": entries}, score_format="POINT_100", default_type=media_type
                )
            )
        return merge_parsed(ImportSource.ANILIST, parts)

    # -- preview ---------------------------------------------------------------------------

    async def preview(
        self, session: AsyncSession, user_id: int, parsed: ParsedImport
    ) -> ImportReport:
        """Match and diff without writing anything (book CSVs search the book providers)."""
        resolutions = await self._resolve(session, parsed)
        media_ids = {r.media_id for r in resolutions if r.media_id is not None}
        facts = await load_media_facts(session, media_ids)
        entries = await load_entries(session, user_id, media_ids)
        shown = await localized_titles(
            session, media_ids, await get_title_language(session, user_id)
        )

        matched: list[MatchedOut] = []
        to_fetch: list[ToFetchOut] = []
        to_create: list[ToCreateOut] = []
        unmatched: list[UnmatchedOut] = []
        conflicts: list[ConflictOut] = []
        unchanged = 0
        warnings = list(parsed.warnings)
        for item, res in zip(parsed.items, resolutions, strict=True):
            warnings.extend(f"{item.title}: {w}" for w in item.warnings)
            warnings.extend(res.warnings)
            if res.media_id is None:
                if item.manual_book is not None:
                    to_create.append(ToCreateOut(**_item_out(item)))
                    continue
                plan, reason = plan_fetch(self._registry, item)
                if plan is None:
                    unmatched.append(UnmatchedOut(**_item_out(item), reason=reason))
                else:
                    to_fetch.append(
                        ToFetchOut(
                            **_item_out(item), provider=plan.provider, external_id=plan.external_id
                        )
                    )
                continue
            fact = facts[res.media_id]
            entry = entries.get(res.media_id)
            matched.append(
                MatchedOut(
                    **_item_out(item),
                    media_id=fact.id,
                    media_title=shown.get(fact.id, fact.title),
                    library_entry_id=entry.id if entry else None,
                )
            )
            if entry is None:
                continue
            values, notes = entry_values(item, fact)
            warnings.extend(f"{item.title}: {w}" for w in notes)
            changes = entry_changes(entry, values)
            if changes:
                conflicts.append(
                    ConflictOut(
                        **_item_out(item),
                        media_id=fact.id,
                        media_title=shown.get(fact.id, fact.title),
                        library_entry_id=entry.id,
                        changes=changes,
                    )
                )
            else:
                unchanged += 1
        unmatched.extend(
            UnmatchedOut(
                index=r.index, title=r.title, media_type=r.media_type, refs=[], reason=r.reason
            )
            for r in parsed.rejected
        )
        unmatched.sort(key=lambda u: u.index)
        games_preview: GamesPreview | None = None
        if parsed.games is not None:
            user = await session.get(User, user_id)
            if user is not None:
                games_preview = to_preview(
                    await restore_games(
                        session,
                        user,
                        parsed.games,
                        ConflictPolicy.SKIP,
                        warnings,
                        apply=False,
                    )
                )
        return ImportReport(
            source=parsed.source,
            total=parsed.total,
            matched=matched,
            to_fetch=to_fetch,
            to_create=to_create,
            unmatched=unmatched,
            conflicts=conflicts,
            unchanged=unchanged,
            warnings=_cap(warnings),
            games=games_preview,
        )

    async def _resolve(self, session: AsyncSession, parsed: ParsedImport) -> list[Resolution]:
        """Match items locally; books without a local match get their provider lookup first.

        A lookup mutates the parsed item (it gains a provider reference), so a later call on the
        same parsed import finds it done and does not search again.
        """
        resolutions = await resolve_items(session, parsed.items)
        for item, res in zip(parsed.items, resolutions, strict=True):
            # A book added by hand that is already here (restored onto the same install).
            if res.media_id is None and item.manual_book is not None:
                twin = await find_manual_book(
                    session, ManualBookIn.model_validate(item.manual_book)
                )
                if twin is not None:
                    res.media_id = twin.id
        pending = [
            item
            for item, res in zip(parsed.items, resolutions, strict=True)
            if res.media_id is None and item.needs_lookup
        ]
        if not pending:
            return resolutions
        for number, item in enumerate(pending):
            if number < limits.BOOK_MAX_LOOKUPS:
                await lookup_book(self._registry, item)
            else:
                item.needs_lookup = False
                item.lookup_reason = (
                    f"not searched: more than {limits.BOOK_MAX_LOOKUPS} books without a local "
                    "match in one import"
                )
        if len(pending) > limits.BOOK_MAX_LOOKUPS:
            parsed.warnings.append(
                f"only the first {limits.BOOK_MAX_LOOKUPS} books without a local match were "
                "searched at the providers; import the rest in a later run"
            )
        return await resolve_items(session, parsed.items)

    async def count_unmatched(self, parsed: ParsedImport) -> int:
        """How many entries could not be imported even in principle."""
        async with self._factory() as session:
            resolutions = await self._resolve(session, parsed)
        return len(parsed.rejected) + self._unmatched_in(parsed, resolutions)

    def _unmatched_in(self, parsed: ParsedImport, resolutions: Sequence[Resolution]) -> int:
        return sum(
            1
            for item, res in zip(parsed.items, resolutions, strict=True)
            if res.media_id is None
            and item.manual_book is None
            and plan_fetch(self._registry, item)[0] is None
        )

    # -- commit ----------------------------------------------------------------------------

    async def commit(
        self,
        user_id: int,
        parsed: ParsedImport,
        options: ImportOptions,
        counters: Counters | None = None,
    ) -> CommitReport:
        """Apply the import. ``counters`` is updated live (the job reads it while we run)."""
        counters = counters if counters is not None else Counters()
        async with self._factory() as session:
            resolutions = await self._resolve(session, parsed)
        if not options.skip_unmatched:
            missing = len(parsed.rejected) + self._unmatched_in(parsed, resolutions)
            if missing:
                raise UnmatchedItemsError(missing)

        counters.total = parsed.total
        problems: list[ProblemOut] = []
        warnings = list(parsed.warnings)
        created = updated = 0
        media_by_index: dict[int, int] = {}
        for rejected in parsed.rejected:
            counters.record("unmatched")
            problems.append(
                ProblemOut(
                    index=rejected.index,
                    title=rejected.title,
                    media_type=rejected.media_type,
                    refs=[],
                    outcome="unmatched",
                    reason=rejected.reason,
                )
            )
        for res in resolutions:
            warnings.extend(res.warnings)

        pending: Iterator[tuple[ImportItem, Resolution]] = iter(
            zip(parsed.items, resolutions, strict=True)
        )
        # Entries for the same work (duplicates in a file) are imported one after the other,
        # so the media is fetched and created only once.
        locks: defaultdict[tuple[MediaType, ExternalRef | None], asyncio.Lock] = defaultdict(
            asyncio.Lock
        )

        async def worker() -> None:
            nonlocal created, updated
            for item, res in pending:
                async with locks[(item.media_type, item.refs[0] if item.refs else None)]:
                    outcome = await self._process(user_id, item, res, options.on_conflict)
                counters.record(outcome.kind)
                if outcome.media_id is not None:
                    media_by_index[item.index] = outcome.media_id
                warnings.extend(f"{item.title}: {w}" for w in [*item.warnings, *outcome.warnings])
                if outcome.kind == "created":
                    created += 1
                elif outcome.kind == "updated":
                    updated += 1
                else:
                    problems.append(
                        ProblemOut(**_item_out(item), outcome=outcome.kind, reason=outcome.reason)
                    )

        await _run_all(worker() for _ in range(self._concurrency))
        problems.sort(key=lambda p: p.index)
        restored = 0
        if parsed.groups:
            async with self._factory() as session:
                restored = await restore_groups(
                    session, user_id, parsed.groups, media_by_index, warnings
                )
                await session.commit()
        games_restored: GamesRestored | None = None
        if parsed.games is not None:
            games_restored = await self._restore_games(
                user_id, parsed.games, options.on_conflict, warnings
            )
        return CommitReport(
            source=parsed.source,
            total=parsed.total,
            created=created,
            updated=updated,
            skipped=counters.skipped,
            unmatched=counters.unmatched,
            failed=counters.failed,
            problems=problems,
            warnings=_cap(warnings),
            groups_restored=restored,
            games=games_restored,
        )

    async def _restore_games(
        self, user_id: int, games: BackupGames, policy: ConflictPolicy, warnings: list[str]
    ) -> GamesRestored | None:
        """Restore the Games section in one transaction; a failure is reported, not raised."""
        try:
            async with self._factory() as session:
                user = await session.get(User, user_id)
                if user is None:
                    return None
                restored = await restore_games(session, user, games, policy, warnings)
                await session.commit()
                return restored
        except (IntegrityError, DBAPIError) as exc:
            logger.exception("Restoring games failed")
            warnings.append(f"games were not restored: database error ({exc.__class__.__name__})")
            return None

    async def _process(
        self, user_id: int, item: ImportItem, res: Resolution, policy: ConflictPolicy
    ) -> _Outcome:
        """Import one entry in its own transaction; never raises (except on cancellation)."""
        last = "unknown error"
        for attempt in range(_ATTEMPTS):
            try:
                async with self._factory() as session:
                    outcome = await self._import_one(session, user_id, item, res, policy, attempt)
                    if outcome.kind in ("created", "updated"):
                        await session.commit()
                    return outcome
            except (IntegrityError, DBAPIError) as exc:
                # A concurrent writer got there first (same media created twice, locked
                # database): look the item up again and retry.
                last = f"database error: {exc.__class__.__name__}"
                logger.info("Retrying import of %r after %s", item.title, exc.__class__.__name__)
            except NotFound:
                return _Outcome("unmatched", "not found at the provider")
            except (ProviderConfigError, UnsupportedMediaType) as exc:
                return _Outcome("unmatched", str(exc))
            except ProviderError as exc:
                return _Outcome("failed", f"provider error: {exc}")
            except TimeoutError:
                return _Outcome("failed", "the provider timed out")
            except Exception as exc:
                logger.exception("Importing %r failed", item.title)
                return _Outcome("failed", f"unexpected error: {exc.__class__.__name__}")
        return _Outcome("failed", last)

    async def _import_one(
        self,
        session: AsyncSession,
        user_id: int,
        item: ImportItem,
        res: Resolution,
        policy: ConflictPolicy,
        attempt: int,
    ) -> _Outcome:
        notes: list[str] = []
        media_id = res.media_id
        if media_id is None or attempt > 0:  # may have been created meanwhile
            media_id = (await resolve_items(session, [item]))[0].media_id
        if media_id is None and item.manual_book is not None:
            # A book the user added by hand and the backup carries: recreate it (no provider).
            book = await add_manual_media(
                session, ManualBookIn.model_validate(item.manual_book), None, notes
            )
            media_id = book.id
        if media_id is None:
            plan, reason = plan_fetch(self._registry, item)
            if plan is None:
                return _Outcome("unmatched", reason)
            result = await self._aggregation.materialize(
                session, plan.provider, plan.external_id, item.media_type
            )
            media_id = result.media.id
            notes.extend(result.warnings)
        facts = (await load_media_facts(session, [media_id]))[media_id]
        existing = (await load_entries(session, user_id, [media_id])).get(media_id)
        values, adjustments = entry_values(item, facts)
        notes.extend(adjustments)

        if existing is None:
            entry = LibraryEntry(user_id=user_id, media_id=media_id, **values)
            session.add(entry)
            await session.flush()
            notes.extend(await self._sync_units(session, entry, item, replace=False))
            await self._sync_season_scores(session, entry, item, replace=False)
            return _Outcome("created", warnings=notes, media_id=media_id)
        if policy is ConflictPolicy.SKIP:
            return _Outcome("skipped", "already in your library", notes, media_id)
        overwrite = policy is ConflictPolicy.OVERWRITE
        applied = values if overwrite else merge_values(existing, values)
        seasons_differ = await self._sync_season_scores(session, existing, item, replace=overwrite)
        if not entry_changes(existing, applied) and not seasons_differ:
            return _Outcome("skipped", "already up to date", notes, media_id)
        for name, value in applied.items():
            setattr(existing, name, value)
        if item.exact or "progress" in applied or "progress_volumes" in applied:
            notes.extend(await self._sync_units(session, existing, item, replace=overwrite))
        await session.flush()
        return _Outcome("updated", warnings=notes, media_id=media_id)

    async def _sync_season_scores(
        self, session: AsyncSession, entry: LibraryEntry, item: ImportItem, *, replace: bool
    ) -> bool:
        """Apply a backup's season scores; returns whether anything changed.

        ``replace`` makes the entry's scores exactly the incoming ones; otherwise incoming
        scores only fill in seasons the entry has no score for.
        """
        if item.season_scores is None:
            return False
        current = {
            r.season_number: r
            for r in await session.scalars(
                select(LibrarySeasonScore).where(LibrarySeasonScore.entry_id == entry.id)
            )
        }
        incoming = dict(item.season_scores)
        changed = False
        for number, row in current.items():
            if replace and number not in incoming:
                await session.delete(row)
                changed = True
        for number, score in incoming.items():
            known = current.get(number)
            if known is None:
                session.add(
                    LibrarySeasonScore(entry_id=entry.id, season_number=number, score=score)
                )
                changed = True
            elif replace and known.score != score:
                known.score = score
                changed = True
        await session.flush()
        return changed

    async def _sync_units(
        self, session: AsyncSession, entry: LibraryEntry, item: ImportItem, *, replace: bool
    ) -> list[str]:
        """Create per-unit consumed records for the entry; returns warnings."""
        if replace:
            await session.execute(delete(UnitProgress).where(UnitProgress.entry_id == entry.id))
        if item.completed_units is None and entry.progress <= 0 and not entry.progress_volumes:
            return []
        units = (
            await session.execute(
                select(
                    MediaUnit.id, MediaUnit.kind, MediaUnit.season_number, MediaUnit.number
                ).where(MediaUnit.media_id == entry.media_id)
            )
        ).all()
        have: set[int] = set()
        if not replace:
            have = set(
                await session.scalars(
                    select(UnitProgress.unit_id).where(UnitProgress.entry_id == entry.id)
                )
            )
        warnings: list[str] = []
        wanted: list[tuple[int, UnitMark | None]] = []
        if item.completed_units is not None:
            by_key = {(u.kind, u.season_number, float(u.number)): u.id for u in units}
            missing = 0
            for known in item.completed_units:
                unit_id = by_key.get((known.kind, known.season_number, float(known.number)))
                if unit_id is None:
                    missing += 1
                else:
                    wanted.append((unit_id, known))
            if missing:
                warnings.append(f"{missing} consumed units are not known locally and were skipped")
        else:
            volumes = entry.progress_volumes or 0
            for unit in units:
                limit = volumes if unit.kind is UnitKind.VOLUME else entry.progress
                counted = unit.kind in PROGRESS_KINDS or unit.kind is UnitKind.VOLUME
                if counted and unit.number <= limit:
                    wanted.append((unit.id, None))
        for unit_id, consumed in wanted:
            if unit_id in have:
                continue
            have.add(unit_id)
            record = UnitProgress(
                entry_id=entry.id,
                unit_id=unit_id,
                source=consumed.source if consumed else ProgressSource.IMPORT,
            )
            if consumed is not None and consumed.completed_at is not None:
                record.completed_at = consumed.completed_at
            session.add(record)
        await session.flush()
        return warnings


__all__ = [
    "ConflictPolicy",
    "MediaFacts",
    "PortabilityService",
    "UnmatchedItemsError",
    "export_backup",
    "merge_parsed",
]
