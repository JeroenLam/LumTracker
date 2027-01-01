"""Migration 0025 adds ``activity_month`` and backfills it from a populated database (issue #119).

Sample data only. Counter-only progress (the book) has no dates and must not be backfilled.
"""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations
from test_migration_0020 import tables


def seed(db: Path) -> None:
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into user (username, is_admin, is_active, created_at) "
            "values ('a',1,1,'2026-01-01')"
        )
        for media_id, media_type, title in [
            (1, "anime", "Sample Show"),
            (2, "manga", "Sample Comic"),
            (3, "movie", "Sample Film"),
            (4, "book", "Sample Book"),
        ]:
            con.execute(
                "insert into media (id, media_type, release_status, title, is_adult, created_at, "
                "updated_at) values (?,?,'finished',?,0,'2026-01-01','2026-01-01')",
                (media_id, media_type, title),
            )
        # (id, media, kind, season, number)
        units = [
            (1, 1, "episode", 1, 1),
            (2, 1, "episode", 1, 2),
            (3, 1, "episode", 1, 3),
            (4, 2, "chapter", 0, 1),
            (5, 2, "volume", 0, 1),
            (6, 3, "movie", 0, 1),
        ]
        for unit_id, media_id, kind, season, number in units:
            con.execute(
                "insert into media_unit (id, media_id, kind, season_number, number) "
                "values (?,?,?,?,?)",
                (unit_id, media_id, kind, season, number),
            )
        for entry_id, media_id, progress in [(1, 1, 3), (2, 2, 1), (3, 3, 1), (4, 4, 50)]:
            con.execute(
                "insert into library_entry (id, user_id, media_id, status, progress, repeat_count, "
                "created_at, updated_at) values (?,1,?,'current',?,0,'2026-01-01','2026-01-01')",
                (entry_id, media_id, progress),
            )
        # Dated unit progress: two episodes in March, one in early April (UTC), a chapter and a
        # volume in May, and a movie in June.
        progress_rows = [
            (1, 1, "2026-03-10 12:00:00"),
            (1, 2, "2026-03-31 23:30:00"),
            (1, 3, "2026-04-01 00:30:00"),
            (2, 4, "2026-05-02 09:00:00"),
            (2, 5, "2026-05-02 09:00:00"),
            (3, 6, "2026-06-01 20:00:00"),
        ]
        for entry_id, unit_id, at in progress_rows:
            con.execute(
                "insert into unit_progress (entry_id, unit_id, completed_at, source) "
                "values (?,?,?,'manual')",
                (entry_id, unit_id, at),
            )
        con.execute(
            "insert into game (user_id, name, designers, categories, source, archived, "
            "created_at, updated_at) values (1,'Sample Game','[]','[]','manual',0,'2026-01-01',"
            "'2026-01-01')"
        )
        for played_at in ("2026-03-15 10:00:00", "2026-12-31 23:00:00"):
            con.execute(
                "insert into play (user_id, game_id, played_at, cooperative, created_at, "
                "updated_at) values (1,1,?,0,'2026-01-01','2026-01-01')",
                (played_at,),
            )
        con.commit()


def test_0025_follows_0024() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0025").down_revision == "0024"


def test_migration_0025_backfills_and_downgrades(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0024")
    assert "activity_month" not in tables(db)
    seed(db)

    asyncio.run(run_migrations(url))

    assert "activity_month" in tables(db)
    with closing(sqlite3.connect(db)) as con:
        rows = con.execute(
            "select user_id, month, category, count from activity_month order by month, category"
        ).fetchall()
    assert rows == [
        (1, "2026-03", "anime", 2),
        (1, "2026-03", "game", 1),
        (1, "2026-04", "anime", 1),
        (1, "2026-05", "manga", 1),
        (1, "2026-06", "movie", 1),
        (1, "2026-12", "game", 1),
    ]  # the volume and the book's counter are not backfilled

    command.downgrade(alembic_config(url), "0024")

    assert "activity_month" not in tables(db)
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select count(*) from play").fetchone() == (2,)
