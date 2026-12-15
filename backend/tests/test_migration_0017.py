"""Migration 0017 adds the games tables to a populated database (issue #78)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations

TABLES = {"game", "player", "play", "play_result"}


def tables(db: Path) -> set[str]:
    with closing(sqlite3.connect(db)) as con:
        return {r[0] for r in con.execute("select name from sqlite_master where type='table'")}


def test_0017_follows_0016() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0017").down_revision == "0016"


def test_migration_0017_upgrades_and_downgrades(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0016")
    assert not TABLES & tables(db)
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into user (username, is_admin, is_active, created_at) "
            "values ('a',1,1,'2026-01-01')"
        )
        con.commit()
    asyncio.run(run_migrations(url))
    assert tables(db) >= TABLES
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select username from user").fetchall() == [("a",)]
        indexes = {r[1] for r in con.execute("pragma index_list(play)")}
        assert {"ix_play_user_game", "ix_play_user_played_at"} <= indexes
        assert "ix_play_result_player" in {
            r[1] for r in con.execute("pragma index_list(play_result)")
        }
        con.execute(
            "insert into player (user_id, name, is_me, archived, created_at) "
            "values (1,'a',1,0,'2026-01-01')"
        )
        con.commit()
    command.downgrade(alembic_config(url), "0016")
    assert not TABLES & tables(db)
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select username from user").fetchall() == [("a",)]
