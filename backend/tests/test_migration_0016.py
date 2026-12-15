"""Migration 0016 adds the latest-chapter columns to a populated database (issue #58)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations


def test_0016_follows_0015_as_the_single_head() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0016").down_revision == "0015"
    assert len(script.get_heads()) == 1


def test_migration_0016_upgrades_a_populated_database(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0015")
    with closing(sqlite3.connect(db)) as con:
        columns = {r[1] for r in con.execute("pragma table_info(media)")}
        assert "latest_chapter" not in columns
        con.execute(
            "insert into user (username, is_admin, is_active, created_at) "
            "values ('a',1,1,'2026-01-01')"
        )
        con.execute(
            "insert into media (media_type, title, release_status, unit_count, is_adult, "
            "created_at, updated_at) values ('manga','Ongoing','releasing',NULL,0,"
            "'2026-01-01','2026-01-01')"
        )
        con.execute(
            "insert into library_entry (user_id, media_id, status, progress, repeat_count, "
            "created_at, updated_at) values (1,1,'current',4,0,'2026-01-01','2026-01-01')"
        )
        con.commit()
    asyncio.run(run_migrations(url))
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select version_num from alembic_version").fetchone()[0] >= "0016"
        # existing rows keep their data and simply have no latest chapter yet
        assert con.execute(
            "select title, release_status, latest_chapter, latest_chapter_source, "
            "latest_chapter_at from media"
        ).fetchall() == [("Ongoing", "releasing", None, None, None)]
        assert con.execute("select status, progress from library_entry").fetchall() == [
            ("current", 4)
        ]
        con.execute(
            "update media set latest_chapter=1122.5, latest_chapter_source='mangaupdates', "
            "latest_chapter_at='2026-12-01 10:00:00'"
        )
        con.commit()
        assert con.execute("select latest_chapter from media").fetchone() == (1122.5,)
    command.downgrade(alembic_config(url), "0015")
    with closing(sqlite3.connect(db)) as con:
        assert "latest_chapter" not in {r[1] for r in con.execute("pragma table_info(media)")}
        assert con.execute("select title from media").fetchall() == [("Ongoing",)]
        assert con.execute("select count(*) from library_entry").fetchone() == (1,)
