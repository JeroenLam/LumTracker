"""Tests for the database layer and migrations."""

from __future__ import annotations

import sqlite3
from contextlib import closing
from pathlib import Path

import pytest
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from fastapi.testclient import TestClient
from sqlalchemy import create_engine as create_sync_engine
from sqlalchemy import inspect, select, text
from sqlalchemy.exc import IntegrityError

import lumtracker.models  # noqa: F401
from lumtracker.config import Settings
from lumtracker.db import (
    DB_FILENAME,
    Base,
    alembic_config,
    create_engine,
    create_session_factory,
    database_url,
    run_migrations,
    run_migrations_sync,
    sync_url,
)
from lumtracker.main import create_app
from lumtracker.models import AppMeta


def table_names(url: str) -> set[str]:
    """Inspect the database through a short-lived sync engine."""
    engine = create_sync_engine(sync_url(url))
    try:
        return set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


@pytest.fixture
def url(tmp_path: Path) -> str:
    return f"sqlite+aiosqlite:///{tmp_path / 'test.db'}"


def test_database_url_defaults_to_data_dir(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    assert database_url(settings) == f"sqlite+aiosqlite:///{tmp_path / DB_FILENAME}"


def test_database_url_explicit_override(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, database_url="sqlite+aiosqlite:////x/y.db")
    assert database_url(settings) == "sqlite+aiosqlite:////x/y.db"


def test_sync_url_strips_async_driver() -> None:
    assert sync_url("sqlite+aiosqlite:////data/a.db") == "sqlite:////data/a.db"


def test_sync_url_keeps_other_backends() -> None:
    assert sync_url("postgresql+asyncpg://u:p@h/db") == "postgresql+asyncpg://u:p@h/db"


def test_single_migration_head() -> None:
    script = ScriptDirectory.from_config(alembic_config("sqlite+aiosqlite:///x.db"))
    assert len(script.get_heads()) == 1


async def test_fresh_database_gets_schema(url: str, tmp_path: Path) -> None:
    await run_migrations(url)
    assert {"app_meta", "alembic_version"} <= table_names(url)


async def test_migrations_are_idempotent(url: str) -> None:
    await run_migrations(url)
    await run_migrations(url)  # second run must be a no-op, not an error
    with closing(sqlite3.connect(sync_url(url).removeprefix("sqlite:///"))) as conn:
        assert conn.execute("select count(*) from alembic_version").fetchone() == (1,)


async def test_downgrade_to_base_and_back(url: str) -> None:
    from alembic import command

    await run_migrations(url)
    command.downgrade(alembic_config(url), "base")
    assert "app_meta" not in table_names(url)
    run_migrations_sync(url)
    assert "app_meta" in table_names(url)


async def test_models_match_migrations(url: str) -> None:
    """Fails when a model changes without a matching migration."""
    await run_migrations(url)
    engine = create_sync_engine(sync_url(url))
    try:
        with engine.connect() as conn:
            diff = compare_metadata(
                MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata
            )
    finally:
        engine.dispose()
    assert diff == []


async def test_sqlite_pragmas_applied(url: str) -> None:
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with engine.connect() as conn:
            assert (await conn.execute(text("PRAGMA foreign_keys"))).scalar() == 1
            assert (await conn.execute(text("PRAGMA journal_mode"))).scalar() == "wal"
            assert (await conn.execute(text("PRAGMA busy_timeout"))).scalar() == 5000
            assert (await conn.execute(text("PRAGMA cache_size"))).scalar() == -20000
            assert (await conn.execute(text("PRAGMA temp_store"))).scalar() == 2  # MEMORY
    finally:
        await engine.dispose()


async def test_foreign_keys_are_enforced(url: str) -> None:
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with engine.begin() as conn:
            await conn.execute(text("CREATE TABLE parent (id INTEGER PRIMARY KEY)"))
            await conn.execute(
                text("CREATE TABLE child (id INTEGER PRIMARY KEY, p INTEGER REFERENCES parent(id))")
            )
            with pytest.raises(IntegrityError):
                await conn.execute(text("INSERT INTO child (p) VALUES (99)"))
    finally:
        await engine.dispose()


async def test_session_roundtrip(url: str) -> None:
    await run_migrations(url)
    engine = create_engine(url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            session.add(AppMeta(key="hello", value="world"))
            await session.commit()
        async with factory() as session:
            row = (await session.execute(select(AppMeta))).scalar_one()
            assert (row.key, row.value) == ("hello", "world")
            assert row.updated_at is not None
    finally:
        await engine.dispose()


def test_app_startup_creates_database_and_persists(tmp_path: Path) -> None:
    data = tmp_path / "fresh" / "data"  # does not exist yet
    settings = Settings(data_dir=data)
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").status_code == 200
    assert (data / DB_FILENAME).is_file()
    # Restart: schema already present, startup must succeed (no-op migration).
    with TestClient(create_app(settings)) as client:
        assert client.get("/api/health").status_code == 200


def test_session_dependency_provides_working_session(tmp_path: Path) -> None:
    from fastapi import Depends
    from sqlalchemy.ext.asyncio import AsyncSession

    from lumtracker.auth.deps import public
    from lumtracker.db import get_session

    app = create_app(Settings(data_dir=tmp_path))

    @app.get("/api/_probe")
    @public
    async def probe(session: AsyncSession = Depends(get_session)) -> dict[str, int]:  # noqa: B008
        return {"one": (await session.execute(text("select 1"))).scalar_one()}

    with TestClient(app) as client:
        assert client.get("/api/_probe").json() == {"one": 1}


def test_create_revision_autogenerates_for_pending_model_change(tmp_path: Path) -> None:
    """Add a model temporarily and check an autogenerated revision picks it up."""
    from sqlalchemy import Column, Integer

    from lumtracker.db import MIGRATIONS_DIR, create_revision

    class Tmp(Base):
        __tablename__ = "tmp_pending"
        id = Column(Integer, primary_key=True)

    created: Path | None = None
    try:
        created = create_revision("pending table", tmp_path / "scratch.db")
        text_ = created.read_text()
        assert "tmp_pending" in text_ and "create_table" in text_
        assert created.parent == MIGRATIONS_DIR / "versions"
    finally:
        Base.metadata.remove(Tmp.__table__)  # type: ignore[arg-type]
        if created is not None:
            created.unlink()


def test_migrate_cli_usage_error(capsys: pytest.CaptureFixture[str]) -> None:
    from lumtracker.migrate_cli import main

    assert main([]) == 2
    assert "usage" in capsys.readouterr().err


def test_migrate_cli_no_changes_creates_empty_revision(
    capsys: pytest.CaptureFixture[str],
) -> None:
    from lumtracker.migrate_cli import main

    assert main(["noop"]) == 0
    path = Path(capsys.readouterr().out.strip().splitlines()[-1])
    try:
        assert path.is_file()
    finally:
        path.unlink()


def test_external_id_migration_backfills_media_type(tmp_path: Path) -> None:
    """Upgrading a database that already has external ids must not fail and must backfill."""
    url = f"sqlite+aiosqlite:///{tmp_path / 'old.db'}"
    run_migrations_sync(url, "0003")
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        conn.execute(
            "INSERT INTO media (id, media_type, release_status, title, is_adult, created_at,"
            " updated_at) VALUES (1, 'manga', 'finished', 'M', 0, '2026-01-01', '2026-01-01')"
        )
        conn.execute(
            "INSERT INTO external_id (media_id, provider, external_id) VALUES (1, 'mal', '5')"
        )
        conn.commit()
    run_migrations_sync(url)
    with closing(sqlite3.connect(tmp_path / "old.db")) as conn:
        assert conn.execute("SELECT media_type FROM external_id").fetchall() == [("manga",)]
