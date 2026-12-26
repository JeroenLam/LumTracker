"""Query-count and transport regressions: listings must not issue a query per row.

A SQLAlchemy ``before_cursor_execute`` listener counts the statements one request runs. Each
listing is measured with few and with many groups/franchises and must cost the same number
of statements, under a fixed bound, so an N+1 shows up as a failure.
"""

from __future__ import annotations

import gzip
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta
from typing import Any

from fastapi.testclient import TestClient
from sqlalchemy import event

from lumtracker.models import (
    LibraryEntry,
    LibraryGroup,
    LibraryGroupMember,
    LibraryStatus,
    Media,
    MediaFormat,
    MediaRelation,
    MediaType,
    MediaUnit,
    RelationType,
    UnitKind,
)

#: Hard ceiling for any single listing request (the profiled N+1 ran 250-320).
MAX_STATEMENTS = 60


@contextmanager
def counted(c: TestClient) -> Iterator[list[str]]:
    engine = c.app.state.engine.sync_engine  # type: ignore[attr-defined]
    statements: list[str] = []

    def on_execute(*args: Any) -> None:
        statements.append(args[2])

    event.listen(engine, "before_cursor_execute", on_execute)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", on_execute)


def statements_for(c: TestClient, path: str) -> int:
    with counted(c) as seen:
        r = c.get(path)
    assert r.status_code == 200, r.text
    return len(seen)


def populate(
    c: TestClient, *, groups: int, size: int = 3, franchises: bool = False, first: int = 0
) -> None:
    """``groups`` groups of ``size`` current entries each (with units), one franchise per group."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> None:
        async with factory() as s:
            for g in range(first, first + groups):
                group = LibraryGroup(user_id=1, name=f"Group {g:03d}")
                s.add(group)
                await s.flush()
                medias: list[Media] = []
                for i in range(size):
                    media = Media(
                        media_type=MediaType.ANIME,
                        title=f"Show {g:03d}-{i}",
                        format=MediaFormat.TV,
                        unit_count=4,
                        start_date=date(2000 + i, 1, 1),
                    )
                    s.add(media)
                    medias.append(media)
                await s.flush()
                for i, media in enumerate(medias):
                    for n in range(1, 5):
                        s.add(
                            MediaUnit(
                                media_id=media.id,
                                kind=UnitKind.EPISODE,
                                season_number=1,
                                number=n,
                                released_at=datetime(2001, 1, n, tzinfo=UTC) - timedelta(days=1),
                            )
                        )
                    entry = LibraryEntry(
                        user_id=1, media_id=media.id, status=LibraryStatus.CURRENT, progress=i
                    )
                    s.add(entry)
                    await s.flush()
                    if not franchises:
                        s.add(LibraryGroupMember(group_id=group.id, entry_id=entry.id, position=i))
                    if i:
                        s.add(
                            MediaRelation(
                                source_id=medias[i - 1].id,
                                target_id=media.id,
                                relation_type=RelationType.SEQUEL,
                            )
                        )
            await s.commit()

    c.portal.call(run)  # type: ignore[union-attr]


def test_grouped_library_query_count_is_flat(auth_client: TestClient) -> None:
    path = "/api/groups/library?limit=50&status=current"
    populate(auth_client, groups=3)
    few = statements_for(auth_client, path)
    populate(auth_client, groups=12, first=3)
    many = statements_for(auth_client, path)
    assert auth_client.get(path).json()["total"] == 15
    assert many == few
    assert many <= MAX_STATEMENTS


def test_groups_list_query_count_is_flat(auth_client: TestClient) -> None:
    populate(auth_client, groups=3)
    few = statements_for(auth_client, "/api/groups")
    populate(auth_client, groups=12, first=3)
    assert statements_for(auth_client, "/api/groups") == few
    assert few <= MAX_STATEMENTS


def test_franchise_listing_query_count_is_flat(auth_client: TestClient) -> None:
    path = "/api/library/franchises?limit=50"
    populate(auth_client, groups=3, franchises=True)
    few = statements_for(auth_client, path)
    populate(auth_client, groups=12, franchises=True, first=3)
    many = statements_for(auth_client, path)
    assert auth_client.get(path).json()["total"] == 15
    assert many == few
    assert many <= MAX_STATEMENTS


def test_plain_library_and_home_query_count_is_flat(auth_client: TestClient) -> None:
    paths = [
        "/api/library?limit=50&status=current",
        "/api/library/stats",
        "/api/home",
        "/api/stats",
        "/api/stats?type=anime&year=2001",
        "/api/library?limit=50&module=watch",
        "/api/library/stats?module=read&type=manga",
        "/api/home?module=watch",
        "/api/stats?module=watch",
        "/api/library?module=games",
    ]
    populate(auth_client, groups=3)
    few = [statements_for(auth_client, p) for p in paths]
    populate(auth_client, groups=12, first=3)
    many = [statements_for(auth_client, p) for p in paths]
    assert many == few
    assert max(many) <= MAX_STATEMENTS


# --- compression -------------------------------------------------------------------------


def test_large_json_is_gzipped_and_small_is_not(auth_client: TestClient) -> None:
    populate(auth_client, groups=4)
    big = auth_client.get("/api/library?limit=50", headers={"Accept-Encoding": "gzip"})
    assert big.headers["content-encoding"] == "gzip"
    assert "accept-encoding" in big.headers["vary"].lower()
    plain = auth_client.get("/api/library?limit=50", headers={"Accept-Encoding": "identity"})
    assert "content-encoding" not in plain.headers
    assert big.json() == plain.json()  # httpx transparently decodes
    assert len(plain.content) > 1024
    assert json.loads(gzip.decompress(gzip.compress(plain.content))) == plain.json()

    small = auth_client.get("/api/auth/me", headers={"Accept-Encoding": "gzip"})
    assert small.status_code == 200
    assert "content-encoding" not in small.headers


def test_security_and_request_id_headers_survive_compression(auth_client: TestClient) -> None:
    populate(auth_client, groups=4)
    r = auth_client.get("/api/library?limit=50", headers={"Accept-Encoding": "gzip"})
    assert r.headers["content-encoding"] == "gzip"
    assert r.headers["x-request-id"]


def test_ical_feed_is_served_intact_with_gzip(auth_client: TestClient) -> None:
    path = auth_client.post("/api/calendar/feed").json()["path"]
    r = TestClient(auth_client.app).get(path, headers={"Accept-Encoding": "gzip"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/calendar")
    assert r.text.startswith("BEGIN:VCALENDAR")


# --- games ---------------------------------------------------------------------------------


def populate_games(c: TestClient, *, games: int, first: int = 0) -> None:
    """``games`` games, each with two plays of three players (me included)."""
    if first == 0:
        c.get("/api/games/players")  # creates the "me" player
    players = c.get("/api/games/players").json()["items"]
    ids = [p["id"] for p in players if p["is_me"]]
    for n in range(2):
        ids.append(c.post("/api/games/players", json={"name": f"P{first}-{n}"}).json()["id"])
    for g in range(first, first + games):
        gid = c.post("/api/games", json={"name": f"Game {g:03d}"}).json()["id"]
        for d in range(2):
            r = c.post(
                "/api/games/plays",
                json={
                    "game_id": gid,
                    "played_at": f"2026-11-{d + 1:02d}T20:00:00Z",
                    "results": [{"player_id": i, "score": i} for i in ids],
                },
            )
            assert r.status_code == 201, r.text


def test_games_listings_query_count_is_flat(auth_client: TestClient) -> None:
    paths = [
        "/api/games?limit=50",
        "/api/games?limit=50&sort=plays",
        "/api/games?limit=50&sort=last_played&q=game",
        "/api/games/players",
        "/api/games/plays?limit=50",
        "/api/games/1/plays?limit=50",
        "/api/games/stats/overall",
    ]
    populate_games(auth_client, games=3)
    few = [statements_for(auth_client, p) for p in paths]
    populate_games(auth_client, games=12, first=3)
    many = [statements_for(auth_client, p) for p in paths]
    assert auth_client.get("/api/games?limit=50").json()["total"] == 15
    assert many == few
    assert max(many) <= MAX_STATEMENTS
