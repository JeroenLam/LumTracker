"""Migration 0023 adds the season names table to a populated database (issue #111)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations
from test_migration_0020 import indexes, tables


def seed_media(db: Path) -> None:
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into media (media_type, release_status, title, is_adult, created_at, "
            "updated_at) values ('anime','releasing','Sample Series',0,'2026-01-01','2026-01-01')"
        )
        con.commit()


def test_0023_follows_0022() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0023").down_revision == "0022"


def test_migration_0023_upgrades_and_downgrades(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0022")
    seed_media(db)
    assert "media_season" not in tables(db)

    asyncio.run(run_migrations(url))

    assert "media_season" in tables(db)
    assert "ix_media_season_media_id" in indexes(db, "media_season")
    with closing(sqlite3.connect(db)) as con:
        con.execute("pragma foreign_keys=on")
        con.execute("insert into media_season (media_id, season_number, name) values (1, 1, 'Arc')")
        assert con.execute("select title from media").fetchall() == [("Sample Series",)]
        # Unique per media and season; the season number starts at 1.
        try:
            con.execute("insert into media_season (media_id, season_number, name) values (1,1,'X')")
            raise AssertionError("duplicate season accepted")
        except sqlite3.IntegrityError:
            pass
        try:
            con.execute("insert into media_season (media_id, season_number, name) values (1,0,'X')")
            raise AssertionError("season 0 accepted")
        except sqlite3.IntegrityError:
            pass
        con.commit()

    command.downgrade(alembic_config(url), "0022")

    assert "media_season" not in tables(db)
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select title from media").fetchall() == [("Sample Series",)]


def test_deleting_media_cascades_to_its_season_names(tmp_path: Path) -> None:
    db = tmp_path / "cascade.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0022")
    seed_media(db)
    asyncio.run(run_migrations(url))
    with closing(sqlite3.connect(db)) as con:
        con.execute("pragma foreign_keys=on")
        con.execute("insert into media_season (media_id, season_number, name) values (1, 2, 'Arc')")
        con.execute("delete from media where id = 1")
        assert con.execute("select count(*) from media_season").fetchone() == (0,)
