"""Editing a book's metadata: ``PATCH /api/media/{id}/book`` and pins (issue #121).

Neutral sample data only. The provider book is a scripted fake (no network), the manual book is
typed in through the API. Covers go through an ``ImageCache`` with a mock transport.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Iterator
from datetime import date
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.ext.asyncio import AsyncSession

from conftest import PASSWORD
from lumtracker.aggregation.images import ImageCache
from lumtracker.aggregation.pins import PINNABLE_FIELDS
from lumtracker.aggregation.service import AggregationService
from lumtracker.config import Settings
from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.main import create_app
from lumtracker.media_api.book_edit import BookPatch, patch_book
from lumtracker.models import ImageKind, Media, MediaType
from lumtracker.models.enums import CreatorKind, CreditRole, ReleaseStatus, TitleKind
from lumtracker.providers import MediaDetails
from lumtracker.providers.dto import CreditDTO, ImageDTO, TitleDTO
from lumtracker.refresh.service import refresh_item
from test_books_aggregation import BookWorld, make_service

ISBN13 = "9780306406157"
ISBN10 = "0306406152"
OTHER_ISBN13 = "9781402894626"
OTHER_ISBN10 = "1402894627"
OL_ID = "OL1W"
PROVIDER_COVER = "https://covers.example.org/provider.jpg"
USER_COVER = "https://covers.example.org/user.jpg"
JPEG = b"\xff\xd8\xff\xe0" + b"\x00" * 32


def sample_details(**overrides: Any) -> MediaDetails:
    """The provider's view of the sample book (a small, made-up work)."""
    base: dict[str, Any] = {
        "provider": "openlibrary",
        "external_id": OL_ID,
        "media_type": MediaType.BOOK,
        "title": "The Quiet Harbour",
        "release_status": ReleaseStatus.FINISHED,
        "titles": (TitleDTO(kind=TitleKind.ENGLISH, title="The Quiet Harbour"),),
        "description": "The provider's synopsis.",
        "start_date": date(2001, 1, 1),
        "unit_count": 320,
        "publisher": "Provider Press",
        "language": "en",
        "edition": "Paperback",
        "genres": (),
        "credits": (
            CreditDTO(
                name="Ada Example", kind=CreatorKind.PERSON, role=CreditRole.AUTHOR, is_main=True
            ),
        ),
        "images": (ImageDTO(kind=ImageKind.COVER, url=PROVIDER_COVER),),
        "cross_references": {"isbn13": ISBN13, "isbn10": ISBN10},
        "url": f"https://openlibrary.org/works/{OL_ID}",
    }
    return MediaDetails(**{**base, **overrides})


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """A signed-in client with every provider but the fake book source switched off."""
    for name in ("ANILIST", "JIKAN", "MANGADEX", "MANGAUPDATES", "OPENLIBRARY", "GOOGLEBOOKS"):
        monkeypatch.setenv(f"LUMTRACKER_PROVIDERS__{name}__ENABLED", "false")
    with TestClient(create_app(Settings())) as c:
        r = c.post("/api/auth/setup", json={"username": "admin", "password": PASSWORD})
        assert r.status_code == 201, r.text
        yield c


def run_in_db(c: TestClient, work: Any) -> Any:
    """Run ``work(session)`` in the app's database (its session factory)."""
    factory: Any = c.app.state.session_factory  # type: ignore[attr-defined]

    async def run() -> Any:
        async with factory() as s:
            return await work(s)

    return asyncio.run(run())


def manual_book(c: TestClient, **overrides: Any) -> int:
    body: dict[str, Any] = {
        "title": "Field Notes",
        "subtitle": "A Short Guide",
        "authors": ["Ada Example"],
        "publisher": "Sample Press",
        "year": 1999,
        "language": "en",
        "edition": "First",
        "page_count": 200,
        "description": "Notes kept on a walk.",
        "isbn13": ISBN13,
    }
    body.update(overrides)
    r = c.post("/api/media/manual", json=body)
    assert r.status_code == 201, r.text
    media_id: int = r.json()["id"]
    return media_id


def patch(c: TestClient, media_id: int, **body: Any) -> Any:
    return c.patch(f"/api/media/{media_id}/book", json=body)


def detail(c: TestClient, media_id: int) -> dict[str, Any]:
    data: dict[str, Any] = c.get(f"/api/media/{media_id}").json()
    return data


def authors_of(d: dict[str, Any]) -> list[str]:
    return [c["name"] for c in d["credits"] if c["role"] == "author"]


def isbns_of(d: dict[str, Any]) -> dict[str, str]:
    return {
        x["provider"]: x["external_id"]
        for x in d["external_ids"]
        if x["provider"].startswith("isbn")
    }


# --- the endpoint on a manual book ---------------------------------------------------------


def test_patch_changes_only_the_sent_fields(client: TestClient) -> None:
    media_id = manual_book(client)
    before = detail(client, media_id)

    r = patch(client, media_id, publisher="Sample Press, Second Printing")

    assert r.status_code == 200, r.text
    after = r.json()
    assert after["publisher"] == "Sample Press, Second Printing"
    for key in ("title", "subtitle", "language", "edition", "description", "unit_count"):
        assert after[key] == before[key]
    assert authors_of(after) == ["Ada Example"]
    assert isbns_of(after) == isbns_of(before)
    assert after["pinned_fields"] == ["publisher"]


def test_null_and_blank_clear_the_clearable_fields(client: TestClient) -> None:
    media_id = manual_book(client)

    r = patch(
        client,
        media_id,
        subtitle=None,
        publisher="   ",
        description="",
        language=None,
        edition=None,
        year=None,
        page_count=None,
    )

    assert r.status_code == 200, r.text
    cleared = r.json()
    for key in ("subtitle", "publisher", "description", "language", "edition"):
        assert cleared[key] is None, key
    assert cleared["start_date"] is None and cleared["unit_count"] is None
    assert cleared["title"] == "Field Notes"
    assert set(cleared["pinned_fields"]) == {
        "subtitle",
        "publisher",
        "description",
        "language",
        "edition",
        "year",
        "page_count",
    }


@pytest.mark.parametrize("title", [None, "", "   "])
def test_title_cannot_be_cleared(client: TestClient, title: str | None) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, title=title)
    assert r.status_code == 422, r.text
    assert "needs a title" in r.text
    assert detail(client, media_id)["title"] == "Field Notes"


def test_a_new_year_and_page_count_are_stored(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, year=2010, page_count=412)
    assert r.status_code == 200, r.text
    assert r.json()["start_date"] == "2010-01-01"
    assert r.json()["unit_count"] == 412


def test_unchanged_values_are_not_pinned(client: TestClient) -> None:
    media_id = manual_book(client)
    d = detail(client, media_id)
    r = patch(
        client,
        media_id,
        title=d["title"],
        publisher=d["publisher"],
        year=1999,
        page_count=d["unit_count"],
        authors=["ada example"],  # same author, other case
        isbn13=ISBN13,
    )
    assert r.status_code == 200, r.text
    assert r.json()["pinned_fields"] == []


def test_authors_replace_the_credits_and_an_empty_list_clears_them(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, authors=["Grace Sample", "Ada Example", "grace sample"])
    assert r.status_code == 200, r.text
    assert sorted(authors_of(r.json())) == ["Ada Example", "Grace Sample"]
    assert "authors" in r.json()["pinned_fields"]

    cleared = patch(client, media_id, authors=[])
    assert cleared.status_code == 200, cleared.text
    assert authors_of(cleared.json()) == []
    assert patch(client, media_id, authors=None).json()["credits"] == []


def test_a_refused_request_changes_nothing(client: TestClient) -> None:
    media_id = manual_book(client)
    other = manual_book(client, title="Other Notes", isbn13=OTHER_ISBN13)
    before = detail(client, media_id)

    r = patch(client, media_id, title="Renamed", isbn13=OTHER_ISBN13)

    assert r.status_code == 409, r.text
    assert r.json()["error"]["details"]["media_id"] == other
    after = detail(client, media_id)
    assert after["title"] == "Field Notes"
    assert after["pinned_fields"] == [] and after == before


# --- ISBNs -----------------------------------------------------------------------------------


def test_an_isbn13_rewrites_the_pair_with_the_derived_isbn10(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, isbn13=OTHER_ISBN13)
    assert r.status_code == 200, r.text
    assert isbns_of(r.json()) == {"isbn13": OTHER_ISBN13, "isbn10": OTHER_ISBN10}
    assert set(r.json()["pinned_fields"]) == {"isbn10", "isbn13"}


def test_an_isbn10_is_cleaned_and_takes_its_isbn13(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, isbn10="1-402-89462-7")
    assert r.status_code == 200, r.text
    assert isbns_of(r.json()) == {"isbn10": "1402894627", "isbn13": OTHER_ISBN13}


def test_clearing_an_isbn_removes_the_pair(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, isbn13=None)
    assert r.status_code == 200, r.text
    assert isbns_of(r.json()) == {}
    assert set(r.json()["pinned_fields"]) == {"isbn10", "isbn13"}


@pytest.mark.parametrize(
    ("body", "fragment"),
    [
        ({"isbn13": "9780306406150"}, "ISBN-13 is not valid"),
        ({"isbn10": "0306406150"}, "ISBN-10 is not valid"),
        ({"isbn10": ISBN10, "isbn13": OTHER_ISBN13}, "same edition"),
    ],
)
def test_invalid_isbns_are_422(client: TestClient, body: dict[str, str], fragment: str) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, **body)
    assert r.status_code == 422, r.text
    assert fragment in r.text


def test_an_isbn_can_move_to_the_same_book_without_a_conflict(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, isbn13=ISBN13, title="Field Notes, Revised")
    assert r.status_code == 200, r.text
    assert r.json()["title"] == "Field Notes, Revised"


# --- covers ----------------------------------------------------------------------------------


def use_covers(c: TestClient, handler: Any, tmp_path: Path) -> None:
    c.app.state.images = ImageCache(  # type: ignore[attr-defined]
        tmp_path / "img",
        transport=httpx.MockTransport(handler),
        resolver=lambda host: _public(host),
    )


async def _public(host: str) -> list[str]:
    return ["93.184.216.34"]


def test_a_cover_url_is_cached_and_a_null_cover_clears_it(
    client: TestClient, tmp_path: Path
) -> None:
    use_covers(client, lambda _r: httpx.Response(200, content=JPEG), tmp_path)
    media_id = manual_book(client)

    r = patch(client, media_id, cover_url=USER_COVER)
    assert r.status_code == 200, r.text
    covers = [i for i in r.json()["images"] if i["kind"] == "cover"]
    assert [i["url"] for i in covers] == [USER_COVER]
    assert "cover" in r.json()["pinned_fields"]

    cleared = patch(client, media_id, cover_url=None)
    assert cleared.status_code == 200, cleared.text
    assert [i for i in cleared.json()["images"] if i["kind"] == "cover"] == []


def test_a_cover_that_cannot_be_cached_is_422_and_the_book_is_unchanged(
    client: TestClient, tmp_path: Path
) -> None:
    use_covers(client, lambda _r: httpx.Response(404), tmp_path)
    media_id = manual_book(client)
    before = detail(client, media_id)

    r = patch(client, media_id, title="Renamed", cover_url=USER_COVER)

    assert r.status_code == 422, r.text
    assert "cover could not be saved" in r.text
    assert detail(client, media_id) == before


# --- reset, permissions, errors --------------------------------------------------------------


def test_reset_on_a_manual_book_is_422(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, reset=["title"])
    assert r.status_code == 422, r.text
    assert "no provider" in r.text


def test_unknown_reset_names_are_422(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, reset=["rating"])
    assert r.status_code == 422, r.text
    assert "rating" in r.text


def test_a_field_cannot_be_edited_and_reset_in_one_request(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, title="Renamed", reset=["title"])
    assert r.status_code == 422, r.text


def test_cover_url_and_cover_name_refer_to_the_same_field(client: TestClient) -> None:
    media_id = manual_book(client)
    r = patch(client, media_id, cover_url=None, reset=["cover"])
    assert r.status_code == 422, r.text


def test_unknown_media_is_404(client: TestClient) -> None:
    assert patch(client, 999_999, title="Nothing").status_code == 404


def test_a_manual_anime_is_not_a_book(client: TestClient) -> None:
    r = client.post(
        "/api/media/manual/series",
        json={"media_type": "anime", "title": "Sample Series", "seasons": []},
    )
    assert r.status_code == 201, r.text
    r = patch(client, r.json()["id"], title="Renamed")
    assert r.status_code == 422, r.text
    assert "Only books" in r.text


def test_the_patch_needs_a_signed_in_user(client: TestClient) -> None:
    media_id = manual_book(client)
    client.cookies.clear()
    assert patch(client, media_id, title="Renamed").status_code == 401


# --- provider books: pins survive a refresh --------------------------------------------------


@pytest.fixture
async def session(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'books.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            yield s
    finally:
        await engine.dispose()


async def provider_book(session: AsyncSession, world: BookWorld) -> tuple[int, AggregationService]:
    svc = make_service(world)
    media = (await svc.materialize(session, "openlibrary", OL_ID, MediaType.BOOK)).media
    await session.commit()
    return media.id, svc


async def test_pinned_fields_survive_a_provider_refresh(session: AsyncSession) -> None:
    world = BookWorld()
    world.details[("openlibrary", OL_ID)] = sample_details()
    media_id, _ = await provider_book(session, world)

    await patch_book(
        session,
        None,
        media_id,
        BookPatch(
            title="Our Own Title",
            authors=["Grace Sample"],
            page_count=400,
        ),
    )
    world.details[("openlibrary", OL_ID)] = sample_details(
        title="Provider Title",
        unit_count=999,
        credits=(
            CreditDTO(
                name="Someone Else", kind=CreatorKind.PERSON, role=CreditRole.AUTHOR, is_main=True
            ),
        ),
        publisher="New Publisher",
        description="A revised synopsis.",
    )
    outcome = await refresh_item(session, make_service(world), media_id)
    assert outcome.changed

    media = await session.get(Media, media_id)
    assert media is not None
    assert media.title == "Our Own Title"
    assert media.unit_count == 400
    assert [c.creator.name for c in media.credits if c.role is CreditRole.AUTHOR] == [
        "Grace Sample"
    ]
    assert media.publisher == "New Publisher"
    assert media.description == "A revised synopsis."
    assert set(media.pinned_fields) == {"title", "authors", "page_count"}


async def test_a_pinned_isbn_and_cover_survive_a_refresh(session: AsyncSession) -> None:
    world = BookWorld()
    world.details[("openlibrary", OL_ID)] = sample_details()
    media_id, _ = await provider_book(session, world)

    await patch_book(
        session,
        None,
        media_id,
        BookPatch(isbn13=OTHER_ISBN13, cover_url=USER_COVER),
    )
    world.details[("openlibrary", OL_ID)] = sample_details(
        cross_references={"isbn13": ISBN13, "isbn10": ISBN10},
        images=(ImageDTO(kind=ImageKind.COVER, url=PROVIDER_COVER),),
    )
    await refresh_item(session, make_service(world), media_id)

    media = await session.get(Media, media_id)
    assert media is not None
    ids = {e.provider: e.external_id for e in media.external_ids if e.provider.startswith("isbn")}
    assert ids == {"isbn13": OTHER_ISBN13, "isbn10": OTHER_ISBN10}
    covers = [i.url for i in media.images if i.kind is ImageKind.COVER]
    assert covers == [USER_COVER]


async def test_an_unpinned_cover_and_isbn_follow_the_provider(session: AsyncSession) -> None:
    world = BookWorld()
    world.details[("openlibrary", OL_ID)] = sample_details()
    media_id, _ = await provider_book(session, world)
    world.details[("openlibrary", OL_ID)] = sample_details(
        cross_references={"isbn13": OTHER_ISBN13, "isbn10": OTHER_ISBN10},
    )
    await refresh_item(session, make_service(world), media_id)

    media = await session.get(Media, media_id)
    assert media is not None
    ids = {e.provider: e.external_id for e in media.external_ids if e.provider.startswith("isbn")}
    assert ids == {"isbn13": OTHER_ISBN13, "isbn10": OTHER_ISBN10}
    assert media.pinned_fields == []


def test_the_pins_are_the_documented_names() -> None:
    assert PINNABLE_FIELDS == (
        "title",
        "subtitle",
        "publisher",
        "language",
        "edition",
        "description",
        "year",
        "page_count",
        "authors",
        "isbn10",
        "isbn13",
        "cover",
    )


# --- reset through the API: a provider book goes back to the provider -----------------------


def provider_book_through_the_api(c: TestClient, world: BookWorld) -> int:
    """Store the provider book in the app's database and point the app's refresh at ``world``."""
    c.app.state.aggregation = make_service(world)  # type: ignore[attr-defined]

    async def add(session: AsyncSession) -> int:
        svc: AggregationService = c.app.state.aggregation  # type: ignore[attr-defined]
        media = (await svc.materialize(session, "openlibrary", OL_ID, MediaType.BOOK)).media
        await session.commit()
        return int(media.id)

    return int(run_in_db(c, add))


def test_reset_returns_a_field_to_the_provider_value(client: TestClient) -> None:
    world = BookWorld()
    world.details[("openlibrary", OL_ID)] = sample_details()
    media_id = provider_book_through_the_api(client, world)

    edited = patch(client, media_id, title="Our Own Title", page_count=400)
    assert edited.status_code == 200, edited.text
    assert edited.json()["title"] == "Our Own Title"
    assert set(edited.json()["pinned_fields"]) == {"title", "page_count"}

    world.details[("openlibrary", OL_ID)] = sample_details(
        title="Provider Title",
        titles=(TitleDTO(kind=TitleKind.ENGLISH, title="Provider Title"),),
        unit_count=777,
    )
    back = patch(client, media_id, reset=["title", "page_count"])

    assert back.status_code == 200, back.text
    assert back.json()["title"] == "Provider Title"
    assert back.json()["unit_count"] == 777
    assert back.json()["pinned_fields"] == []


def test_reset_is_502_when_the_provider_is_down_and_the_reset_still_holds(
    client: TestClient,
) -> None:
    world = BookWorld()
    world.details[("openlibrary", OL_ID)] = sample_details()
    media_id = provider_book_through_the_api(client, world)
    assert patch(client, media_id, publisher="Our Press").status_code == 200

    world.broken.add(("openlibrary", "get"))
    r = patch(client, media_id, reset=["publisher"])

    assert r.status_code == 502, r.text
    assert "Retry with POST" in r.text
    after = detail(client, media_id)
    assert after["pinned_fields"] == []
