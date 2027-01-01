"""Migration 0026 adds pinned book fields to a populated database (issue #121)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations
from test_migration_0020 import columns


def test_0026_follows_0025() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0026").down_revision == "0025"


def test_migration_0026_upgrades_and_downgrades(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0025")
    assert "pinned_fields" not in columns(db, "media")
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into media (media_type, title, release_status, is_adult, created_at, "
            "updated_at) values ('book','Sample Book','finished',0,'2026-01-01','2026-01-01')"
        )
        con.commit()

    asyncio.run(run_migrations(url))

    assert "pinned_fields" in columns(db, "media")
    with closing(sqlite3.connect(db)) as con:
        # Existing rows get an empty list, and the column refuses NULL.
        assert con.execute("select title, pinned_fields from media").fetchall() == [
            ("Sample Book", "[]")
        ]
        con.execute(
            "insert into media (media_type, title, release_status, is_adult, created_at, "
            "updated_at, pinned_fields) values ('book','New','finished',0,'2026-01-01',"
            "'2026-01-01','[\"title\"]')"
        )
        con.commit()

    command.downgrade(alembic_config(url), "0025")

    assert "pinned_fields" not in columns(db, "media")
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select title from media order by id").fetchall() == [
            ("Sample Book",),
            ("New",),
        ]
