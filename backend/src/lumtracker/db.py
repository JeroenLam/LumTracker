"""Database layer: engine, sessions, naming conventions and migrations.

LumTracker stores everything in a single SQLite file under the data directory.
The SQL used is kept portable so another database can be supported later.

Two URL flavours are in play:

* the *async* URL (``sqlite+aiosqlite://``) used by the application, and
* the *sync* URL (``sqlite://``) used by Alembic, which is run in a worker
  thread so it never needs its own event loop.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from fastapi import Request
from sqlalchemy import MetaData, event
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase

from lumtracker.config import Settings

DB_FILENAME = "lumtracker.db"
MIGRATIONS_DIR = Path(__file__).parent / "migrations"

# Deterministic constraint names are required for SQLite batch migrations.
NAMING_CONVENTION = {
    "ix": "ix_%(column_0_label)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
    "ck": "ck_%(table_name)s_%(constraint_name)s",
    "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
    "pk": "pk_%(table_name)s",
}


class Base(DeclarativeBase):
    """Declarative base for all ORM models."""

    metadata = MetaData(naming_convention=NAMING_CONVENTION)


def database_url(settings: Settings) -> str:
    """Return the async database URL (explicit setting, else a file in ``data_dir``)."""
    if settings.database_url:
        return settings.database_url
    return f"sqlite+aiosqlite:///{settings.data_dir / DB_FILENAME}"


def sync_url(url: str) -> str:
    """Convert an async URL to the equivalent sync one (used by Alembic)."""
    parsed = make_url(url)
    if parsed.drivername.startswith("sqlite"):
        parsed = parsed.set(drivername="sqlite")
    return parsed.render_as_string(hide_password=False)


def _set_sqlite_pragmas(dbapi_conn: Any, _record: Any) -> None:
    """Apply per-connection SQLite pragmas: FK enforcement, WAL, sane durability."""
    cursor = dbapi_conn.cursor()
    cursor.execute("PRAGMA foreign_keys=ON")
    cursor.execute("PRAGMA journal_mode=WAL")
    cursor.execute("PRAGMA synchronous=NORMAL")
    cursor.execute("PRAGMA busy_timeout=5000")
    cursor.execute("PRAGMA cache_size=-20000")  # 20 MB page cache per connection (default 2 MB)
    cursor.execute("PRAGMA temp_store=MEMORY")  # sort/group temp b-trees stay off the disk
    cursor.close()


def create_engine(url: str) -> AsyncEngine:
    """Create the async engine, wiring SQLite pragmas when applicable."""
    engine = create_async_engine(url)
    if make_url(url).get_backend_name() == "sqlite":
        event.listen(engine.sync_engine, "connect", _set_sqlite_pragmas)
    return engine


async def dispose_engine(engine: AsyncEngine) -> None:
    """Dispose ``engine`` once SQLAlchemy's own background connection cleanups have finished.

    When a task is cancelled while closing a connection (an import job interrupted at
    shutdown, say), SQLAlchemy's aiosqlite adapter finishes the close in a detached task. If
    the engine is disposed, or the event loop closed, before that task is done, it waits on a
    database thread that has already stopped and never completes. Waiting for those tasks
    first, with a bound so a stuck one cannot block shutdown, avoids that.
    """
    for _ in range(2):  # a cleanup can itself start another one
        pending = [
            t
            for t in asyncio.all_tasks()
            if t is not asyncio.current_task()
            and "_terminate_graceful_close" in getattr(t.get_coro(), "__qualname__", "")
        ]
        if not pending:
            break
        await asyncio.wait(pending, timeout=5)
    await engine.dispose()
    # Closing the pool can spawn more of them; let them finish before the loop goes away.
    leftover = [
        t
        for t in asyncio.all_tasks()
        if t is not asyncio.current_task()
        and "_terminate_graceful_close" in getattr(t.get_coro(), "__qualname__", "")
    ]
    if leftover:
        await asyncio.wait(leftover, timeout=5)


def create_session_factory(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    """Create a session factory bound to ``engine`` (objects stay usable after commit)."""
    return async_sessionmaker(engine, expire_on_commit=False)


def alembic_config(url: str) -> Config:
    """Build an Alembic config pointing at the packaged migrations."""
    cfg = Config()
    cfg.set_main_option("script_location", str(MIGRATIONS_DIR))
    cfg.attributes["sqlalchemy_url"] = sync_url(url)
    return cfg


def run_migrations_sync(url: str, revision: str = "head") -> None:
    """Upgrade the database to ``revision`` (blocking)."""
    command.upgrade(alembic_config(url), revision)


async def run_migrations(url: str, revision: str = "head") -> None:
    """Upgrade the database to ``revision`` without blocking the event loop."""
    await asyncio.to_thread(run_migrations_sync, url, revision)


async def get_session(request: Request) -> AsyncIterator[AsyncSession]:
    """FastAPI dependency yielding a session; commits are the caller's decision."""
    factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with factory() as session:
        yield session


def create_revision(message: str, scratch_db: Path) -> Path:
    """Autogenerate a new migration by diffing the models against a migrated scratch DB.

    The scratch database is brought to the current head first, so the generated
    revision contains only the pending model changes. Returns the new script path.
    """
    url = f"sqlite+aiosqlite:///{scratch_db}"
    run_migrations_sync(url)
    script = command.revision(alembic_config(url), message=message, autogenerate=True)
    if script is None or isinstance(script, list):
        raise RuntimeError("Alembic did not produce exactly one revision")
    return Path(script.path)
