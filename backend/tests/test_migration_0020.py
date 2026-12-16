"""Migration 0020 adds play groups to a populated database (issue #90)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations


def tables(db: Path) -> set[str]:
    with closing(sqlite3.connect(db)) as con:
        return {r[0] for r in con.execute("select name from sqlite_master where type='table'")}


def columns(db: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(db)) as con:
        return {r[1] for r in con.execute(f"pragma table_info({table})")}


def indexes(db: Path, table: str) -> set[str]:
    with closing(sqlite3.connect(db)) as con:
        return {r[1] for r in con.execute(f"pragma index_list({table})")}


def seed_play_with_result(db: Path) -> None:
    """A user, a game, one play with one result (a player row is needed for the result)."""
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into user (username, is_admin, is_active, created_at) "
            "values ('a',1,1,'2026-01-01')"
        )
        con.execute(
            "insert into game (user_id, name, designers, categories, source, archived, "
            "created_at, updated_at) values (1,'Azul','[]','[]','manual',0,'2026-01-01','2026-01-01')"
        )
        con.execute(
            "insert into player (user_id, name, is_me, archived, created_at) "
            "values (1,'a',1,0,'2026-01-01')"
        )
        con.execute(
            "insert into play (user_id, game_id, played_at, cooperative, created_at, updated_at) "
            "values (1,1,'2026-01-02',0,'2026-01-02','2026-01-02')"
        )
        con.execute("insert into play_result (play_id, player_id, is_winner) values (1,1,1)")
        con.commit()


def test_0020_follows_0019() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0020").down_revision == "0019"


def test_migration_0020_upgrades_and_downgrades(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0019")
    assert "play_group" not in tables(db)
    seed_play_with_result(db)

    asyncio.run(run_migrations(url))

    assert "play_group" in tables(db)
    assert "group_id" in columns(db, "play")
    assert {"uq_play_group_user_name_ci"} <= indexes(db, "play_group")
    assert "ix_play_user_group" in indexes(db, "play")
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select username from user").fetchall() == [("a",)]
        assert con.execute("select group_id from play").fetchall() == [(None,)]  # untagged
        # Rebuilding play on SQLite must not lose the results of existing plays.
        assert con.execute("select play_id, player_id from play_result").fetchall() == [(1, 1)]
        con.execute("pragma foreign_keys=ON")
        con.execute(
            "insert into play_group (user_id, name, archived, created_at) "
            "values (1,'Friends',0,'2026-01-01')"
        )
        with pytest.raises(sqlite3.IntegrityError):  # names are unique ignoring case
            con.execute(
                "insert into play_group (user_id, name, archived, created_at) "
                "values (1,'friends',0,'2026-01-01')"
            )
        con.execute("update play set group_id = 1")
        con.commit()
        with pytest.raises(sqlite3.IntegrityError):  # group must exist
            con.execute("update play set group_id = 99")
        con.execute("delete from play_group where id = 1")  # deleting keeps the play
        con.commit()
        assert con.execute("select group_id from play").fetchall() == [(None,)]
        # A group that still has plays when the downgrade runs.
        con.execute(
            "insert into play_group (user_id, name, archived, created_at) "
            "values (1,'Friends',0,'2026-01-01')"
        )
        con.execute("update play set group_id = (select id from play_group)")
        con.commit()

    command.downgrade(alembic_config(url), "0019")

    assert "play_group" not in tables(db)
    assert "group_id" not in columns(db, "play")
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select username from user").fetchall() == [("a",)]
        # The downgrade's rebuild of play must not cascade into play_result.
        assert con.execute("select play_id, player_id from play_result").fetchall() == [(1, 1)]
        assert con.execute("select id, game_id from play").fetchall() == [(1, 1)]
