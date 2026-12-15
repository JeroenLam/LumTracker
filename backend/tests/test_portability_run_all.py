"""``_run_all`` waits for every worker, unlike ``asyncio.gather`` (see its docstring)."""

from __future__ import annotations

import asyncio

import pytest

from lumtracker.portability.service import _run_all


async def _slow_cleanup(log: list[str]) -> None:
    try:
        await asyncio.sleep(10)
    finally:
        await asyncio.sleep(0.05)  # e.g. closing a database session
        log.append("cleaned")


async def test_a_failing_worker_cancels_the_rest_and_waits_for_their_cleanup() -> None:
    log: list[str] = []

    async def boom() -> None:
        await asyncio.sleep(0.01)
        raise ValueError("nope")

    with pytest.raises(ValueError, match="nope"):
        await _run_all([boom(), _slow_cleanup(log)])
    assert log == ["cleaned"]  # gather() would have raised before the cleanup finished


async def test_cancellation_waits_for_the_workers_to_unwind() -> None:
    log: list[str] = []
    runner = asyncio.ensure_future(_run_all([_slow_cleanup(log), _slow_cleanup(log)]))
    await asyncio.sleep(0.01)
    runner.cancel()
    with pytest.raises(asyncio.CancelledError):
        await runner
    assert log == ["cleaned", "cleaned"]


async def test_all_workers_succeeding_just_returns() -> None:
    done: list[int] = []

    async def ok(n: int) -> None:
        await asyncio.sleep(0)
        done.append(n)

    await _run_all([ok(1), ok(2), ok(3)])
    assert sorted(done) == [1, 2, 3]
