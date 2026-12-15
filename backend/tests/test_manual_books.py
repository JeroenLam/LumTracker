"""Books that no provider knows: manual create, ISBN rules, covers, refresh guard (issue #88).

Provider sources are switched off for every test here, so nothing reaches the network. Covers
are fetched through an ``ImageCache`` with a mock transport and a public-address resolver.
"""

from __future__ import annotations

import asyncio
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any

import httpx
import pytest
from alembic import command
from fastapi.testclient import TestClient

from lumtracker.aggregation.images import ImageCache
from lumtracker.config import Settings
from lumtracker.db import alembic_config, run_migrations
from lumtracker.main import create_app
from lumtracker.models import MediaSource, MediaType
from lumtracker.refresh.service import RefreshScope, select_media_ids

PASSWORD = "correct horse battery staple"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32
COVER = "https://covers.example.org/dune.jpg"
DUNE_13 = "978-0-441-17271-9"
DUNE_10 = "0-441-17271-7"


async def public_resolver(host: str) -> list[str]:
    return ["93.184.216.34"]


@pytest.fixture
def manual_client(monkeypatch: pytest.MonkeyPatch) -> Any:
    """A signed-in client with every metadata provider switched off."""
    for name in ("ANILIST", "JIKAN", "MANGADEX", "MANGAUPDATES", "OPENLIBRARY", "GOOGLEBOOKS"):
        monkeypatch.setenv(f"LUMTRACKER_PROVIDERS__{name}__ENABLED", "false")
    with TestClient(create_app(Settings())) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        yield c


def use_covers(c: TestClient, handler: Any, tmp_path: Path) -> list[httpx.Request]:
    """Route cover downloads through ``handler``; returns the list of requests seen."""
    seen: list[httpx.Request] = []

    def wrapped(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        response: httpx.Response = handler(request)
        return response

    c.app.state.images = ImageCache(  # type: ignore[attr-defined]
        tmp_path / "img",
        transport=httpx.MockTransport(wrapped),
        resolver=public_resolver,
    )
    return seen


def stored_cover_path(c: TestClient, media_id: int) -> str | None:
    """The ``local_path`` of the stored cover (the API only exposes the source URL)."""
    from sqlalchemy import select

    from lumtracker.models import MediaImage

    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> str | None:
        async with factory() as s:
            path: str | None = await s.scalar(
                select(MediaImage.local_path).where(MediaImage.media_id == media_id)
            )
            return path

    return asyncio.run(run())


def full_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "title": "Dune",
        "subtitle": "Book One of the Dune Chronicles",
        "authors": ["Frank Herbert", "Frank Herbert", "  "],
        "publisher": "Chilton Books",
        "year": 1965,
        "language": "EN",
        "edition": "1st ed., hardcover",
        "page_count": 412,
        "description": "Arrakis, the desert planet.",
        "isbn13": DUNE_13,
    }
    body.update(overrides)
    return body


def test_create_with_all_fields(manual_client: TestClient) -> None:
    c = manual_client
    r = c.post("/api/media/manual", json=full_body())
    assert r.status_code == 201, r.text
    created = r.json()
    assert created["media_type"] == "book" and created["warnings"] == []

    detail = c.get(f"/api/media/{created['id']}").json()
    assert detail["media_type"] == "book"
    assert detail["source"] == "manual"
    assert detail["title"] == "Dune" and detail["subtitle"] == "Book One of the Dune Chronicles"
    assert detail["publisher"] == "Chilton Books"
    assert detail["start_date"] == "1965-01-01"
    assert detail["language"] == "en"
    assert detail["edition"] == "1st ed., hardcover"
    assert detail["unit_count"] == 412
    assert detail["description"] == "Arrakis, the desert planet."
    assert detail["release_status"] == "finished"
    assert detail["library_entry_id"] is None
    # Authors are credits; the duplicate and blank names were dropped.
    authors = [x["name"] for x in detail["credits"] if x["role"] == "author"]
    assert authors == ["Frank Herbert"]
    # The ISBN-13 is stored, and the ISBN-10 form derived from it.
    ids = {x["provider"]: x["external_id"] for x in detail["external_ids"]}
    assert ids == {"isbn13": "9780441172719", "isbn10": "0441172717"}


def test_minimal_create_needs_only_a_title(manual_client: TestClient) -> None:
    c = manual_client
    r = c.post("/api/media/manual", json={"title": "  Field Notes  "})
    assert r.status_code == 201, r.text
    detail = c.get(f"/api/media/{r.json()['id']}").json()
    assert detail["title"] == "Field Notes"
    assert detail["source"] == "manual"
    assert detail["external_ids"] == [] and detail["credits"] == []
    assert detail["unit_count"] is None and detail["start_date"] is None
    assert detail["subtitle"] is None and detail["publisher"] is None


def test_isbn10_with_x_is_cleaned_and_derived(manual_client: TestClient) -> None:
    c = manual_client
    r = c.post("/api/media/manual", json={"title": "Almanac", "isbn10": "0-8044-2957-X"})
    assert r.status_code == 201, r.text
    ids = {
        x["provider"]: x["external_id"]
        for x in c.get(f"/api/media/{r.json()['id']}").json()["external_ids"]
    }
    assert ids["isbn10"] == "080442957X"
    assert ids["isbn13"] == "9780804429573"


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"title": "   "}, "title"),
        ({}, "title"),
        ({"title": "X", "page_count": 0}, "page_count"),
        ({"title": "X", "page_count": 2.5}, "page_count"),
        ({"title": "X", "isbn13": "9780441172710"}, "ISBN-13 is not valid"),
        ({"title": "X", "isbn13": "978044117271"}, "ISBN-13 must have 13 digits"),
        ({"title": "X", "isbn10": "0441172718"}, "ISBN-10 is not valid"),
        ({"title": "X", "isbn10": "044117"}, "ISBN-10 must have 10 digits"),
        (
            {"title": "X", "isbn10": "0441172717", "isbn13": "9780804429573"},
            "same edition",
        ),
        ({"title": "X", "cover_url": "ftp://example.org/a.jpg"}, "http or https"),
        ({"title": "X", "cover_url": "javascript:alert(1)"}, "http or https"),
        ({"title": "X", "language": "english!"}, "Language"),
        ({"title": "X", "year": 0}, "year"),
        ({"title": "X", "authors": ["a" * 300]}, "256"),
    ],
)
def test_validation_errors(manual_client: TestClient, body: dict[str, Any], fragment: str) -> None:
    r = manual_client.post("/api/media/manual", json=body)
    assert r.status_code == 422, r.text
    assert fragment in r.text


def test_other_media_types_are_refused_with_a_clear_422(manual_client: TestClient) -> None:
    r = manual_client.post("/api/media/manual", json={"title": "X", "media_type": "manga"})
    assert r.status_code == 422
    assert "only supported for books" in r.text


def test_duplicate_isbn_returns_409_with_the_existing_media(manual_client: TestClient) -> None:
    c = manual_client
    first = c.post("/api/media/manual", json=full_body()).json()["id"]
    # The same edition typed in the other form, and with hyphens.
    by_isbn10 = c.post("/api/media/manual", json={"title": "Dune again", "isbn10": DUNE_10})
    assert by_isbn10.status_code == 409, by_isbn10.text
    assert by_isbn10.json()["error"]["details"]["media_id"] == first
    by_isbn13 = c.post("/api/media/manual", json={"title": "Dune", "isbn13": "9780441172719"})
    assert by_isbn13.status_code == 409
    assert by_isbn13.json()["error"]["details"]["media_id"] == first
    # Nothing was created by the refused requests.
    assert c.get("/api/library/stats").status_code == 200
    assert c.get(f"/api/media/{first + 1}").status_code == 404


def test_cover_is_cached_through_the_image_pipeline(
    manual_client: TestClient, tmp_path: Path
) -> None:
    c = manual_client
    seen = use_covers(c, lambda _r: httpx.Response(200, content=JPEG), tmp_path)
    r = c.post("/api/media/manual", json=full_body(cover_url=COVER))
    assert r.status_code == 201, r.text
    assert r.json()["warnings"] == []
    assert len(seen) == 1 and seen[0].headers["host"] == "covers.example.org"
    cover = next(
        i for i in c.get(f"/api/media/{r.json()['id']}").json()["images"] if i["kind"] == "cover"
    )
    assert cover["url"] == COVER
    assert stored_cover_path(c, r.json()["id"]) is not None


@pytest.mark.parametrize("response", [httpx.Response(404), httpx.Response(200, content=b"<html>")])
def test_failed_cover_download_is_a_warning(
    manual_client: TestClient, tmp_path: Path, response: httpx.Response
) -> None:
    c = manual_client
    use_covers(c, lambda _r: response, tmp_path)
    r = c.post("/api/media/manual", json=full_body(cover_url=COVER))
    assert r.status_code == 201, r.text
    assert len(r.json()["warnings"]) == 1
    assert "cover could not be saved" in r.json()["warnings"][0]
    detail = c.get(f"/api/media/{r.json()['id']}").json()
    assert [i for i in detail["images"] if i["kind"] == "cover"] == []


def test_cover_url_is_kept_when_caching_is_off(manual_client: TestClient) -> None:
    c = manual_client
    c.app.state.images = None  # type: ignore[attr-defined]
    r = c.post("/api/media/manual", json=full_body(cover_url=COVER))
    assert r.status_code == 201, r.text
    assert r.json()["warnings"] == []
    cover = next(
        i for i in c.get(f"/api/media/{r.json()['id']}").json()["images"] if i["kind"] == "cover"
    )
    assert cover["url"] == COVER
    assert stored_cover_path(c, r.json()["id"]) is None


def test_manual_book_is_never_refreshed_from_providers(manual_client: TestClient) -> None:
    c = manual_client
    media_id = c.post("/api/media/manual", json=full_body()).json()["id"]
    before = c.get(f"/api/media/{media_id}").json()

    # The single refresh endpoint answers 409 with a clear message.
    r = c.post(f"/api/media/{media_id}/refresh")
    assert r.status_code == 409
    assert "no provider data" in r.json()["error"]["message"]

    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]
    aggregation: Any = c.app.state.aggregation  # type: ignore[attr-defined]

    async def run() -> tuple[bool, list[int]]:
        async with factory() as s:
            outcome = await aggregation.refresh(s, media_id, force=True)
            ids = await select_media_ids(s, 1, RefreshScope.ALL)
            return outcome.refreshed, ids

    refreshed, bulk_ids = asyncio.run(run())
    assert refreshed is False
    assert media_id not in bulk_ids  # the bulk refresh skips it too
    after = c.get(f"/api/media/{media_id}").json()
    assert after["title"] == before["title"] and after["external_ids"] == before["external_ids"]
    assert after["source"] == MediaSource.MANUAL.value


def test_manual_book_can_be_added_to_the_library_and_track_pages(manual_client: TestClient) -> None:
    c = manual_client
    media_id = c.post("/api/media/manual", json=full_body()).json()["id"]
    entry = c.post(
        "/api/library", json={"media_id": media_id, "status": "current", "progress": 120}
    )
    assert entry.status_code == 201, entry.text
    entry_id = entry.json()["id"]
    assert entry.json()["progress"] == 120
    assert c.get(f"/api/media/{media_id}").json()["library_entry_id"] == entry_id

    moved = c.patch(f"/api/library/{entry_id}", json={"progress": 300})
    assert moved.status_code == 200, moved.text
    assert moved.json()["progress"] == 300

    done = c.patch(f"/api/library/{entry_id}", json={"status": "completed", "progress": 412})
    assert done.status_code == 200, done.text
    assert done.json()["status"] == "completed"

    listed = c.get("/api/library", params={"type": "book"}).json()["items"]
    assert [i["media"]["id"] for i in listed] == [media_id]


def test_finished_manual_book_counts_as_a_book_in_stats(manual_client: TestClient) -> None:
    c = manual_client
    media_id = c.post("/api/media/manual", json=full_body(page_count=300)).json()["id"]
    c.post("/api/library", json={"media_id": media_id, "status": "completed"})
    totals = c.get("/api/stats").json()["totals"]
    assert totals["books_finished"] == 1
    assert totals["pages_read"] == 300


def test_migration_0019_adds_the_source_column(tmp_path: Path) -> None:
    db = tmp_path / "old.db"
    url = f"sqlite+aiosqlite:///{db}"
    command.upgrade(alembic_config(url), "0018")
    with closing(sqlite3.connect(db)) as con:
        con.execute(
            "insert into media (media_type, title, release_status, is_adult, created_at, "
            "updated_at) values ('book','Old','finished',0,'2026-01-01','2026-01-01')"
        )
        con.commit()
    asyncio.run(run_migrations(url))
    with closing(sqlite3.connect(db)) as con:
        assert con.execute("select title, source from media").fetchall() == [("Old", None)]
    command.downgrade(alembic_config(url), "0018")
    with closing(sqlite3.connect(db)) as con:
        cols = [row[1] for row in con.execute("pragma table_info(media)")]
    assert "source" not in cols


def test_manual_books_round_trip_through_a_backup(manual_client: TestClient) -> None:
    """A backup restores hand-made books: by ISBN when they have one, else from their facts."""
    import json

    from sqlalchemy import delete, select

    from lumtracker.models import (
        ExternalId,
        LibraryEntry,
        Media,
        MediaCredit,
        MediaImage,
        MediaTitle,
        UnitProgress,
    )

    c = manual_client
    with_isbn = c.post("/api/media/manual", json=full_body()).json()["id"]
    no_isbn = c.post(
        "/api/media/manual",
        json={"title": "Field Notes", "authors": ["Ada Notes"], "page_count": 90, "year": 2001},
    ).json()["id"]
    c.post("/api/library", json={"media_id": with_isbn, "status": "current", "progress": 200})
    c.post("/api/library", json={"media_id": no_isbn, "status": "planning", "progress": 0})
    before = c.get("/api/export").json()
    assert {e["media"]["source"] for e in before["entries"]} == {"manual"}
    assert all(e["media"]["book"] is not None for e in before["entries"])

    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def wipe() -> None:
        async with factory() as s:
            ids = list(await s.scalars(select(Media.id).where(Media.source == MediaSource.MANUAL)))
            await s.execute(delete(UnitProgress))
            await s.execute(delete(LibraryEntry))
            for table in (ExternalId, MediaCredit, MediaImage, MediaTitle):
                await s.execute(delete(table).where(table.media_id.in_(ids)))
            await s.execute(delete(Media).where(Media.id.in_(ids)))
            await s.commit()

    c.portal.call(wipe)  # type: ignore[union-attr]
    assert c.get("/api/export").json()["entries"] == []

    r = c.post(
        "/api/import/backup",
        files={"file": ("b.json", json.dumps(before).encode(), "application/json")},
        data={"source": "backup"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 2 and r.json()["problems"] == []
    restored = c.get("/api/export").json()["entries"]
    assert sorted((e["media"]["title"], e["progress"]) for e in restored) == [
        ("Dune", 200),
        ("Field Notes", 0),
    ]
    notes = next(e for e in restored if e["media"]["title"] == "Field Notes")
    assert notes["media"]["book"]["authors"] == ["Ada Notes"]
    assert notes["media"]["book"]["page_count"] == 90


def test_mismatch_fixer_links_a_manual_book_to_a_provider_book(manual_client: TestClient) -> None:
    """The relink flow (wrong match) moves a hand-made book's page to a provider's book."""
    from portability_fakes import seed_media

    c = manual_client
    manual = c.post("/api/media/manual", json=full_body()).json()["id"]
    entry_id = c.post(
        "/api/library", json={"media_id": manual, "status": "current", "progress": 120}
    ).json()["id"]
    provider = seed_media(
        c, "Dune", {"openlibrary": "OL1W"}, media_type=MediaType.BOOK, unit_count=480
    )
    r = c.post(f"/api/library/{entry_id}/relink", json={"media_id": provider})
    assert r.status_code == 200, r.text
    assert r.json()["target"]["id"] == provider
    assert r.json()["entry"]["progress"] == 120
    assert c.get(f"/api/media/{provider}").json()["library_entry_id"] == entry_id


def test_restoring_onto_the_same_install_does_not_duplicate_manual_books(
    manual_client: TestClient,
) -> None:
    """Books without an ISBN are matched by title, authors and page count on restore."""
    import json

    from sqlalchemy import func, select

    from lumtracker.models import Media

    c = manual_client
    ada = c.post(
        "/api/media/manual",
        json={"title": "Field Notes", "authors": ["Ada Notes"], "page_count": 90},
    ).json()["id"]
    other = c.post(
        "/api/media/manual",
        json={"title": "Field Notes", "authors": ["Someone Else"], "page_count": 90},
    ).json()["id"]
    for media_id in (ada, other):
        c.post("/api/library", json={"media_id": media_id, "status": "planning"})
    before = c.get("/api/export").json()

    r = c.post(
        "/api/import/backup",
        files={"file": ("b.json", json.dumps(before).encode(), "application/json")},
        data={"source": "backup"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["created"] == 0

    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def count() -> int:
        async with factory() as s:
            return int(
                await s.scalar(
                    select(func.count()).select_from(Media).where(Media.title == "Field Notes")
                )
                or 0
            )

    assert asyncio.run(count()) == 2
