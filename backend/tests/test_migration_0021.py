"""Migration 0021 adds the game kind to a populated database (issue #91)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations
from test_migration_0020 import columns, indexes, seed_play_with_result, tables


def foreign_keys(db: Path, table: str) -> list[tuple[Any, ...]]:
    with closing(sqlite3.connect(db)) as con:
        return sorted(con.execute(f"pragma foreign_key_list({table})").fetchall())


def index_names(db: Path, table: str) -> set[str]:
    return indexes(db, table)


def snapshot(db: Path) -> dict[str, Any]:
    """Everything 0021 must leave alone: the foreign keys and indexes of game and play."""
    return {
        "play_fk": foreign_keys(db, "play"),
        "play_indexes": index_names(db, "play"),
        # uq_game_user_steam is added by 0022 (issue #92), so it is not part of 0021's snapshot.
        "game_indexes": index_names(db, "game") - {"uq_game_user_steam"},
        "play_group_indexes": index_names(db, "play_group"),
    }


def test_0021_follows_0020() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0021").down_revision == "0020"


def test_migration_0021_adds_kind_and_keeps_everything_else(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0020")
    assert "kind" not in columns(db, "game")
    seed_play_with_result(db)
    before = snapshot(db)

    asyncio.run(run_migrations(url))

    assert "kind" in columns(db, "game")
    assert snapshot(db) == before  # no table was rebuilt: foreign keys and indexes unchanged
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select name, kind from game").fetchall() == [("Azul", "board")]
        assert con.execute("select username from user").fetchall() == [("a",)]
        assert con.execute("select play_id, player_id from play_result").fetchall() == [(1, 1)]
        assert con.execute("select id, game_id from play").fetchall() == [(1, 1)]
        # The default applies to rows inserted by code that does not name the column.
        con.execute(
            "insert into game (user_id, name, designers, categories, source, archived, "
            "created_at, updated_at) values (1,'Doom','[]','[]','manual',0,'2026-01-01','2026-01-01')"
        )
        assert con.execute("select kind from game where name='Doom'").fetchone() == ("board",)
        con.execute("delete from game where name='Doom'")
        con.commit()

    command.downgrade(alembic_config(url), "0020")

    assert "kind" not in columns(db, "game")
    assert snapshot(db) == before
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select name from game").fetchall() == [("Azul",)]
        assert con.execute("select play_id, player_id from play_result").fetchall() == [(1, 1)]


def test_migration_0021_without_plays(tmp_path: Path) -> None:
    db = tmp_path / "empty.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0020")
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into user (username, is_admin, is_active, created_at) "
            "values ('a',1,1,'2026-01-01')"
        )
        con.execute(
            "insert into game (user_id, name, designers, categories, source, archived, "
            "created_at, updated_at) values (1,'Doom','[]','[]','manual',0,'2026-01-01','2026-01-01')"
        )
        con.commit()
    before = snapshot(db)

    asyncio.run(run_migrations(url))
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select kind from game").fetchall() == [("board",)]
    assert snapshot(db) == before

    command.downgrade(alembic_config(url), "0020")
    assert "kind" not in columns(db, "game")
    assert "play" in tables(db) and "game" in tables(db)
    assert snapshot(db) == before
