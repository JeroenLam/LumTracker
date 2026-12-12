"""Notification channels: filtering, templating, wire formats, failures and admin API."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr, ValidationError

from conftest import PASSWORD
from lumtracker.config import AuthSettings, NotificationChannel, NotificationSettings, Settings
from lumtracker.main import create_app
from lumtracker.models import MediaType, UnitKind
from lumtracker.notifications.service import (
    NotificationError,
    NotificationService,
    build_request,
    format_numbers,
    render,
    template_values,
    wants,
)
from lumtracker.scheduler.events import EventBus, NewUnitAvailable

URL = "https://hooks.example.com/secret-token-123"


def event(
    kind: UnitKind = UnitKind.EPISODE,
    numbers: tuple[float, ...] = (5.0,),
    media_type: MediaType = MediaType.ANIME,
) -> NewUnitAvailable:
    return NewUnitAvailable(
        media_id=7,
        media_type=media_type,
        title="Frieren",
        kind=kind,
        unit_ids=tuple(range(len(numbers))),
        numbers=numbers,
        detected_at=datetime(2026, 1, 1, tzinfo=UTC),
    )


def channel(**kw: Any) -> NotificationChannel:
    return NotificationChannel(name=kw.pop("name", "main"), url=SecretStr(URL), **kw)


class Recorder:
    """An httpx transport that records requests and answers with a scripted status."""

    def __init__(self, status: int = 200, error: Exception | None = None) -> None:
        self.requests: list[httpx.Request] = []
        self.status = status
        self.error = error

    def transport(self) -> httpx.MockTransport:
        def handler(request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            if self.error:
                raise self.error
            return httpx.Response(self.status)

        return httpx.MockTransport(handler)


def service(*channels: NotificationChannel, rec: Recorder | None = None) -> NotificationService:
    rec = rec or Recorder()
    return NotificationService(
        NotificationSettings(channels=list(channels)), transport=rec.transport()
    )


# --- formatting -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("numbers", "expected"),
    [
        ((), ""),
        ((5.0,), "5"),
        ((5.0, 6.0), "5, 6"),
        ((1.0, 2.0, 3.0), "1-3"),
        ((3.0, 1.0, 2.0), "1-3"),
        ((1.0, 4.0, 7.0), "1, 4, 7"),
        ((12.5,), "12.5"),
    ],
)
def test_format_numbers(numbers: tuple[float, ...], expected: str) -> None:
    assert format_numbers(numbers) == expected


def test_labels_include_the_season_when_there_is_one() -> None:
    import dataclasses

    plain = event(numbers=(5.0, 6.0, 7.0))
    assert render("$labels", plain) == "5-7"  # no season info: same as $numbers
    seasonal = dataclasses.replace(plain, season_numbers=(2, 2, 2))
    assert render("$labels", seasonal) == "S2E5-7"
    assert render("$numbers", seasonal) == "5-7"  # unchanged
    mixed = dataclasses.replace(event(numbers=(8.0, 1.0, 2.0)), season_numbers=(1, 2, 2))
    assert render("$labels", mixed) == "S1E8, S2E1-2"
    flat = dataclasses.replace(plain, season_numbers=(0, 0, 0))
    assert render("$labels", flat) == "5-7"
    assert build_request(channel(), seasonal, "T", "M")["json"]["unit_seasons"] == [2, 2, 2]


def test_templates_substitute_and_tolerate_unknowns() -> None:
    e = event(numbers=(5.0, 6.0, 7.0))
    assert render("$title: $kinds $numbers ($count)", e) == "Frieren: episodes 5-7 (3)"
    assert render("New $kind $first", event()) == "New episode 5"
    assert render("$title $nonsense $$", e) == "Frieren $nonsense $"
    assert template_values(event(media_type=MediaType.MANGA))["media_type"] == "manga"
    assert template_values(e)["last"] == "7"


# --- filtering ------------------------------------------------------------------------


def test_default_channel_wants_episodes_and_chapters_only() -> None:
    c = channel()
    assert wants(c, event(UnitKind.EPISODE)) and wants(c, event(UnitKind.CHAPTER))
    assert not wants(c, event(UnitKind.VOLUME)) and not wants(c, event(UnitKind.MOVIE))


def test_filters_by_event_media_type_and_enabled() -> None:
    assert wants(channel(events=["new_volume"]), event(UnitKind.VOLUME))
    assert not wants(channel(events=["new_volume"]), event(UnitKind.EPISODE))
    anime_only = channel(media_types=["anime"])
    assert wants(anime_only, event()) and not wants(
        anime_only, event(UnitKind.CHAPTER, media_type=MediaType.MANGA)
    )
    assert not wants(channel(enabled=False), event())


# --- wire formats ---------------------------------------------------------------------


def test_webhook_payload() -> None:
    req = build_request(channel(), event(numbers=(5.0, 6.0)), "T", "M")
    assert req["url"] == URL
    assert req["json"] == {
        "event": "new_episode",
        "title": "T",
        "message": "M",
        "media": {"id": 7, "type": "anime", "title": "Frieren"},
        "unit_kind": "episode",
        "unit_numbers": [5.0, 6.0],
        "unit_seasons": [],
        "detected_at": "2026-01-01T00:00:00+00:00",
    }


def test_discord_payload_is_truncated() -> None:
    req = build_request(channel(type="discord"), event(), "Title", "x" * 5000)
    assert req["json"]["content"].startswith("**Title**\n") and len(req["json"]["content"]) == 2000


def test_ntfy_headers_with_and_without_token() -> None:
    plain = build_request(channel(type="ntfy"), event(), "Fríeren", "msg")
    assert plain["content"] == b"msg" and plain["headers"] == {"Title": "Fr?eren"}
    authed = build_request(channel(type="ntfy", token=SecretStr("tk")), event(), "T", "m")
    assert authed["headers"]["Authorization"] == "Bearer tk"


# --- delivery -------------------------------------------------------------------------


async def test_handle_sends_only_to_matching_channels() -> None:
    rec = Recorder()
    svc = service(
        channel(name="a"),
        channel(name="b", events=["new_volume"]),
        channel(name="c", enabled=False),
        rec=rec,
    )
    await svc.handle(event())
    assert len(rec.requests) == 1
    body = json.loads(rec.requests[0].content)
    assert body["title"] == "Frieren" and body["message"] == "New episode: 5"
    assert svc.status("a").sent == 1 and svc.status("a").last_success_at is not None
    assert svc.status("b").sent == 0 and svc.status("b").last_attempt_at is None


@pytest.mark.parametrize(
    ("rec", "message"),
    [
        (Recorder(status=500), "HTTP 500"),
        (Recorder(status=404), "HTTP 404"),
        (Recorder(error=httpx.ConnectError("boom")), "ConnectError"),
        (Recorder(error=httpx.ReadTimeout("slow")), "ReadTimeout"),
    ],
)
async def test_failures_are_recorded_and_never_raised_by_handle(
    rec: Recorder, message: str, caplog: pytest.LogCaptureFixture
) -> None:
    svc = service(channel(), rec=rec)
    await svc.handle(event())  # does not raise
    status = svc.status("main")
    assert status.last_error == message and status.failed == 1 and status.sent == 0
    assert "secret-token-123" not in caplog.text  # the URL (a secret) is never logged
    with pytest.raises(NotificationError, match=message):
        await svc.send(svc.channels[0], event())


async def test_one_failing_channel_does_not_block_the_others() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(500 if request.url.host == "bad.example.com" else 200)

    bad = NotificationChannel(name="bad", url=SecretStr("https://bad.example.com/x"))
    svc = NotificationService(
        NotificationSettings(channels=[bad, channel(name="good")]),
        transport=httpx.MockTransport(handler),
    )
    await svc.handle(event())
    assert calls == ["bad.example.com", "hooks.example.com"]
    assert svc.status("bad").failed == 1 and svc.status("good").sent == 1


async def test_success_clears_previous_error() -> None:
    rec = Recorder(status=500)
    svc = service(channel(), rec=rec)
    await svc.handle(event())
    rec.status = 200
    await svc.handle(event())
    assert svc.status("main").last_error is None and svc.status("main").sent == 1


async def test_attach_receives_bus_events_until_detached() -> None:
    rec = Recorder()
    svc = service(channel(), rec=rec)
    bus = EventBus()
    svc.attach(bus)
    await bus.publish(event())
    svc.detach()
    svc.detach()  # idempotent
    await bus.publish(event())
    assert len(rec.requests) == 1


async def test_send_test_ignores_filters_and_enabled() -> None:
    rec = Recorder()
    svc = service(channel(enabled=False, events=["new_volume"]), rec=rec)
    await svc.send_test(svc.channels[0])
    assert json.loads(rec.requests[0].content)["title"] == "LumTracker test"
    only_manga = service(channel(media_types=["manga"]), rec=Recorder())
    await only_manga.send_test(only_manga.channels[0])


# --- settings -------------------------------------------------------------------------


def test_channel_names_must_be_unique_and_safe() -> None:
    with pytest.raises(ValidationError, match="unique"):
        NotificationSettings(channels=[channel(), channel()])
    for bad in ("", "has space", "x" * 65, "a/b"):
        with pytest.raises(ValidationError):
            channel(name=bad)
    with pytest.raises(ValidationError):
        channel(type="carrier-pigeon")
    with pytest.raises(ValidationError):
        channel(events=["new_everything"])
    with pytest.raises(ValidationError, match="unknown media type"):
        channel(media_types=["podcast"])


def test_secrets_do_not_leak_through_repr() -> None:
    c = channel(token=SecretStr("tok-123"))
    assert "secret-token-123" not in repr(c) and "tok-123" not in repr(c)


def test_channels_load_from_toml(tmp_path: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    (tmp_path / "config.toml").write_text(
        '[[notifications.channels]]\nname = "phone"\ntype = "ntfy"\n'
        'url = "https://ntfy.example.com/lum"\nmedia_types = ["anime"]\n'
    )
    settings = Settings(data_dir=tmp_path)
    (c,) = settings.notifications.channels
    assert c.name == "phone" and c.type == "ntfy" and c.media_types == ["anime"]


# --- admin API ------------------------------------------------------------------------


@pytest.fixture
def api(tmp_path: Any) -> Any:
    rec = Recorder()
    settings = Settings(
        auth=AuthSettings(),
        notifications=NotificationSettings(channels=[channel(name="main")]),
    )
    app = create_app(settings)
    with TestClient(app) as c:
        app.state.notifications.detach()  # the real one would make network calls
        app.state.notifications = NotificationService(
            settings.notifications, transport=rec.transport()
        )
        c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        yield c, rec


def test_channels_listing_hides_the_secret_url(api: Any) -> None:
    c, _ = api
    r = c.get("/api/notifications/channels")
    assert r.status_code == 200
    (ch,) = r.json()
    assert ch["name"] == "main" and ch["host"] == "hooks.example.com"
    assert "secret-token-123" not in r.text and "url" not in ch
    assert ch["events"] == ["new_episode", "new_chapter"] and ch["sent"] == 0


def test_test_send_and_failure_mapping(api: Any) -> None:
    c, rec = api
    assert c.post("/api/notifications/channels/main/test").json() == {"ok": True}
    assert len(rec.requests) == 1
    rec.status = 500
    r = c.post("/api/notifications/channels/main/test")
    assert r.status_code == 502 and "HTTP 500" in r.json()["error"]["message"]
    assert "secret-token-123" not in r.text
    assert c.get("/api/notifications/channels").json()[0]["last_error"] == "HTTP 500"
    assert c.post("/api/notifications/channels/nope/test").status_code == 404


def test_notification_endpoints_are_admin_only(api: Any) -> None:
    c, _ = api
    c.post("/api/users", json={"username": "bob", "password": PASSWORD})
    with TestClient(c.app) as bob:
        bob.post("/api/auth/login", json={"username": "bob", "password": PASSWORD})
        assert bob.get("/api/notifications/channels").status_code == 403
        assert bob.post("/api/notifications/channels/main/test").status_code == 403
    with TestClient(c.app) as anon:
        assert anon.get("/api/notifications/channels").status_code == 401


def test_new_unit_events_reach_the_app_service(api: Any) -> None:
    c, rec = api
    svc = c.app.state.notifications
    svc.attach(c.app.state.events)
    c.portal.call(c.app.state.events.publish, event(numbers=(1.0, 2.0, 3.0)))
    assert len(rec.requests) == 1
    assert json.loads(rec.requests[0].content)["message"] == "New episodes: 1-3"
