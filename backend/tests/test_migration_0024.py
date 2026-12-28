"""Migration 0024 adds player groups to a populated database (issue #117)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations
from test_migration_0020 import columns, indexes, seed_play_with_result


def test_0024_follows_0023() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0024").down_revision == "0023"


def test_migration_0024_upgrades_and_downgrades(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0023")
    assert "group_id" not in columns(db, "player")
    seed_play_with_result(db)

    asyncio.run(run_migrations(url))

    assert "group_id" in columns(db, "player")
    assert "ix_player_group_id" in indexes(db, "player")
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select name, group_id from player").fetchall() == [("a", None)]
        con.execute("pragma foreign_keys=ON")
        con.execute(
            "insert into play_group (user_id, name, archived, created_at) "
            "values (1,'Friends',0,'2026-01-01')"
        )
        con.execute("update player set group_id = 1")
        con.commit()
        with pytest.raises(sqlite3.IntegrityError):  # the group must exist
            con.execute("update player set group_id = 99")
        con.execute("delete from play_group where id = 1")  # deleting untags, keeps the player
        con.commit()
        assert con.execute("select name, group_id from player").fetchall() == [("a", None)]
        # A tagged player when the downgrade runs.
        con.execute(
            "insert into play_group (user_id, name, archived, created_at) "
            "values (1,'Friends',0,'2026-01-01')"
        )
        con.execute("update player set group_id = (select max(id) from play_group)")
        con.commit()

    command.downgrade(alembic_config(url), "0023")

    assert "group_id" not in columns(db, "player")
    assert {"uq_player_user_name_ci", "uq_player_user_me"} <= indexes(db, "player")
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select username from user").fetchall() == [("a",)]
        assert con.execute("select id, name, is_me from player").fetchall() == [(1, "a", 1)]
        # The rebuild of player must not lose the results of existing plays.
        assert con.execute("select play_id, player_id from play_result").fetchall() == [(1, 1)]
        assert con.execute("select id, game_id from play").fetchall() == [(1, 1)]
        con.execute("pragma foreign_keys=ON")
        assert con.execute("pragma foreign_key_check").fetchall() == []
