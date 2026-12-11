"""iCalendar feed: token lifecycle, access control, RFC 5545 output (parsed back), caching."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from lumtracker.calendar import feed, ical
from lumtracker.models import (
    CalendarFeedToken,
    Media,
    MediaFormat,
    MediaType,
    MediaUnit,
    UnitKind,
    User,
)

Seed = Callable[..., int]


# --- a small RFC 5545 reader: unfold, split, unescape ---------------------------------------


def parse_ics(text: str) -> list[dict[str, str]]:
    """Parse VEVENTs into ``{NAME[;params]: value}`` dicts, asserting basic validity."""
    assert text.endswith("\r\n")
    physical = text[:-2].split("\r\n")
    for line in physical:
        assert len(line.encode()) <= 75, line
    lines: list[str] = []
    for line in physical:
        if line.startswith(" "):
            lines[-1] += line[1:]
        else:
            lines.append(line)
    assert lines[0] == "BEGIN:VCALENDAR" and lines[-1] == "END:VCALENDAR"
    assert "VERSION:2.0" in lines
    assert any(line.startswith("PRODID:") for line in lines)
    events: list[dict[str, str]] = []
    current: dict[str, str] | None = None
    for line in lines:
        if line == "BEGIN:VEVENT":
            assert current is None
            current = {}
        elif line == "END:VEVENT":
            assert current is not None
            events.append(current)
            current = None
        elif current is not None:
            name, _, value = line.partition(":")
            current[name] = value
    assert current is None
    return events


def unescape(value: str) -> str:
    out, i = "", 0
    while i < len(value):
        if value[i] == "\\":
            nxt = value[i + 1]
            out += "\n" if nxt == "n" else nxt
            i += 2
        else:
            out += value[i]
            i += 1
    return out


@pytest.fixture
def seed(auth_client: TestClient) -> Seed:
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    def make(title: str, units: list[tuple[UnitKind, float, datetime | None, int | None]]) -> int:
        async def run() -> int:
            async with factory() as s:
                media = Media(media_type=MediaType.ANIME, format=MediaFormat.TV, title=title)
                media.units = [
                    MediaUnit(kind=k, number=n, released_at=r, duration_minutes=d)
                    for k, n, r, d in units
                ]
                s.add(media)
                await s.commit()
                return media.id

        return int(auth_client.portal.call(run))  # type: ignore[union-attr]

    return make


def enable(c: TestClient) -> dict[str, Any]:
    r = c.post("/api/calendar/feed")
    assert r.status_code == 200, r.text
    return dict(r.json())


def future(days: float, hour: int = 0, minute: int = 0) -> datetime:
    base = datetime.now(UTC).replace(hour=hour, minute=minute, second=0, microsecond=0)
    return base + timedelta(days=days)


EP = UnitKind.EPISODE


# --- token lifecycle -------------------------------------------------------------------------


def test_management_requires_auth(client: TestClient) -> None:
    assert client.get("/api/calendar/feed").status_code == 401
    assert client.post("/api/calendar/feed").status_code == 401
    assert client.delete("/api/calendar/feed").status_code == 401


def test_status_create_rotate_revoke(auth_client: TestClient) -> None:
    assert auth_client.get("/api/calendar/feed").json() == {"enabled": False, "created_at": None}
    first = enable(auth_client)
    assert first["enabled"] is True
    assert first["token"].startswith("lcal_")
    assert first["path"] == f"/api/calendar.ics?token={first['token']}"
    status = auth_client.get("/api/calendar/feed").json()
    assert status["enabled"] is True and "token" not in status

    second = enable(auth_client)
    assert second["token"] != first["token"]
    anon = TestClient(auth_client.app)
    assert anon.get(first["path"]).status_code == 404  # rotated away
    assert anon.get(second["path"]).status_code == 200

    assert auth_client.delete("/api/calendar/feed").status_code == 204
    assert auth_client.get("/api/calendar/feed").json()["enabled"] is False
    assert anon.get(second["path"]).status_code == 404
    assert auth_client.delete("/api/calendar/feed").status_code == 204  # idempotent


def test_token_stored_hashed_only(auth_client: TestClient) -> None:
    token = enable(auth_client)["token"]
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    async def rows() -> list[str]:
        async with factory() as s:
            return [r.token_hash for r in (await s.execute(select(CalendarFeedToken))).scalars()]

    hashes = auth_client.portal.call(rows)  # type: ignore[union-attr]
    assert len(hashes) == 1 and token not in hashes[0] and len(hashes[0]) == 64


def test_failures_are_identical(auth_client: TestClient) -> None:
    enable(auth_client)
    anon = TestClient(auth_client.app)
    responses = [
        anon.get("/api/calendar.ics"),
        anon.get("/api/calendar.ics?token="),
        anon.get("/api/calendar.ics?token=lcal_nope"),
    ]
    assert {r.status_code for r in responses} == {404}
    assert len({r.json()["error"]["message"] for r in responses}) == 1
    assert "token" not in responses[0].text.lower()


def test_session_cookie_or_api_key_is_not_a_feed_credential(auth_client: TestClient) -> None:
    assert auth_client.get("/api/calendar.ics").status_code == 404  # logged in, still no token


def test_deactivated_user_feed_stops(auth_client: TestClient) -> None:
    path = enable(auth_client)["path"]
    factory: Any = auth_client.app.state.session_factory  # type: ignore[attr-defined]

    async def deactivate() -> None:
        async with factory() as s:
            for u in (await s.execute(select(User))).scalars():
                u.is_active = False
            await s.commit()

    auth_client.portal.call(deactivate)  # type: ignore[union-attr]
    assert TestClient(auth_client.app).get(path).status_code == 404


# --- feed content ----------------------------------------------------------------------------


def test_feed_events_parse(auth_client: TestClient, seed: Seed) -> None:
    timed = future(3, 14, 30)
    mid = seed(
        "Frieren, Beyond; Journey's End",
        [
            (EP, 5, timed, 24),
            (EP, 6, future(10), None),  # midnight UTC: date-only
            (EP, 7, future(400), None),  # beyond the window
            (EP, 8, future(-60), None),  # long past
            (EP, 9, None, None),  # undated
        ],
    )
    seed("Untracked", [(EP, 1, future(2, 9), None)])
    assert auth_client.post("/api/library", json={"media_id": mid}).status_code == 201

    path = enable(auth_client)["path"]
    anon = TestClient(auth_client.app)
    r = anon.get(path)
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    events = parse_ics(r.text)
    assert len(events) == 2

    first, second = events
    assert unescape(first["SUMMARY"]) == "Frieren, Beyond; Journey's End: Episode 5"
    assert first["DTSTART"] == timed.strftime("%Y%m%dT%H%M%SZ")
    assert first["DTEND"] == (timed + timedelta(minutes=24)).strftime("%Y%m%dT%H%M%SZ")
    assert first["DTSTAMP"].endswith("Z")
    assert first["UID"].endswith("@lumtracker")
    assert "Frieren" in unescape(first["DESCRIPTION"])

    day = future(10).date()
    assert second["DTSTART;VALUE=DATE"] == day.strftime("%Y%m%d")
    assert second["DTEND;VALUE=DATE"] == (day + timedelta(days=1)).strftime("%Y%m%d")
    assert first["UID"] != second["UID"]

    again = parse_ics(anon.get(path).text)
    assert [e["UID"] for e in again] == [e["UID"] for e in events]  # stable UIDs


def test_empty_feed_is_valid(auth_client: TestClient) -> None:
    r = TestClient(auth_client.app).get(enable(auth_client)["path"])
    assert r.status_code == 200 and parse_ics(r.text) == []


def test_movie_summary_and_season_prefix() -> None:
    assert feed._summary("Dune", UnitKind.MOVIE, 0, 1) == "Dune"
    assert feed._summary("Show", UnitKind.EPISODE, 2, 3.5) == "Show: S2 Episode 3.5"
    assert feed._summary("Manga", UnitKind.CHAPTER, 0, 12) == "Manga: Chapter 12"


def test_caching_headers_and_etag(auth_client: TestClient, seed: Seed) -> None:
    mid = seed("Show", [(EP, 1, future(2, 10), None)])
    auth_client.post("/api/library", json={"media_id": mid})
    path = enable(auth_client)["path"]
    anon = TestClient(auth_client.app)
    r = anon.get(path)
    etag = r.headers["etag"]
    assert r.headers["cache-control"] == "private, max-age=900"
    assert r.headers["referrer-policy"] == "no-referrer"

    hit = anon.get(path, headers={"If-None-Match": etag})
    assert hit.status_code == 304 and hit.content == b"" and hit.headers["etag"] == etag
    weak = anon.get(path, headers={"If-None-Match": f'"zzz", W/{etag}'})
    assert weak.status_code == 304
    miss = anon.get(path, headers={"If-None-Match": '"other"'})
    assert miss.status_code == 200


def test_token_not_logged(auth_client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    path = enable(auth_client)["path"]
    token = path.split("=", 1)[1]
    with caplog.at_level("DEBUG"):
        TestClient(auth_client.app).get(path)
        TestClient(auth_client.app).get("/api/calendar.ics?token=lcal_bad")
    assert token not in caplog.text and "lcal_bad" not in caplog.text


# --- ical writer -----------------------------------------------------------------------------


def test_escape_text() -> None:
    assert ical.escape_text("a,b;c\\d\r\ne\nf") == "a\\,b\\;c\\\\d\\ne\\nf"


def test_fold_respects_octets_and_characters() -> None:
    line = "SUMMARY:" + "é" * 100 + "x" * 10
    folded = ical.fold(line)
    parts = folded.split("\r\n")
    assert all(len(p.encode()) <= 75 for p in parts)
    assert all(p.startswith(" ") for p in parts[1:])
    assert "".join([parts[0], *(p[1:] for p in parts[1:])]) == line
    assert ical.fold("short") == "short"


def test_long_unicode_summary_roundtrip(auth_client: TestClient, seed: Seed) -> None:
    title = "葬送のフリーレン " * 12
    mid = seed(title, [(EP, 1, future(2, 10), None)])
    auth_client.post("/api/library", json={"media_id": mid})
    r = TestClient(auth_client.app).get(enable(auth_client)["path"])
    (event,) = parse_ics(r.text)
    assert unescape(event["SUMMARY"]) == f"{title}: Episode 1"


def test_event_with_url_and_naive_stamp() -> None:
    out = ical.render_calendar(
        [
            ical.Event(
                uid="x@y",
                start=datetime(2030, 1, 1, 12, 0, tzinfo=UTC),
                summary="S",
                description="",
                stamp=datetime(2029, 1, 1),
                url="https://example.test/",
            )
        ],
        name="N",
    )
    assert "URL:https://example.test/" in out
    assert "DTSTAMP:20290101T000000Z" in out
    assert "DESCRIPTION" not in out
    assert "X-WR-CALDESC" not in out
