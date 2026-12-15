"""Books as a media type: page progress, always fully released, stats, backup (issue #71)."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path
from typing import Any

import pytest
from alembic import command
from fastapi.testclient import TestClient

from lumtracker.db import alembic_config, create_engine, create_session_factory, run_migrations
from lumtracker.library.released import compute_units_out, units_out_for
from lumtracker.models import (
    Creator,
    CreatorKind,
    CreditRole,
    ExternalId,
    Media,
    MediaCredit,
    MediaFormat,
    MediaType,
    ReleaseStatus,
    UnitKind,
)
from portability_fakes import seed_media


def seed_book(
    c: TestClient,
    *,
    pages: int | None = 480,
    status: ReleaseStatus | None = None,
    credits: bool = True,
) -> int:
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> int:
        async with factory() as s:
            media = Media(
                media_type=MediaType.BOOK,
                format=MediaFormat.NOVEL,
                title="Dune",
                subtitle="Book One",
                publisher="Chilton Books",
                language="en",
                edition="1st ed., hardcover",
                start_date=date(1965, 8, 1),
                unit_count=pages,
                release_status=status or ReleaseStatus.FINISHED,
            )
            media.external_ids = (
                []
                if not credits
                else [
                    ExternalId(
                        media_type=MediaType.BOOK, provider="isbn13", external_id="9780441172719"
                    ),
                    ExternalId(
                        media_type=MediaType.BOOK, provider="isbn10", external_id="0441172717"
                    ),
                ]
            )
            herbert = Creator(kind=CreatorKind.PERSON, name="Frank Herbert")
            media.credits = (
                []
                if not credits
                else [
                    MediaCredit(creator=herbert, role=CreditRole.AUTHOR, is_main=True),
                    MediaCredit(
                        creator=Creator(kind=CreatorKind.PERSON, name="A Translator"),
                        role=CreditRole.TRANSLATOR,
                    ),
                    MediaCredit(
                        creator=Creator(kind=CreatorKind.PERSON, name="An Illustrator"),
                        role=CreditRole.ILLUSTRATOR,
                    ),
                ]
            )
            s.add(media)
            await s.commit()
            return media.id

    return int(c.portal.call(run))  # type: ignore[union-attr]


def test_enum_members_are_plain_strings() -> None:
    assert MediaType.BOOK.value == "book" and UnitKind.PAGE.value == "page"


def test_compute_units_out_of_a_book_is_the_page_count() -> None:
    # The pure helper has no media type; for rows-less media it is the announced count.
    assert compute_units_out(ReleaseStatus.RELEASING, 480, None) == 480


async def test_units_out_is_always_the_page_count(tmp_path: Path) -> None:
    url = f"sqlite+aiosqlite:///{tmp_path / 'b.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            books = [
                Media(media_type=MediaType.BOOK, title=f"B{i}", unit_count=300, release_status=st)
                for i, st in enumerate(ReleaseStatus)
            ]
            unknown = Media(media_type=MediaType.BOOK, title="?", unit_count=None)
            s.add_all([*books, unknown])
            await s.commit()
            outs = await units_out_for(s, [*books, unknown])
            assert [outs[b.id] for b in books] == [300] * len(books)
            assert outs[unknown.id] is None
    finally:
        await engine.dispose()


def test_media_detail_exposes_book_fields(auth_client: TestClient) -> None:
    mid = seed_book(auth_client)
    body = auth_client.get(f"/api/media/{mid}").json()
    assert body["media_type"] == "book" and body["unit_count"] == 480
    assert body["subtitle"] == "Book One" and body["publisher"] == "Chilton Books"
    assert body["language"] == "en" and body["edition"] == "1st ed., hardcover"
    assert body["start_date"] == "1965-08-01"
    assert {(i["provider"], i["external_id"]) for i in body["external_ids"]} == {
        ("isbn13", "9780441172719"),
        ("isbn10", "0441172717"),
    }
    assert {(c["name"], c["role"]) for c in body["credits"]} == {
        ("Frank Herbert", "author"),
        ("A Translator", "translator"),
        ("An Illustrator", "illustrator"),
    }
    assert body["latest_chapter"] is None and body["units"] == []


def test_page_progress_through_the_library_api(auth_client: TestClient) -> None:
    mid = seed_book(auth_client)
    c = auth_client
    entry = c.post("/api/library", json={"media_id": mid}).json()
    assert entry["status"] == "planning" and entry["progress"] == 0
    eid = entry["id"]

    r = c.patch(f"/api/library/{eid}", json={"progress": 212}).json()
    assert r["status"] == "current" and r["progress"] == 212 and r["started_on"]
    assert r["media"]["media_type"] == "book"

    done = c.patch(f"/api/library/{eid}", json={"progress": 480}).json()
    assert done["status"] == "completed" and done["completed_on"]

    # Marking it completed from the start fills the page counter to the page count.
    other = seed_book(auth_client, credits=False)
    again = c.post("/api/library", json={"media_id": other, "status": "completed"}).json()
    assert again["progress"] == 480 and again["started_on"] and again["completed_on"]

    c.patch(f"/api/library/{eid}", json={"status": "repeating", "repeat_count": 1, "score": 90})
    got = c.get(f"/api/library/{eid}").json()
    assert got["repeat_count"] == 1 and got["score"] == 90


def test_book_without_page_count_keeps_a_free_counter(auth_client: TestClient) -> None:
    mid = seed_book(auth_client, pages=None)
    eid = auth_client.post("/api/library", json={"media_id": mid}).json()["id"]
    r = auth_client.patch(f"/api/library/{eid}", json={"progress": 50}).json()
    assert r["status"] == "current" and r["progress"] == 50


def test_book_stats_count_pages(auth_client: TestClient) -> None:
    mid = seed_book(auth_client)
    eid = auth_client.post(
        "/api/library", json={"media_id": mid, "status": "completed", "score": 80}
    ).json()["id"]
    assert eid
    body = auth_client.get("/api/stats").json()
    assert body["totals"]["pages_read"] == 480
    assert body["totals"]["chapters_read"] == 0 and body["totals"]["episodes_watched"] == 0
    assert body["totals"]["minutes_watched"] == 0
    book = next(c for c in body["categories"] if c["media_type"] == "book")
    assert book["entries"] == 1 and book["units"] == 480
    assert auth_client.get("/api/stats?type=book").json()["totals"]["pages_read"] == 480
    assert auth_client.get("/api/library/stats").json()["by_type"]["book"] == 1


def test_book_in_library_list_and_filter(auth_client: TestClient) -> None:
    mid = seed_book(auth_client)
    auth_client.post("/api/library", json={"media_id": mid, "status": "current", "progress": 10})
    items = auth_client.get("/api/library", params={"media_type": "book"}).json()["items"]
    assert [i["media"]["media_type"] for i in items] == ["book"]
    assert items[0]["media"]["unit_count"] == 480 and items[0]["progress"] == 10


def test_book_backup_round_trip(auth_client: TestClient) -> None:
    from sqlalchemy import delete

    from lumtracker.models import LibraryEntry, UnitProgress

    c = auth_client
    book = seed_media(
        c, "Dune", {"isbn13": "9780441172719"}, media_type=MediaType.BOOK, unit_count=480
    )
    e = c.post(
        "/api/library",
        json={"media_id": book, "status": "current", "progress": 212, "score": 85, "notes": "n"},
    ).json()
    assert e["progress"] == 212
    before = c.get("/api/export").json()
    assert before["entries"][0]["media"]["media_type"] == "book"
    assert before["entries"][0]["progress"] == 212 and before["entries"][0]["completed_units"] == []

    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def wipe() -> None:
        async with factory() as s:
            await s.execute(delete(UnitProgress))
            await s.execute(delete(LibraryEntry))
            await s.commit()

    c.portal.call(wipe)  # type: ignore[union-attr]
    r = c.post(
        "/api/import/backup",
        files={"file": ("b.json", json.dumps(before).encode(), "application/json")},
        data={"source": "backup"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 1 and r.json()["problems"] == []
    assert c.get("/api/export").json()["entries"] == before["entries"]


def test_book_in_every_ui_query(auth_client: TestClient) -> None:
    """Endpoints that group by type or unit kind must not choke on a book entry."""
    mid = seed_book(auth_client)
    auth_client.post("/api/library", json={"media_id": mid, "status": "current", "progress": 5})
    for url in ("/api/home", "/api/library/stats", "/api/stats"):
        assert auth_client.get(url).status_code == 200, url


def test_migration_adds_book_columns_to_a_populated_database(tmp_path: Path) -> None:
    import asyncio
    import sqlite3
    from contextlib import closing

    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0017")
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into media (media_type, title, release_status, is_adult, created_at, "
            "updated_at) values ('manga','Old','finished',0,'2026-01-01','2026-01-01')"
        )
        con.commit()
    asyncio.run(run_migrations(url))
    with closing(sqlite3.connect(db)) as con:
        assert con.execute(
            "select title, subtitle, publisher, language, edition from media"
        ).fetchall() == [("Old", None, None, None, None)]
        con.execute(
            "insert into media (media_type, title, release_status, is_adult, created_at, "
            "updated_at, subtitle) values ('book','B','finished',0,'2026-01-01','2026-01-01','s')"
        )
    command.downgrade(alembic_config(url), "0017")


@pytest.mark.parametrize("path", ["/api/modules"])
def test_read_module_lists_books(auth_client: TestClient, path: str) -> None:
    read = next(m for m in auth_client.get(path).json() if m["id"] == "read")
    assert read["media_types"] == ["manga", "book"]


def test_library_cards_carry_book_authors_and_publisher(auth_client: TestClient) -> None:
    """The Read library shows authors and the publisher on a book card (issue #75)."""
    mid = seed_book(auth_client)
    auth_client.post("/api/library", json={"media_id": mid})
    items = auth_client.get("/api/library", params={"module": "read"}).json()["items"]
    media = items[0]["media"]
    # Only the author credits count; the translator and illustrator are not listed.
    assert media["authors"] == ["Frank Herbert"]
    assert media["publisher"] == "Chilton Books"
    assert media["year"] == 1965
