"""Database seeding and read-back helpers shared by the Jellyfin and Plex tests."""

from __future__ import annotations

from collections.abc import AsyncIterator, Iterable, Mapping
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from integration_contract import make_context, make_session_factory
from lumtracker.integrations import SyncContext
from lumtracker.models import (
    ConflictPolicy,
    ExternalId,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaTitle,
    MediaType,
    MediaUnit,
    SyncDirection,
    TitleKind,
    UnitKind,
    UnitProgress,
)

Factory = async_sessionmaker[AsyncSession]
T0 = datetime(2026, 1, 1, tzinfo=UTC)


class Env:
    """A migrated database with one user."""

    def __init__(self, factory: Factory, user_id: int) -> None:
        self.factory = factory
        self.user_id = user_id

    def ctx(
        self,
        policy: ConflictPolicy = ConflictPolicy.LUMTRACKER_WINS,
        direction: SyncDirection = SyncDirection.BOTH,
        state: dict[str, Any] | None = None,
    ) -> SyncContext:
        ctx = make_context(self.factory, self.user_id, policy=policy, direction=direction)
        if state is not None:
            ctx.state = state
        return ctx

    async def seed(
        self,
        title: str,
        *,
        kind: MediaType = MediaType.SERIES,
        year: int | None = 2020,
        ids: Mapping[str, str] | None = None,
        seasons: Mapping[int, int] | None = None,
        watched: Iterable[tuple[int, float]] = (),
        in_library: bool = True,
        aliases: Iterable[str] = (),
        when: datetime | None = None,
    ) -> tuple[int, int]:
        """Create a movie/series (and its library entry); returns ``(media_id, entry_id)``."""
        seasons = seasons if seasons is not None else {1: 3}
        async with self.factory() as s:
            media = Media(
                media_type=kind,
                title=title,
                start_date=date(year, 1, 1) if year else None,
                unit_count=1 if kind is MediaType.MOVIE else None,
            )
            media.titles = [MediaTitle(kind=TitleKind.SYNONYM, title=a) for a in aliases]
            media.external_ids = [
                ExternalId(provider=p, media_type=kind, external_id=v)
                for p, v in (ids or {}).items()
            ]
            s.add(media)
            await s.flush()
            if kind is MediaType.MOVIE:
                s.add(MediaUnit(media_id=media.id, kind=UnitKind.MOVIE, season_number=0, number=1))
            else:
                for season, count in seasons.items():
                    for n in range(1, count + 1):
                        s.add(
                            MediaUnit(
                                media_id=media.id,
                                kind=UnitKind.EPISODE,
                                season_number=season,
                                number=n,
                            )
                        )
            await s.flush()
            entry_id = 0
            if in_library:
                entry = LibraryEntry(
                    user_id=self.user_id, media_id=media.id, status=LibraryStatus.PLANNING
                )
                s.add(entry)
                await s.flush()
                entry_id = entry.id
            await s.commit()
        if watched and in_library:
            await self.mark(entry_id, watched, when=when)
        return media.id, entry_id

    async def mark(
        self, entry_id: int, keys: Iterable[tuple[int, float]], *, when: datetime | None = None
    ) -> None:
        from lumtracker.library.service import mark_units

        async with self.factory() as s:
            entry = await s.get(LibraryEntry, entry_id)
            assert entry is not None
            units = {
                (u.season_number, float(u.number)): u.id
                for u in await s.scalars(
                    select(MediaUnit).where(MediaUnit.media_id == entry.media_id)
                )
            }
            await mark_units(
                s,
                entry,
                unit_ids=[units[k] for k in keys],
                through_number=None,
                kind=None,
                completed=True,
            )
            if when is not None:
                for row in await s.scalars(
                    select(UnitProgress).where(UnitProgress.entry_id == entry_id)
                ):
                    row.completed_at = when
            await s.commit()

    async def unmark(self, entry_id: int, keys: Iterable[tuple[int, float]]) -> None:
        from lumtracker.library.service import mark_units

        async with self.factory() as s:
            entry = await s.get(LibraryEntry, entry_id)
            assert entry is not None
            units = {
                (u.season_number, float(u.number)): u.id
                for u in await s.scalars(
                    select(MediaUnit).where(MediaUnit.media_id == entry.media_id)
                )
            }
            await mark_units(
                s,
                entry,
                unit_ids=[units[k] for k in keys],
                through_number=None,
                kind=None,
                completed=False,
            )
            await s.commit()

    async def watched(self, entry_id: int) -> set[tuple[int, float]]:
        async with self.factory() as s:
            rows = await s.execute(
                select(MediaUnit.season_number, MediaUnit.number)
                .join(UnitProgress, UnitProgress.unit_id == MediaUnit.id)
                .where(UnitProgress.entry_id == entry_id)
            )
            return {(int(a), float(b)) for a, b in rows}

    async def progress_rows(self, entry_id: int) -> list[UnitProgress]:
        async with self.factory() as s:
            return list(
                await s.scalars(select(UnitProgress).where(UnitProgress.entry_id == entry_id))
            )

    async def entry(self, entry_id: int) -> LibraryEntry:
        async with self.factory() as s:
            entry = await s.get(LibraryEntry, entry_id)
            assert entry is not None
            return entry


@pytest.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    engine, factory, user_id = await make_session_factory(tmp_path / "ms.db")
    yield Env(factory, user_id)
    await engine.dispose()
