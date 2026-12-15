"""Book lookup at the providers: ISBN first, then title and author; no network (fake providers)."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest

from lumtracker.models import LibraryStatus, MediaType
from lumtracker.portability import book_csv
from lumtracker.portability.book_lookup import lookup_book
from lumtracker.portability.matching import plan_fetch
from lumtracker.portability.schemas import ExternalRef, ImportItem, ImportSource
from lumtracker.providers import ProviderRegistry
from portability_fakes import BookWorld, GoogleBooksFake, OpenLibraryFake

DUNE_13 = "9780441658206"


@pytest.fixture(autouse=True)
def no_external_providers(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Every real provider off, so nothing here can reach the network (CI has network)."""
    for name in ("ANILIST", "JIKAN", "MANGADEX", "MANGAUPDATES", "OPENLIBRARY", "GOOGLEBOOKS"):
        monkeypatch.setenv(f"LUMTRACKER_PROVIDERS__{name}__ENABLED", "false")
    yield


@pytest.fixture
def world() -> BookWorld:
    return BookWorld()


def registry(world: BookWorld, *, google: bool = True) -> ProviderRegistry:
    classes: dict[str, Any] = {"openlibrary": OpenLibraryFake}
    if google:
        classes["googlebooks"] = GoogleBooksFake
    return ProviderRegistry(
        classes=classes,
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )


def item(title: str, *refs: tuple[str, str], authors: tuple[str, ...] = ()) -> ImportItem:
    return ImportItem(
        index=0,
        media_type=MediaType.BOOK,
        title=title,
        refs=tuple(ExternalRef(p, v) for p, v in refs),
        status=LibraryStatus.COMPLETED,
        authors=authors,
        needs_lookup=True,
    )


async def test_isbn_hit_at_the_first_provider(world: BookWorld) -> None:
    world.hit("openlibrary", DUNE_13, "OL893415W", "Dune")
    book = item("Dune", ("isbn13", DUNE_13), authors=("Frank Herbert",))

    await lookup_book(registry(world), book)

    assert book.refs[-1] == ExternalRef("openlibrary", "OL893415W")
    assert book.lookup_reason is None and book.needs_lookup is False
    assert world.searches == [("openlibrary", DUNE_13)]  # no title search needed


async def test_isbn_falls_back_to_the_second_provider_and_then_isbn10(world: BookWorld) -> None:
    world.hit("googlebooks", "0441658202", "gb-dune", "Dune")
    book = item("Dune", ("isbn13", DUNE_13), ("isbn10", "0441658202"))

    await lookup_book(registry(world), book)

    assert book.refs[-1] == ExternalRef("googlebooks", "gb-dune")
    assert world.searches == [
        ("openlibrary", DUNE_13),
        ("googlebooks", DUNE_13),
        ("openlibrary", "0441658202"),
        ("googlebooks", "0441658202"),
    ]


async def test_title_and_author_match_checks_the_credits(world: BookWorld) -> None:
    query = "The Left Hand of Darkness Ursula K. Le Guin"
    world.hit("openlibrary", query, "OL1W", "The Left Hand of Darkness")
    world.work("openlibrary", "OL1W", "The Left Hand of Darkness", authors=("Ursula K. Le Guin",))
    book = item("The Left Hand of Darkness", authors=("Ursula K. Le Guin",))

    await lookup_book(registry(world), book)

    assert book.refs == (ExternalRef("openlibrary", "OL1W"),)
    assert world.gets == [("openlibrary", "OL1W")]


async def test_title_match_with_another_author_is_not_a_hit(world: BookWorld) -> None:
    query = "Dune Frank Herbert"
    world.hit("openlibrary", query, "OL-other", "Dune")
    world.work("openlibrary", "OL-other", "Dune", authors=("Someone Else",))
    book = item("Dune", authors=("Frank Herbert",))

    await lookup_book(registry(world, google=False), book)

    assert book.refs == ()
    assert book.lookup_reason == "not found by ISBN or by title and author at Open Library"


async def test_work_without_credits_is_accepted_on_the_title(world: BookWorld) -> None:
    query = "Piranesi Susanna Clarke"
    world.hit("openlibrary", query, "OL9W", "Piranesi")
    world.work("openlibrary", "OL9W", "Piranesi")  # the provider reports no authors
    book = item("Piranesi", authors=("Susanna Clarke",))

    await lookup_book(registry(world), book)

    assert book.refs == (ExternalRef("openlibrary", "OL9W"),)


async def test_titles_match_ignoring_series_and_subtitles(world: BookWorld) -> None:
    query = "Dune Frank Herbert"
    world.hit("openlibrary", query, "OL893415W", "Dune: Deluxe edition")
    world.work("openlibrary", "OL893415W", "Dune: Deluxe edition", authors=("Frank Herbert",))
    book = item("Dune (Dune Chronicles #1)", authors=("Frank Herbert",))

    await lookup_book(registry(world, google=False), book)

    assert book.refs == (ExternalRef("openlibrary", "OL893415W"),)


async def test_no_hit_gives_a_reason_and_the_item_stays_unmatched(world: BookWorld) -> None:
    book = item("Nowhere Book", ("isbn13", "9780143127741"), authors=("Nobody",))

    await lookup_book(registry(world), book)

    assert book.refs == (ExternalRef("isbn13", "9780143127741"),)
    assert book.lookup_reason == (
        "not found by ISBN or by title and author at Open Library, Google Books"
    )
    plan, reason = plan_fetch(registry(world), book)
    assert plan is None and reason == book.lookup_reason


async def test_provider_errors_are_reported_not_raised(world: BookWorld) -> None:
    world.broken.add("openlibrary")
    book = item("Dune", ("isbn13", DUNE_13))

    await lookup_book(registry(world, google=False), book)

    assert book.refs == (ExternalRef("isbn13", DUNE_13),)
    assert book.lookup_reason is not None
    assert "provider errors: openlibrary: ProviderUnavailable" in book.lookup_reason


async def test_no_enabled_book_provider_is_a_clear_reason(world: BookWorld) -> None:
    book = item("Dune", ("isbn13", DUNE_13))

    empty = ProviderRegistry(
        classes={},
        factory=lambda cls, options: cls(options, world=world),  # type: ignore[call-arg]
    )
    await lookup_book(empty, book)

    assert book.lookup_reason == "no book provider is enabled (Open Library or Google Books)"
    assert world.searches == []


def test_parsed_goodreads_row_carries_the_lookup_inputs() -> None:
    data = (
        b"Title,Author,ISBN13,My Rating,Exclusive Shelf,Bookshelves\n"
        b'Dune,Frank Herbert,"=""9780441658206""",5,read,\n'
    )
    parsed = book_csv.parse_book_csv(data, ImportSource.GOODREADS)
    book = parsed.items[0]
    assert book.needs_lookup and book.authors == ("Frank Herbert",)
    assert book.refs == (ExternalRef("isbn13", DUNE_13),)
