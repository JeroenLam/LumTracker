"""Pure and near-pure pieces of the importer: matching helpers, job manager, error mapping."""

from __future__ import annotations

import asyncio
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient

from lumtracker.models import LibraryEntry, LibraryStatus, MediaType
from lumtracker.portability.jobs import ActiveImportError, ImportJobManager, JobState
from lumtracker.portability.matching import (
    MediaFacts,
    entry_changes,
    entry_values,
    merge_values,
    plan_fetch,
)
from lumtracker.portability.parsers import parse_anilist
from lumtracker.portability.schemas import (
    CommitReport,
    ConflictPolicy,
    Counters,
    ExternalRef,
    ImportItem,
    ImportSource,
    ParsedImport,
    RejectedItem,
)
from lumtracker.portability.service import PortabilityService, _cap, merge_parsed
from lumtracker.providers import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderRegistry,
    UnsupportedMediaType,
)
from portability_fakes import Jikan, Mal, Scripted, World, install, seed_media


def item(**kw: Any) -> ImportItem:
    base: dict[str, Any] = {
        "index": 0,
        "media_type": MediaType.ANIME,
        "title": "T",
        "refs": (ExternalRef("mal", "1"),),
    }
    return ImportItem(**{**base, **kw})


def entry(**kw: Any) -> LibraryEntry:
    base: dict[str, Any] = {
        "status": LibraryStatus.CURRENT,
        "score": None,
        "progress": 5,
        "progress_volumes": None,
        "repeat_count": 0,
        "started_on": None,
        "completed_on": None,
        "notes": None,
    }
    return LibraryEntry(**{**base, **kw})


# --- values, diffs, merging --------------------------------------------------------------------


def test_entry_values_drop_none_unless_exact() -> None:
    loose, _ = entry_values(item(score=None, notes=None), None)
    assert set(loose) == {"status", "progress", "repeat_count"}
    exact, _ = entry_values(item(exact=True), None)
    assert exact["score"] is None and exact["notes"] is None and len(exact) == 8


def test_entry_values_clamp_to_known_counts() -> None:
    facts = MediaFacts(1, "T", unit_count=12, volume_count=3)
    values, warnings = entry_values(item(progress=20, progress_volumes=9), facts)
    assert values["progress"] == 12 and values["progress_volumes"] == 3 and len(warnings) == 2
    done, _ = entry_values(item(status=LibraryStatus.COMPLETED), facts)
    assert done["progress"] == 12
    faithful, _ = entry_values(item(status=LibraryStatus.COMPLETED, exact=True), facts)
    assert faithful["progress"] == 0  # a restore keeps what the backup says


def test_entry_values_bad_date_order() -> None:
    bad = {"started_on": date(2020, 5, 1), "completed_on": date(2020, 1, 1)}
    values, warnings = entry_values(item(**bad), None)
    assert "completed_on" not in values and warnings
    values, _ = entry_values(item(exact=True, **bad), None)
    assert values["completed_on"] is None


def test_changes_and_display_values() -> None:
    current = entry(started_on=date(2020, 1, 1), score=50)
    changes = entry_changes(
        current,
        {
            "status": LibraryStatus.COMPLETED,
            "score": 50,
            "started_on": date(2021, 2, 3),
            "notes": "n",
        },
    )
    shown = {c.field: (c.current, c.incoming) for c in changes}
    assert shown == {
        "status": ("current", "completed"),
        "started_on": ("2020-01-01", "2021-02-03"),
        "notes": (None, "n"),
    }


def test_merge_values_rules() -> None:
    current = entry(progress_volumes=4, repeat_count=2, score=70)
    newer = merge_values(
        current,
        {"status": LibraryStatus.CURRENT, "progress": 9, "repeat_count": 1, "progress_volumes": 2},
    )
    assert newer["progress"] == 9 and newer["repeat_count"] == 2 and newer["progress_volumes"] == 4
    older = merge_values(
        current,
        {
            "status": LibraryStatus.CURRENT,
            "progress": 1,
            "repeat_count": 2,
            "notes": "x",
            "score": 1,
        },
    )
    assert older == {"notes": "x"}  # only blanks are filled


def test_plan_fetch_picks_the_first_usable_ref() -> None:
    registry = ProviderRegistry(
        classes={"jikan": Jikan},
        factory=lambda cls, options: cls(options, world=World()),  # type: ignore[call-arg]
    )
    both = item(refs=(ExternalRef("anilist", "9"), ExternalRef("mal", "5")))
    plan, _ = plan_fetch(registry, both)
    assert plan is not None and (plan.provider, plan.external_id) == ("jikan", "5")
    plan, reason = plan_fetch(registry, item(refs=(ExternalRef("anilist", "9"),)))
    assert plan is None and "anilist" in reason
    plan, reason = plan_fetch(registry, item(refs=()))
    assert plan is None and "no external ids" in reason
    movie = item(media_type=MediaType.MOVIE)
    assert plan_fetch(registry, movie)[0] is None


def _mal_registry(*, mal: bool, jikan: bool = True) -> ProviderRegistry:
    classes: dict[str, type[Any]] = {}
    if mal:
        classes["mal"] = Mal
    if jikan:
        classes["jikan"] = Jikan
    return ProviderRegistry(
        classes=classes,
        factory=lambda cls, options: cls(options, world=World()),  # type: ignore[call-arg]
    )


def test_mal_ids_prefer_the_official_provider_and_fall_back_to_jikan() -> None:
    mal_item = item(refs=(ExternalRef("mal", "5"),))
    both = _mal_registry(mal=True)
    plan, _ = plan_fetch(both, mal_item)
    assert plan is not None and (plan.provider, plan.external_id) == ("mal", "5")
    # Not configured (never registered, or switched off): Jikan serves the same ids.
    for registry in (_mal_registry(mal=False), _mal_registry(mal=True)):
        if "mal" in registry.names():
            registry.set_enabled("mal", False)
        plan, _ = plan_fetch(registry, mal_item)
        assert plan is not None and plan.provider == "jikan"
    # Neither available: the reason names both candidates.
    plan, reason = plan_fetch(_mal_registry(mal=False, jikan=False), mal_item)
    assert plan is None and "jikan, mal" in reason


# --- parsed-list helpers -----------------------------------------------------------------------


def test_merge_parsed_renumbers_indexes() -> None:
    a = ParsedImport(
        ImportSource.ANILIST, [item(index=0)], [RejectedItem(1, "r", None, "why")], ["w"]
    )
    b = ParsedImport(ImportSource.ANILIST, [item(index=0)], [], ["w", "w2"])
    merged = merge_parsed(ImportSource.ANILIST, [a, b])
    assert [i.index for i in merged.items] == [0, 2]
    assert merged.rejected[0].index == 1 and merged.warnings == ["w", "w2"]


def test_cap_keeps_the_first_warnings() -> None:
    many = [f"w{i}" for i in range(600)]
    capped = _cap(many)
    assert len(capped) == 501 and capped[-1] == "... and 100 more warnings"
    assert _cap(["a"]) == ["a"]


def test_anilist_duplicates_and_bad_mal_ids() -> None:
    e = {"status": "CURRENT", "media": {"id": 1, "idMal": "abc", "type": "ANIME"}}
    parsed = parse_anilist({"entries": [e, e]}, score_format="POINT_10")
    assert len(parsed.items) == 1 and parsed.items[0].refs == (ExternalRef("anilist", "1"),)
    odd = {"status": "CURRENT", "progress": "many", "media": {"id": "x", "type": "ANIME"}}
    assert parse_anilist({"entries": [odd]}, score_format="POINT_10").rejected


# --- job manager -------------------------------------------------------------------------------


def report() -> CommitReport:
    return CommitReport(
        source=ImportSource.MAL,
        total=0,
        created=0,
        updated=0,
        skipped=0,
        unmatched=0,
        failed=0,
        problems=[],
        warnings=[],
    )


async def finish(manager: ImportJobManager, job_id: str) -> None:
    for job in manager._jobs.values():
        if job.id == job_id and job.task:
            await asyncio.gather(job.task, return_exceptions=True)


async def test_job_lifecycle_ttl_and_ownership() -> None:
    now = datetime(2025, 1, 1, tzinfo=UTC)
    manager = ImportJobManager(timedelta(minutes=10), clock=lambda: now)
    gate = asyncio.Event()

    async def work(counters: Counters) -> CommitReport:
        counters.total = 5
        await gate.wait()
        return report()

    job = manager.start(1, work)
    assert job.active
    await asyncio.sleep(0)
    assert job.state.value == "running" and job.counters.total == 5
    with pytest.raises(ActiveImportError) as caught:
        manager.start(1, work)
    assert caught.value.job_id == job.id and manager.active_for(1) is job
    assert manager.active_for(2) is None
    other = manager.start(2, work)  # another user is independent
    assert manager.get(job.id, 2) is None and manager.get(job.id, 1) is job
    gate.set()
    await finish(manager, job.id)
    await finish(manager, other.id)
    assert job.state.value == "done" and job.report is not None and not job.active
    assert manager.get(job.id, 1) is job
    now += timedelta(minutes=11)
    assert manager.get(job.id, 1) is None  # expired
    assert manager.active_for(1) is None


async def test_job_failures() -> None:
    manager = ImportJobManager()

    async def provider_down(counters: Counters) -> CommitReport:
        raise ProviderError("AniList is down")

    async def crash(counters: Counters) -> CommitReport:
        raise RuntimeError("secret")

    failing = manager.start(1, provider_down)
    await finish(manager, failing.id)
    assert failing.state is JobState.FAILED and failing.error == "AniList is down"
    crashed = manager.start(1, crash)
    await finish(manager, crashed.id)
    assert crashed.error == "unexpected error" and crashed.finished_at is not None


async def test_shutdown_cancels_and_waits() -> None:
    manager = ImportJobManager()

    async def forever(counters: Counters) -> CommitReport:
        await asyncio.sleep(60)
        return report()  # pragma: no cover

    job = manager.start(1, forever)
    await asyncio.sleep(0)
    await manager.shutdown()
    assert job.state is JobState.FAILED and job.error and "cancelled" in job.error
    assert job.task is not None and job.task.done()
    await manager.shutdown()  # idempotent


# --- error mapping inside the service ----------------------------------------------------------


class Exploding:
    """Stands in for AggregationService."""

    def __init__(self, error: BaseException) -> None:
        self.error = error

    async def materialize(self, *args: Any, **kwargs: Any) -> Any:
        raise self.error


@pytest.mark.parametrize(
    ("error", "kind", "reason"),
    [
        (NotFound("x"), "unmatched", "not found at the provider"),
        (ProviderConfigError("Jikan is off"), "unmatched", "Jikan is off"),
        (UnsupportedMediaType("no manga"), "unmatched", "no manga"),
        (ProviderError("503"), "failed", "provider error: 503"),
        (TimeoutError(), "failed", "the provider timed out"),
        (ValueError("bug"), "failed", "unexpected error: ValueError"),
    ],
)
def test_process_maps_errors_to_outcomes(
    auth_client: TestClient, error: BaseException, kind: str, reason: str
) -> None:
    registry = install(auth_client, World())
    app: Any = auth_client.app
    svc = PortabilityService(app.state.session_factory, Exploding(error), registry)  # type: ignore[arg-type]

    async def run() -> Any:
        res = (await _resolve(svc, item(refs=(ExternalRef("mal", "123"),))))[0]
        return await svc._process(
            1, item(refs=(ExternalRef("mal", "123"),)), res, ConflictPolicy.SKIP
        )

    outcome = auth_client.portal.call(run)  # type: ignore[union-attr]
    assert (outcome.kind, outcome.reason) == (kind, reason)


async def _resolve(svc: PortabilityService, it: ImportItem) -> list[Any]:
    from lumtracker.portability.matching import resolve_items

    async with svc._factory() as session:
        return await resolve_items(session, [it])


def test_item_without_a_provider_is_unmatched(auth_client: TestClient) -> None:
    registry = install(auth_client, World(), jikan=False, anilist=False)
    app: Any = auth_client.app
    svc = PortabilityService(app.state.session_factory, app.state.aggregation, registry)

    async def run() -> Any:
        it = item()
        res = (await _resolve(svc, it))[0]
        return await svc._process(1, it, res, ConflictPolicy.SKIP)

    outcome = auth_client.portal.call(run)  # type: ignore[union-attr]
    assert outcome.kind == "unmatched" and "no enabled provider" in outcome.reason


def test_fetch_anilist_needs_list_support(auth_client: TestClient) -> None:
    class Plain(Scripted):
        name = "anilist"
        display_name = "AniList"

    registry = ProviderRegistry(
        classes={"anilist": Plain},
        factory=lambda cls, options: cls(options, world=World()),  # type: ignore[call-arg]
    )
    app: Any = auth_client.app
    svc = PortabilityService(app.state.session_factory, app.state.aggregation, registry)
    seed_media(auth_client, "x", {"mal": "1"})

    async def run() -> None:
        await svc.fetch_anilist("lum")

    with pytest.raises(ProviderConfigError, match="cannot read user lists"):
        auth_client.portal.call(run)  # type: ignore[union-attr]
