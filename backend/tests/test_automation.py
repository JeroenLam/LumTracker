"""Automation rules: matching, actions, exactly-once, failure isolation (no real network)."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from arr_fakes import API_KEY, FakeServarr
from integration_contract import make_session_factory
from lumtracker.automation import AutomationService
from lumtracker.config import IntegrationSettings, NotificationChannel, NotificationSettings
from lumtracker.integrations import SecretBox, SyncEngine
from lumtracker.integrations.base import MediaRef, UnitRef
from lumtracker.integrations.connectors.radarr import RadarrConfig, RadarrIntegration
from lumtracker.integrations.connectors.sonarr import SonarrConfig, SonarrIntegration
from lumtracker.integrations.engine import SEARCH_TIMEOUT_SECONDS
from lumtracker.integrations.schema import encode_config, validate_config
from lumtracker.models import (
    AutomationRule,
    AutomationRun,
    ExternalId,
    IntegrationInstance,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaTitle,
    MediaType,
    MediaUnit,
    TitleKind,
    UnitKind,
    User,
    UserPreference,
)
from lumtracker.notifications.service import NotificationService
from lumtracker.scheduler.events import EventBus, NewUnitAvailable

BOX = SecretBox("a" * 32)
HOOK = "https://hooks.example.com/token-xyz"


class Hooks:
    """Records notification deliveries (httpx transport) and can fail them."""

    def __init__(self, status: int = 200) -> None:
        self.status = status
        self.requests: list[httpx.Request] = []

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            return httpx.Response(self.status)

        return httpx.MockTransport(handler)


@dataclass
class Env:
    factory: async_sessionmaker[AsyncSession]
    user_id: int
    bus: EventBus
    service: AutomationService
    engine: SyncEngine
    sonarr: FakeServarr
    radarr: FakeServarr
    hooks: Hooks
    media_id: int = 0
    unit_ids: list[int] = field(default_factory=list)

    async def rule(self, **over: Any) -> int:
        values: dict[str, Any] = {
            "user_id": self.user_id,
            "name": "r",
            "enabled": True,
            "notify": True,
            "search": True,
        }
        values.update(over)
        async with self.factory() as s:
            row = AutomationRule(**values)
            s.add(row)
            await s.commit()
            return row.id

    async def add_instance(self, kind: str = "sonarr", **over: Any) -> int:
        if kind == "sonarr":
            model: Any = SonarrConfig
            raw: dict[str, Any] = {"base_url": "http://sonarr.lan:8989", "api_key": API_KEY}
        else:
            model, raw = RadarrConfig, {"base_url": "http://radarr.lan:7878", "api_key": API_KEY}
        raw |= {"root_folder_path": "/x", "quality_profile_id": 1}
        cfg = validate_config(model, raw)
        values: dict[str, Any] = {
            "integration_id": kind,
            "name": kind.title(),
            "user_id": self.user_id,
            "enabled": True,
            "config": encode_config(model, cfg, BOX),
        }
        values.update(over)
        async with self.factory() as s:
            row = IntegrationInstance(**values)
            s.add(row)
            await s.commit()
            return row.id

    async def add_media(
        self,
        title: str,
        ids: dict[str, str],
        media_type: MediaType = MediaType.SERIES,
        status: LibraryStatus | None = LibraryStatus.CURRENT,
        user_id: int | None = None,
        numbers: tuple[int, ...] = (1, 2),
    ) -> tuple[int, list[int]]:
        async with self.factory() as s:
            media = Media(media_type=media_type, title=title)
            media.external_ids = [
                ExternalId(media_type=media_type, provider=p, external_id=i) for p, i in ids.items()
            ]
            media.units = [
                MediaUnit(kind=UnitKind.EPISODE, season_number=1, number=float(n)) for n in numbers
            ]
            s.add(media)
            await s.flush()
            if status is not None:
                s.add(
                    LibraryEntry(user_id=user_id or self.user_id, media_id=media.id, status=status)
                )
            await s.commit()
            return media.id, sorted(u.id for u in media.units)

    def event(
        self, media_id: int | None = None, unit_ids: list[int] | None = None, **over: Any
    ) -> NewUnitAvailable:
        units = unit_ids if unit_ids is not None else self.unit_ids
        values: dict[str, Any] = {
            "media_id": media_id or self.media_id,
            "media_type": MediaType.SERIES,
            "title": "Severance",
            "kind": UnitKind.EPISODE,
            "unit_ids": tuple(units),
            "numbers": tuple(float(i + 1) for i in range(len(units))),
            "detected_at": datetime(2026, 1, 1, tzinfo=UTC),
        }
        values.update(over)
        return NewUnitAvailable(**values)

    async def publish(self, event: NewUnitAvailable | None = None) -> int:
        delivered = await self.bus.publish(event or self.event())
        await self.service.drain()
        return delivered

    async def runs(self) -> list[tuple[str, str, int]]:
        async with self.factory() as s:
            rows = await s.scalars(select(AutomationRun).order_by(AutomationRun.id))
            return [(r.action, r.status, r.unit_id) for r in rows]


def _episodes(api: FakeServarr) -> None:
    # Severance (series id 11) has season 1 episodes 1..5 as ids 1102..1106 in the fixture.
    api.docs_q[("/api/v3/episode", "seriesId=11")] = [
        {"id": 1101 + n, "seasonNumber": 1, "episodeNumber": n} for n in range(1, 6)
    ]


@pytest.fixture
async def env(tmp_path: Path) -> AsyncIterator[Env]:
    engine, factory, user_id = await make_session_factory(tmp_path / "auto.db")
    sonarr = FakeServarr("sonarr", "/api/v3/series")
    radarr = FakeServarr("radarr", "/api/v3/movie")
    _episodes(sonarr)
    servers = {"sonarr": sonarr, "radarr": radarr}
    classes: Any = {"sonarr": SonarrIntegration, "radarr": RadarrIntegration}

    def build(cls: Any, config: Any) -> Any:
        server = servers[cls.id]

        async def instant(_: float) -> None:
            return None

        return cls(config, transport=httpx.MockTransport(server), sleep=instant)

    bus = EventBus()
    sync = SyncEngine(factory, BOX, bus, IntegrationSettings(), classes=classes, factory=build)
    hooks = Hooks()
    notifications = NotificationService(
        NotificationSettings(
            channels=[NotificationChannel(name="mine", url=SecretStr(HOOK), rules_only=True)]
        ),
        transport=hooks.transport(),
    )
    service = AutomationService(factory, sync, notifications)
    service.attach(bus)
    e = Env(factory, user_id, bus, service, sync, sonarr, radarr, hooks)
    e.media_id, e.unit_ids = await e.add_media("Severance", {"tmdb": "95396", "tvdb": "371980"})
    yield e
    service.detach()
    await engine.dispose()


# -- the acceptance criterion --------------------------------------------------------------


async def test_new_episode_triggers_one_search_and_one_notification_exactly_once(env: Env) -> None:
    await env.add_instance()
    await env.rule()
    assert await env.publish() == 1  # the bus saw a healthy handler
    assert env.sonarr.commands == [{"name": "EpisodeSearch", "episodeIds": [1102, 1103]}]
    assert len(env.hooks.requests) == 1
    assert [(a, s) for a, s, _ in await env.runs()] == [("notify", "ok")] * 2 + [
        ("search", "ok")
    ] * 2
    # The same event again (a replay, a duplicate publish): nothing happens twice.
    await env.publish()
    await env.publish()
    assert len(env.sonarr.commands) == 1
    assert len(env.hooks.requests) == 1
    assert len(await env.runs()) == 4


async def test_concurrent_deliveries_run_once(env: Env) -> None:
    await env.add_instance()
    await env.rule()
    await asyncio.gather(env.bus.publish(env.event()), env.bus.publish(env.event()))
    await env.service.drain()
    assert len(env.sonarr.commands) == 1
    assert len(env.hooks.requests) == 1


async def test_only_unclaimed_units_run_for_a_partly_seen_event(env: Env) -> None:
    await env.add_instance()
    await env.rule()
    await env.publish(env.event(unit_ids=env.unit_ids[:1]))
    await env.publish()  # now both units; the first was already handled
    assert [c["episodeIds"] for c in env.sonarr.commands] == [[1102], [1103]]


# -- off by default, matching ---------------------------------------------------------------


async def test_nothing_happens_without_an_enabled_rule(env: Env) -> None:
    await env.add_instance()
    await env.rule(enabled=False)
    await env.publish()
    assert env.sonarr.commands == [] and env.hooks.requests == []
    assert await env.runs() == []


async def test_rule_for_all_items_needs_a_watching_entry(env: Env) -> None:
    await env.add_instance()
    await env.rule()
    media, units = await env.add_media("Planned", {"tvdb": "1"}, status=LibraryStatus.PLANNING)
    await env.publish(env.event(media, units))
    other, units2 = await env.add_media("Nobody", {"tvdb": "2"}, status=None)
    await env.publish(env.event(other, units2))
    assert env.sonarr.commands == [] and env.hooks.requests == []


async def test_repeating_counts_as_watching(env: Env) -> None:
    await env.rule(search=False)
    media, units = await env.add_media("Again", {"tvdb": "3"}, status=LibraryStatus.REPEATING)
    await env.publish(env.event(media, units))
    assert len(env.hooks.requests) == 1


async def test_per_item_rule_covers_any_library_entry_and_only_that_item(env: Env) -> None:
    await env.add_instance()
    planned, units = await env.add_media(
        "Severance Planned", {"tvdb": "371981"}, status=LibraryStatus.PLANNING
    )
    await env.rule(media_id=planned, search=False)
    await env.publish(env.event(planned, units))
    assert len(env.hooks.requests) == 1
    await env.publish()  # the other (current) item is not covered by that rule
    assert len(env.hooks.requests) == 1


async def test_rule_of_another_user_or_inactive_user_does_not_fire(env: Env) -> None:
    async with env.factory() as s:
        other = User(username="other")
        gone = User(username="gone", is_active=False)
        s.add_all([other, gone])
        await s.commit()
        other_id, gone_id = other.id, gone.id
    await env.rule(user_id=other_id, search=False)  # other has no library entry
    await env.rule(user_id=gone_id, search=False)
    async with env.factory() as s:
        s.add_all(
            [
                LibraryEntry(user_id=gone_id, media_id=env.media_id, status=LibraryStatus.CURRENT),
            ]
        )
        await s.commit()
    await env.publish()
    assert env.hooks.requests == []


# -- dedupe across rules --------------------------------------------------------------------


async def test_two_rules_of_one_user_search_once_and_two_users_notify_once(env: Env) -> None:
    await env.add_instance()
    async with env.factory() as s:
        other = User(username="other")
        s.add(other)
        await s.commit()
        other_id = other.id
        s.add(LibraryEntry(user_id=other_id, media_id=env.media_id, status=LibraryStatus.CURRENT))
        await s.commit()
    await env.rule()
    await env.rule(name="second")
    await env.rule(user_id=other_id, search=False)
    await env.publish()
    assert len(env.sonarr.commands) == 1
    assert len(env.hooks.requests) == 1


# -- failures never escape ------------------------------------------------------------------


async def test_sonarr_failure_is_recorded_not_raised_and_not_retried(
    env: Env, caplog: pytest.LogCaptureFixture
) -> None:
    await env.add_instance()
    await env.rule(notify=False)
    env.sonarr.status_for["/api/v3/command"] = 500
    assert await env.publish() == 1
    assert {s for _, s, _ in await env.runs()} == {"failed"}
    assert "failed on Sonarr" in caplog.text
    assert API_KEY not in caplog.text
    first = len(env.sonarr.requests)
    await env.publish()  # exactly once: a failed search is not attempted again
    assert len(env.sonarr.requests) == first


async def test_unknown_series_and_unlisted_episode_are_failures(env: Env) -> None:
    await env.add_instance()
    await env.rule(notify=False)
    media, units = await env.add_media("Unheard Of", {"tvdb": "999999"})
    await env.publish(env.event(media, units))
    env.sonarr.docs_q[("/api/v3/episode", "seriesId=11")] = []
    await env.publish()
    assert {s for _, s, _ in await env.runs()} == {"failed"}
    assert env.sonarr.commands == []


async def test_search_skipped_without_matching_instance(env: Env) -> None:
    await env.rule(notify=False)
    await env.add_instance(enabled=False)
    await env.add_instance("radarr")  # radarr ignores series
    async with env.factory() as s:
        s.add(
            IntegrationInstance(integration_id="gone", name="g", user_id=env.user_id, enabled=True)
        )
        await s.commit()
    await env.publish()
    assert {(s) for _, s, _ in await env.runs()} == {"skipped"}
    assert env.radarr.requests == []


async def test_notification_skipped_without_rules_only_channel_and_failures_do_not_raise(
    env: Env,
) -> None:
    await env.rule(search=False)
    env.hooks.status = 500
    assert await env.publish() == 1
    assert {s for _, s, _ in await env.runs()} == {"skipped"}  # delivery failed -> nothing sent
    plain = NotificationService(
        NotificationSettings(channels=[NotificationChannel(name="b", url=SecretStr(HOOK))]),
        transport=env.hooks.transport(),
    )
    svc = AutomationService(env.factory, env.engine, plain)
    status, detail = await svc._notify(env.event())
    assert status == "skipped" and detail is not None and "rules_only" in detail


async def test_one_failing_action_does_not_stop_the_rest(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    await env.add_instance()
    await env.rule()

    async def boom(self: Any, event: Any) -> None:
        raise RuntimeError("down")

    monkeypatch.setattr(NotificationService, "notify_rules", boom)
    assert await env.publish() == 1
    assert len(env.sonarr.commands) == 1
    assert ("notify", "failed", env.unit_ids[0]) in await env.runs()


async def test_handler_never_blocks_the_bus(env: Env) -> None:
    await env.add_instance()
    await env.rule()
    await env.bus.publish(env.event())
    assert env.sonarr.commands == []  # work is scheduled, not awaited by publish()
    await env.service.drain()
    assert len(env.sonarr.commands) == 1


async def test_unexpected_error_in_processing_is_logged(
    env: Env, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    async def boom(self: Any, event: Any) -> None:
        raise RuntimeError("db gone")

    monkeypatch.setattr(AutomationService, "process", boom)
    assert await env.publish() == 1
    assert "automation failed" in caplog.text


async def test_a_failing_rule_does_not_stop_the_next(
    env: Env, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    first = await env.rule(search=False)
    await env.rule(search=False, name="two")
    real = AutomationService._run_rule

    async def flaky(self: Any, rule_id: int, event: Any, handled: Any) -> None:
        if rule_id == first:
            raise RuntimeError("boom")
        await real(self, rule_id, event, handled)

    monkeypatch.setattr(AutomationService, "_run_rule", flaky)
    await env.publish()
    assert "automation rule" in caplog.text
    assert len(env.hooks.requests) == 1


async def test_rule_deleted_or_disabled_meanwhile_is_skipped(env: Env) -> None:
    rule = await env.rule(enabled=False)
    await env.service._run_rule(rule, env.event(), {})
    await env.service._run_rule(9999, env.event(), {})
    assert env.hooks.requests == []


async def test_search_for_vanished_media_is_skipped(env: Env) -> None:
    rule = AutomationRule(user_id=env.user_id, name="x")
    ev = env.event(media_id=424242)
    assert await env.service._search(rule, ev) == ("skipped", "media no longer exists")


async def test_detach_stops_events_and_cancels_work(env: Env) -> None:
    await env.rule(search=False)
    env.service.detach()
    env.service.detach()  # idempotent
    await env.bus.publish(env.event())
    await env.service.drain()
    assert env.hooks.requests == []


# -- radarr ---------------------------------------------------------------------------------


async def test_movie_triggers_a_radarr_search(env: Env) -> None:
    await env.add_instance("radarr")
    await env.add_instance()  # sonarr must stay out of it
    await env.rule(notify=False)
    media, units = await env.add_media("The Matrix", {"tmdb": "603"}, MediaType.MOVIE, numbers=(1,))
    await env.publish(env.event(media, units, media_type=MediaType.MOVIE, kind=UnitKind.EPISODE))
    assert env.radarr.commands == [{"name": "MoviesSearch", "movieIds": [21]}]
    assert env.sonarr.commands == []


# -- connectors and engine ------------------------------------------------------------------


def ref(media_type: str = "series", ids: dict[str, str] | None = None) -> MediaRef:
    return MediaRef(1, media_type, "Severance", ids or {"tvdb": "371980"})


async def test_connector_search_units_paths(env: Env) -> None:
    api = FakeServarr("sonarr", "/api/v3/series")
    _episodes(api)

    async def instant(_: float) -> None:
        return None

    sonarr = SonarrIntegration(
        SonarrConfig(base_url="http://s.lan", api_key=SecretStr(API_KEY), root_folder_path="/x"),
        transport=httpx.MockTransport(api),
        sleep=instant,
    )
    try:
        assert await sonarr.search_units(ref("movie"), [UnitRef(1, 1)]) == 0
        assert await sonarr.search_episode([]) == 0
        assert await sonarr.search_units(ref(), [UnitRef(1, 2.0)]) == 1
        assert api.commands == [{"name": "EpisodeSearch", "episodeIds": [1103]}]
        from lumtracker.integrations.connectors._arr import ArrError

        with pytest.raises(ArrError, match="does not have"):
            await sonarr.search_units(ref(ids={"tvdb": "1"}), [UnitRef(1, 1)])
        with pytest.raises(ArrError, match="returned a series without"):
            await sonarr._search({}, [UnitRef(1, 1)])
    finally:
        await sonarr.aclose()

    radarr = RadarrIntegration(
        RadarrConfig(base_url="http://r.lan", api_key=SecretStr(API_KEY), root_folder_path="/x"),
        transport=httpx.MockTransport(FakeServarr("radarr", "/api/v3/movie")),
    )
    try:
        assert await radarr.search_movie([]) == 0
        with pytest.raises(Exception, match="without an id"):
            await radarr._search({}, [])
    finally:
        await radarr.aclose()


async def test_engine_search_reports_errors_redacted_and_times_out(
    env: Env, monkeypatch: pytest.MonkeyPatch
) -> None:
    await env.add_instance()
    env.sonarr.status_for["/api/v3/command"] = 401
    out = await env.engine.search(env.user_id, ref(), [UnitRef(1, 1)])
    assert len(out) == 1 and out[0].error is not None and API_KEY not in out[0].error

    async def slow(self: Any, media: Any, units: Any) -> int:
        await asyncio.sleep(10)
        return 1

    monkeypatch.setattr(SonarrIntegration, "search_units", slow)
    monkeypatch.setattr("lumtracker.integrations.engine.SEARCH_TIMEOUT_SECONDS", 0.01)
    out = await env.engine.search(env.user_id, ref(), [UnitRef(1, 1)])
    assert out[0].error == "timed out"
    assert SEARCH_TIMEOUT_SECONDS == 20.0


def test_search_capability_is_validated_and_default_is_unsupported() -> None:
    from lumtracker.integrations import Integration, NotSupported
    from lumtracker.integrations.registry import check_integration_class
    from test_integrations_media_info import _connector

    with pytest.raises(ValueError, match="search_units"):
        check_integration_class(_connector(supports_search=True))

    cls = _connector(supports_search=True)

    async def search_units(self: Any, media: MediaRef, units: Any) -> int:
        return 0

    cls.search_units = search_units  # type: ignore[method-assign]
    check_integration_class(cls)

    with pytest.raises(NotSupported):
        asyncio.run(Integration.search_units(cls.__new__(cls), ref(), []))


@pytest.mark.parametrize(
    ("language", "shown"), [(None, "Severance (EN)"), ("default", "Severance")]
)
async def test_notification_text_uses_the_rule_owners_title_language(
    env: Env, language: str | None, shown: str
) -> None:
    async with env.factory() as s:
        media = await s.get(Media, env.media_id)
        assert media is not None
        media.titles.append(MediaTitle(kind=TitleKind.ENGLISH, title="Severance (EN)"))
        if language is not None:
            s.add(UserPreference(user_id=env.user_id, key="title_language", value=language))
        await s.commit()
    await env.add_instance()
    await env.rule(search=False)
    await env.publish()
    (request,) = env.hooks.requests
    body = request.content.decode()
    assert shown in body
    assert ("Severance (EN)" in body) == (language is None)
    # The search action keeps matching on the stored title (it is not shown to anyone).
