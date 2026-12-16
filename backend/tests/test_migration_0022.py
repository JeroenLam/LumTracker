"""Migration 0022 adds the Steam app id to a populated database (issue #92)."""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path

from alembic import command
from alembic.script import ScriptDirectory

from lumtracker.db import alembic_config, run_migrations
from test_migration_0020 import columns, indexes, seed_play_with_result


def test_0022_follows_0021() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert script.get_revision("0022").down_revision == "0021"


def test_migration_0022_adds_steam_id_with_a_unique_index(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0021")
    assert "steam_app_id" not in columns(db, "game")
    seed_play_with_result(db)
    before = indexes(db, "play")

    asyncio.run(run_migrations(url))

    assert "steam_app_id" in columns(db, "game")
    assert indexes(db, "play") == before
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select name, steam_app_id from game").fetchall() == [("Azul", None)]
        con.execute(
            "insert into game (user_id, name, designers, categories, source, kind, archived, "
            "created_at, updated_at, steam_app_id) values "
            "(1,'Portal','[]','[]','steam','video',0,'2026-01-01','2026-01-01',620)"
        )
        # NULLs never collide, but the same app twice for one user does.
        con.execute(
            "insert into game (user_id, name, designers, categories, source, kind, archived, "
            "created_at, updated_at) values "
            "(1,'Hand made','[]','[]','manual','board',0,'2026-01-01','2026-01-01')"
        )
        try:
            con.execute(
                "insert into game (user_id, name, designers, categories, source, kind, archived, "
                "created_at, updated_at, steam_app_id) values "
                "(1,'Portal again','[]','[]','steam','video',0,'2026-01-01','2026-01-01',620)"
            )
        except sqlite3.IntegrityError:
            pass
        else:  # pragma: no cover
            raise AssertionError("a duplicate Steam app id for one user was accepted")
        con.rollback()

    command.downgrade(alembic_config(url), "0021")
    assert "steam_app_id" not in columns(db, "game")
    assert indexes(db, "play") == before
