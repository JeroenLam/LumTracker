"""``dispose_engine`` waits for SQLAlchemy's detached connection-close tasks."""

from __future__ import annotations

import asyncio

from lumtracker.db import create_engine, dispose_engine


async def test_waits_for_detached_connection_cleanups_before_disposing() -> None:
    events: list[str] = []

    async def _terminate_graceful_close() -> None:  # named like SQLAlchemy's adapter coroutine
        await asyncio.sleep(0.05)
        events.append("closed")

    task = asyncio.ensure_future(_terminate_graceful_close())
    engine = create_engine("sqlite+aiosqlite:///:memory:")
    await dispose_engine(engine)
    assert events == ["closed"] and task.done()


async def test_without_cleanups_it_just_disposes() -> None:
    await dispose_engine(create_engine("sqlite+aiosqlite:///:memory:"))
