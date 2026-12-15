"""Goodreads and StoryGraph CSV parsing: detection, mapping, quoting, cleaning and limits.

Pure parser tests (no database, no network) on hand-written fixtures in ``fixtures/portability``.
"""

from __future__ import annotations

import gzip
from datetime import date
from pathlib import Path

import pytest

from lumtracker.models import LibraryStatus, MediaType
from lumtracker.portability import book_csv, limits
from lumtracker.portability.parsers import ImportParseError, ImportTooLarge
from lumtracker.portability.schemas import ExternalRef, ImportItem, ImportSource, ParsedImport

FIXTURES = Path(__file__).parent / "fixtures" / "portability"
GOODREADS = (FIXTURES / "goodreads_library.csv").read_bytes()
STORYGRAPH = (FIXTURES / "storygraph_library.csv").read_bytes()


def by_title(parsed: ParsedImport, title: str) -> ImportItem:
    matches = [i for i in parsed.items if i.title == title]
    assert len(matches) == 1, [i.title for i in parsed.items]
    return matches[0]


# --- Goodreads ---------------------------------------------------------------------------------


def test_goodreads_fixture_maps_shelves_ratings_dates_and_refs() -> None:
    parsed = book_csv.parse_book_csv(GOODREADS, ImportSource.GOODREADS)
    assert parsed.source is ImportSource.GOODREADS
    assert parsed.rejected == []
    # Six rows, one of them a duplicate of Dune (the first row wins).
    assert [i.title for i in parsed.items] == [
        "Dune (Dune Chronicles #1)",
        "The Martian",
        "The Left Hand of Darkness",
        "Piranesi",
        "Hyperion",
    ]
    assert any("appears twice" in w for w in parsed.warnings)

    dune = by_title(parsed, "Dune (Dune Chronicles #1)")
    assert dune.media_type is MediaType.BOOK
    assert dune.status is LibraryStatus.COMPLETED
    assert dune.score == 100  # 5 stars x 20
    assert dune.progress == 412  # completed: the page count
    assert dune.completed_on == date(2024, 3, 15)
    assert dune.started_on is None  # Goodreads has no start date
    assert dune.repeat_count == 0  # read once
    assert dune.authors == ("Frank Herbert",)
    assert dune.refs == (
        ExternalRef("isbn13", "9780441658206"),
        ExternalRef("isbn10", "0441658202"),
    )
    assert dune.notes == "A desert planet, a long read.\n\nWorth every page.\n\nLent to Sam"

    martian = by_title(parsed, "The Martian")
    assert martian.score == 80
    assert martian.repeat_count == 1  # Read Count 2: one re-read
    assert martian.refs == (ExternalRef("isbn13", "9780553418026"),)
    assert martian.notes is None


def test_goodreads_reading_and_to_read_shelves() -> None:
    parsed = book_csv.parse_book_csv(GOODREADS, ImportSource.GOODREADS)
    reading = by_title(parsed, "The Left Hand of Darkness")
    assert reading.status is LibraryStatus.CURRENT
    assert reading.score is None  # rating 0 is unrated
    assert reading.progress == 0  # no page position in the export
    assert reading.completed_on is None
    assert reading.refs == ()  # empty ISBNs
    assert reading.authors == ("Ursula K. Le Guin",)

    planned = by_title(parsed, "Piranesi")
    assert planned.status is LibraryStatus.PLANNING
    # The ISBN-13 has a wrong check digit: ignored, with a warning.
    assert planned.refs == ()
    assert any("invalid ISBN13" in w for w in planned.warnings)


def test_goodreads_multiline_review_is_kept_intact() -> None:
    parsed = book_csv.parse_book_csv(GOODREADS, ImportSource.GOODREADS)
    notes = by_title(parsed, "Dune (Dune Chronicles #1)").notes or ""
    assert "Worth every page." in notes


def test_goodreads_additional_authors_and_quoted_commas() -> None:
    parsed = book_csv.parse_book_csv(GOODREADS, ImportSource.GOODREADS)
    hyperion = by_title(parsed, "Hyperion")
    assert hyperion.authors == ("Dan Simmons", "Hyperion Mystery Author")
    assert hyperion.notes == 'Left unfinished, it\'s a "maybe", no more.'
    assert hyperion.score == 40
    assert hyperion.repeat_count == 0
    assert hyperion.completed_on == date(2022, 8, 30)


def test_goodreads_unknown_shelf_is_planning_with_warning() -> None:
    row = (
        b"Title,Author,ISBN,ISBN13,My Rating,Number of Pages,Date Read,Read Count,"
        b"Exclusive Shelf,My Review,Private Notes,Bookshelves\n"
        b"Odd,Someone,,,0,,,0,shelved-somewhere,,,\n"
    )
    item = book_csv.parse_book_csv(row, ImportSource.GOODREADS).items[0]
    assert item.status is LibraryStatus.PLANNING
    assert any("unknown shelf" in w for w in item.warnings)


# --- StoryGraph --------------------------------------------------------------------------------


def test_storygraph_fixture_maps_statuses_ratings_and_dates() -> None:
    parsed = book_csv.parse_book_csv(STORYGRAPH, ImportSource.STORYGRAPH)
    assert parsed.source is ImportSource.STORYGRAPH
    assert len(parsed.items) == 6

    dune = by_title(parsed, "Dune")
    assert dune.status is LibraryStatus.COMPLETED
    assert dune.score == 75  # 3.75 stars x 20
    assert dune.started_on == date(2024, 2, 1)  # first range's start
    assert dune.completed_on == date(2024, 3, 15)  # Last Date Read
    assert dune.notes == "Long, but good.\nWorth the wait."
    assert dune.refs == (ExternalRef("isbn13", "9780441658206"),)

    martian = by_title(parsed, "The Martian")
    assert martian.status is LibraryStatus.DROPPED
    assert martian.score == 50
    assert martian.repeat_count == 1
    assert martian.completed_on is None  # not finished

    piranesi = by_title(parsed, "Piranesi")
    assert piranesi.status is LibraryStatus.CURRENT
    assert piranesi.score is None  # no star rating
    assert piranesi.refs == ()  # "B0BPIRANESI" is an Amazon id, not an ISBN
    assert any("invalid ISBN/UID" in w for w in piranesi.warnings)

    paused = by_title(parsed, "The Left Hand of Darkness")
    assert paused.status is LibraryStatus.PAUSED
    assert paused.score == 85  # 4.25 stars
    assert paused.notes == 'Still a favourite, "slow start".'


def test_storygraph_to_read_and_single_date_and_author_list() -> None:
    parsed = book_csv.parse_book_csv(STORYGRAPH, ImportSource.STORYGRAPH)
    planned = by_title(parsed, "Project Hail Mary")
    assert planned.status is LibraryStatus.PLANNING
    assert planned.authors == ("Andy Weir", "Co-Author")
    assert planned.started_on is None and planned.completed_on is None

    hyperion = by_title(parsed, "Hyperion")
    assert hyperion.status is LibraryStatus.COMPLETED
    assert hyperion.score == 5  # 0.25 stars
    # A single date (no range) is the finish, not a start.
    assert hyperion.started_on is None
    assert hyperion.completed_on == date(2022, 8, 30)


def test_storygraph_unknown_status_is_planning_with_warning() -> None:
    row = (
        b"Title,Authors,ISBN/UID,Read Status,Star Rating,Dates Read,Last Date Read,Read Count\n"
        b"Odd,Someone,,mystery,,,,0\n"
    )
    item = book_csv.parse_book_csv(row, ImportSource.STORYGRAPH).items[0]
    assert item.status is LibraryStatus.PLANNING
    assert any("unknown read status" in w for w in item.warnings)


# --- detection and rejection -------------------------------------------------------------------


def test_format_is_detected_from_the_header_and_bom_is_stripped() -> None:
    assert GOODREADS.startswith(b"\xef\xbb\xbf")
    assert book_csv.detect_format(["Title", "Exclusive Shelf", "My Rating", "Bookshelves"]) is (
        ImportSource.GOODREADS
    )
    assert book_csv.detect_format(["Title", "Read Status", "Star Rating"]) is (
        ImportSource.STORYGRAPH
    )
    assert book_csv.detect_format(["Title", "Author"]) is None
    assert (
        book_csv.parse_book_csv(GOODREADS, ImportSource.GOODREADS).items[0].title.startswith("Dune")
    )


@pytest.mark.parametrize(
    ("data", "declared", "message"),
    [
        (STORYGRAPH, ImportSource.GOODREADS, "this file is a StoryGraph export"),
        (GOODREADS, ImportSource.STORYGRAPH, "this file is a Goodreads export"),
        (b"Name,Score\nx,1\n", ImportSource.GOODREADS, "neither"),
        (b"<myanimelist/>", ImportSource.STORYGRAPH, "neither"),
        (b"", ImportSource.GOODREADS, "empty"),
        (b"\xff\xfeTitle\n", ImportSource.GOODREADS, "UTF-8"),
        (
            b"Title,Exclusive Shelf,My Rating,Bookshelves\n" + b"\xff\xfe\n",
            ImportSource.GOODREADS,
            "UTF-8",
        ),
    ],
)
def test_wrong_or_unknown_files_are_rejected(
    data: bytes, declared: ImportSource, message: str
) -> None:
    with pytest.raises(ImportParseError, match=message):
        book_csv.parse_book_csv(data, declared)


def test_missing_title_column_is_rejected() -> None:
    # Detected as Goodreads by its markers, but the Title column is missing.
    data = b"Author,Exclusive Shelf,My Rating,Bookshelves\nX,read,5,\n"
    with pytest.raises(ImportParseError, match="no Title column"):
        book_csv.parse_book_csv(data, ImportSource.GOODREADS)


def test_gzip_input_is_accepted() -> None:
    parsed = book_csv.parse_book_csv(gzip.compress(GOODREADS), ImportSource.GOODREADS)
    assert len(parsed.items) == 5


def test_invalid_csv_is_reported() -> None:
    data = b'Title,Exclusive Shelf,My Rating,Bookshelves\n"unterminated,read,5,\n'
    with pytest.raises(ImportParseError):
        book_csv.parse_book_csv(data, ImportSource.GOODREADS)


# --- rows ----------------------------------------------------------------------------------


def test_rows_without_title_are_rejected_and_blank_lines_skipped() -> None:
    data = (
        b"Title,Author,Exclusive Shelf,My Rating,Bookshelves\n"
        b"\n"
        b",Nobody,read,4,\n"
        b"Real,Somebody,read,4,\n"
    )
    parsed = book_csv.parse_book_csv(data, ImportSource.GOODREADS)
    assert [i.title for i in parsed.items] == ["Real"]
    assert len(parsed.rejected) == 1
    assert parsed.rejected[0].reason == "no title"
    assert parsed.rejected[0].media_type is MediaType.BOOK


def test_short_rows_leave_missing_cells_empty() -> None:
    data = (
        b"Title,Author,Exclusive Shelf,My Rating,ISBN13,Bookshelves,My Review\nShort,Me,to-read\n"
    )
    item = book_csv.parse_book_csv(data, ImportSource.GOODREADS).items[0]
    assert item.status is LibraryStatus.PLANNING
    assert item.score is None and item.notes is None and item.refs == ()


def test_too_many_rows_are_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(limits, "MAX_ENTRIES", 2)
    rows = b"".join(b"Book %d,A,read,3,\n" % n for n in range(3))
    data = b"Title,Author,Exclusive Shelf,My Rating,Bookshelves\n" + rows
    with pytest.raises(ImportTooLarge):
        book_csv.parse_book_csv(data, ImportSource.GOODREADS)


def test_duplicate_books_by_isbn_or_title_keep_the_first_row() -> None:
    data = (
        b"Title,Author,ISBN13,Exclusive Shelf,My Rating,Bookshelves\n"
        b'Same,Anne,"=""9780143127741""",read,5,\n'
        b'Other name,Anne,"=""9780143127741""",to-read,,\n'
        b"Same,Anne,,to-read,,\n"
        b"Different,Anne,,to-read,,\n"
    )
    parsed = book_csv.parse_book_csv(data, ImportSource.GOODREADS)
    assert [i.title for i in parsed.items] == ["Same", "Different"]
    assert sum("appears twice" in w for w in parsed.warnings) == 2


# --- cleaning and helpers ------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ('="9780143127741"', ("isbn13", "9780143127741")),
        ("978-0-14-312774-1", ("isbn13", "9780143127741")),
        ("0-14-312774-8", ("isbn10", "0143127748")),
        ('="155404295x"', ("isbn10", "155404295X")),
        ("155404295X", ("isbn10", "155404295X")),
        ("9780143127742", None),  # wrong check digit
        ("0143127749", None),
        ("B0BPIRANESI", None),
        ("", None),
        ('=""', None),
        ("12345", None),
    ],
)
def test_isbn_cleaning(raw: str, expected: tuple[str, str] | None) -> None:
    assert book_csv.clean_isbn(raw) == expected


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2024/03/15", date(2024, 3, 15)),
        ("2024/3/5", date(2024, 3, 5)),
        ("2024-03-15", date(2024, 3, 15)),
        (" 2024/03/15 ", date(2024, 3, 15)),
        ("2024/02/30", None),
        ("March 2024", None),
        ("", None),
    ],
)
def test_date_parsing(raw: str, expected: date | None) -> None:
    assert book_csv.parse_date(raw) == expected


@pytest.mark.parametrize(
    ("stars", "score"),
    [("5", 100), ("3", 60), ("0", None), ("", None), ("3.75", 75), ("0.25", 5), ("4.5", 90)],
)
def test_ratings_scale_to_one_hundred(stars: str, score: int | None) -> None:
    data = f"Title,Read Status,Star Rating\nR,read,{stars}\n".encode()
    item = book_csv.parse_book_csv(data, ImportSource.STORYGRAPH).items[0]
    assert item.score == score


def test_storygraph_rating_above_five_is_clamped_with_warning() -> None:
    data = b"Title,Read Status,Star Rating\nR,read,7\n"
    item = book_csv.parse_book_csv(data, ImportSource.STORYGRAPH).items[0]
    assert item.score == 100
    assert any("above 5" in w for w in item.warnings)
