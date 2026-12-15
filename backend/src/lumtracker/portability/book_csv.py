"""Parsers for book library exports: Goodreads and StoryGraph CSV (no database, no network).

The format is detected from the header row. A file that matches neither format is rejected, and
so is a file whose format differs from the source the client declared (the wizard has one entry
per service). Nothing in the file is evaluated: cells are plain text. Quoted cells may span
lines (reviews). Goodreads wraps ISBNs as ``="978..."`` (an Excel artefact); that is stripped.

See ``docs/import-export.md`` for the field mapping.
"""

from __future__ import annotations

import csv
import io
import re
from collections.abc import Mapping
from datetime import date
from typing import Final

from lumtracker.models import LibraryStatus, MediaType
from lumtracker.portability import limits
from lumtracker.portability.parsers import ImportParseError, ImportTooLarge, decode_upload
from lumtracker.portability.schemas import (
    ExternalRef,
    ImportItem,
    ImportSource,
    ParsedImport,
    RejectedItem,
)

# --- detection -------------------------------------------------------------------------------

_GOODREADS_MARKERS: Final = frozenset({"Exclusive Shelf", "My Rating", "Bookshelves"})
_STORYGRAPH_MARKERS: Final = frozenset({"Read Status", "Star Rating"})
_FORMAT_NAMES: Final = {ImportSource.GOODREADS: "Goodreads", ImportSource.STORYGRAPH: "StoryGraph"}

_GOODREADS_STATUS: Final = {
    "read": LibraryStatus.COMPLETED,
    "currently-reading": LibraryStatus.CURRENT,
    "to-read": LibraryStatus.PLANNING,
}
_STORYGRAPH_STATUS: Final = {
    "read": LibraryStatus.COMPLETED,
    "currently-reading": LibraryStatus.CURRENT,
    "to-read": LibraryStatus.PLANNING,
    "did-not-finish": LibraryStatus.DROPPED,
    "paused": LibraryStatus.PAUSED,
}

_DATE_RE = re.compile(r"^(\d{4})[/-](\d{1,2})[/-](\d{1,2})$")
_RANGE_RE = re.compile(r"(\d{4}/\d{1,2}/\d{1,2})\s*-\s*(\d{4}/\d{1,2}/\d{1,2})")
_DATE_TOKEN_RE = re.compile(r"\d{4}[/-]\d{1,2}[/-]\d{1,2}")
_MAX_SCORE_STARS = 5.0


def detect_format(header: list[str]) -> ImportSource | None:
    """The source whose markers all appear in ``header``, or ``None``."""
    columns = {name.strip() for name in header}
    if columns >= _GOODREADS_MARKERS:
        return ImportSource.GOODREADS
    if columns >= _STORYGRAPH_MARKERS:
        return ImportSource.STORYGRAPH
    return None


# --- cell helpers ----------------------------------------------------------------------------


def clean_isbn(raw: str) -> tuple[str, str] | None:
    """``("isbn13", digits)`` or ``("isbn10", digits)`` for a valid ISBN, else ``None``.

    Accepts the Excel form ``="978..."``, hyphens and spaces; the check digit is verified.
    """
    text = raw.strip()
    if text.startswith("="):
        text = text[1:]
    text = text.strip().strip('"').strip()
    text = re.sub(r"[\s-]", "", text).upper()
    if re.fullmatch(r"\d{13}", text):
        total = sum((1 if i % 2 == 0 else 3) * int(d) for i, d in enumerate(text))
        return ("isbn13", text) if total % 10 == 0 else None
    if re.fullmatch(r"\d{9}[\dX]", text):
        total = sum((10 - i) * (10 if d == "X" else int(d)) for i, d in enumerate(text))
        return ("isbn10", text) if total % 11 == 0 else None
    return None


def parse_date(raw: str) -> date | None:
    """``YYYY/MM/DD`` or ``YYYY-MM-DD`` (also with one-digit months and days), else ``None``."""
    match = _DATE_RE.match(raw.strip())
    if match is None:
        return None
    try:
        return date(int(match[1]), int(match[2]), int(match[3]))
    except ValueError:
        return None


def _int(raw: str) -> int | None:
    try:
        return int(float(raw.strip()))
    except ValueError:
        return None


def _split_authors(*raw: str) -> tuple[str, ...]:
    names: list[str] = []
    for chunk in raw:
        for part in chunk.split(","):
            name = part.strip()
            if name and name not in names:
                names.append(name)
    return tuple(names)


def _norm_title(title: str) -> str:
    return " ".join(re.sub(r"[^\w]+", " ", title.lower()).split())


def _dedupe_keys(title: str, authors: tuple[str, ...], refs: tuple[ExternalRef, ...]) -> list[str]:
    keys = [f"{r.provider}:{r.external_id}" for r in refs]
    keys.append(f"title:{_norm_title(title)}|{_norm_title(authors[0]) if authors else ''}")
    return keys


# --- rows ------------------------------------------------------------------------------------


def _cell(row: Mapping[str, str], name: str) -> str:
    return (row.get(name) or "").strip()


def _refs(row: Mapping[str, str], warnings: list[str], *names: str) -> tuple[ExternalRef, ...]:
    refs: list[ExternalRef] = []
    for name in names:
        raw = _cell(row, name)
        if not raw:
            continue
        cleaned = clean_isbn(raw)
        if cleaned is None:
            warnings.append(f"ignored invalid {name} {raw!r}")
            continue
        ref = ExternalRef(*cleaned)
        if ref not in refs:
            refs.append(ref)
    return tuple(refs)


def _score(raw: str, warnings: list[str]) -> int | None:
    """A rating on a 0-5 (or 0.25 step) scale as 0-100; ``0`` or blank is unrated."""
    text = raw.strip()
    if not text:
        return None
    try:
        stars = float(text)
    except ValueError:
        warnings.append(f"ignored rating {raw!r}")
        return None
    if stars <= 0:
        return None
    if stars > _MAX_SCORE_STARS:
        warnings.append(f"rating {raw!r} is above {_MAX_SCORE_STARS:g}, clamped")
        stars = _MAX_SCORE_STARS
    return min(round(stars * 20), 100)


def _goodreads_item(index: int, row: Mapping[str, str], warnings: list[str]) -> ImportItem:
    title = _cell(row, "Title")
    authors = _split_authors(_cell(row, "Author"), _cell(row, "Additional Authors"))
    shelf = _cell(row, "Exclusive Shelf").lower()
    status = _GOODREADS_STATUS.get(shelf)
    if status is None:
        warnings.append(f"unknown shelf {shelf!r}, imported as planning")
        status = LibraryStatus.PLANNING
    pages = _int(_cell(row, "Number of Pages")) or 0
    notes = "\n\n".join(x for x in (_cell(row, "My Review"), _cell(row, "Private Notes")) if x)
    read_count = _int(_cell(row, "Read Count")) or 0
    item_warnings: list[str] = []
    raw_read = _cell(row, "Date Read")
    finished = parse_date(raw_read)
    if raw_read and finished is None:
        item_warnings.append(f"ignored date read {raw_read!r}")
    return ImportItem(
        index=index,
        media_type=MediaType.BOOK,
        title=title,
        refs=_refs(row, item_warnings, "ISBN13", "ISBN"),
        status=status,
        score=_score(_cell(row, "My Rating"), item_warnings),
        progress=pages if status is LibraryStatus.COMPLETED else 0,
        repeat_count=max(read_count - 1, 0),
        started_on=None,  # Goodreads has no start date ("Date Added" is when it joined the shelf)
        completed_on=finished if status is LibraryStatus.COMPLETED else None,
        notes=notes or None,
        authors=authors,
        needs_lookup=True,
        warnings=[*warnings, *item_warnings],
    )


def _storygraph_dates(
    read_dates: str, last_read: str, status: LibraryStatus, warnings: list[str]
) -> tuple[date | None, date | None]:
    """``(started, finished)`` from StoryGraph's "Dates Read" and "Last Date Read" cells.

    "Dates Read" holds ``start-end`` ranges (``2023/01/05-2023/02/03``); the first range's start
    is the start and the last range's end the finish. Without ranges the dates are finishes and
    there is no start. "Last Date Read" wins for the finish when present.
    """
    starts: list[date] = []
    ends: list[date] = []
    for match in _RANGE_RE.finditer(read_dates):
        first, last = parse_date(match[1]), parse_date(match[2])
        if first and last:
            starts.append(first)
            ends.append(last)
    if not ends:
        ends = [d for d in map(parse_date, _DATE_TOKEN_RE.findall(read_dates)) if d]
    if read_dates and not ends:
        warnings.append(f"could not read the dates in {read_dates!r}")
    finished = parse_date(last_read)
    if last_read and finished is None:
        warnings.append(f"ignored last date read {last_read!r}")
    if finished is None and ends:
        finished = ends[-1]
    started = starts[0] if starts else None
    if status is not LibraryStatus.COMPLETED:
        finished = None
    return started, finished


def _storygraph_item(index: int, row: Mapping[str, str], warnings: list[str]) -> ImportItem:
    title = _cell(row, "Title")
    authors = _split_authors(_cell(row, "Authors"))
    raw_status = _cell(row, "Read Status").lower()
    status = _STORYGRAPH_STATUS.get(raw_status)
    if status is None:
        warnings.append(f"unknown read status {raw_status!r}, imported as planning")
        status = LibraryStatus.PLANNING
    item_warnings: list[str] = []
    started, finished = _storygraph_dates(
        _cell(row, "Dates Read"), _cell(row, "Last Date Read"), status, item_warnings
    )
    read_count = _int(_cell(row, "Read Count")) or 0
    return ImportItem(
        index=index,
        media_type=MediaType.BOOK,
        title=title,
        refs=_refs(row, item_warnings, "ISBN/UID"),
        status=status,
        score=_score(_cell(row, "Star Rating"), item_warnings),
        progress=0,  # StoryGraph has no page position
        repeat_count=max(read_count - 1, 0),
        started_on=started,
        completed_on=finished,
        notes=_cell(row, "Review") or None,
        authors=authors,
        needs_lookup=True,
        warnings=[*warnings, *item_warnings],
    )


def _mismatch(detected: ImportSource, declared: ImportSource) -> str:
    return (
        f"this file is a {_FORMAT_NAMES[detected]} export, not a {_FORMAT_NAMES[declared]} one; "
        f"choose {_FORMAT_NAMES[detected]} as the source"
    )


def parse_book_csv(data: bytes, source: ImportSource) -> ParsedImport:
    """Parse a Goodreads or StoryGraph library export declared as ``source``.

    Raises :class:`ImportParseError` for files that are not CSV, not UTF-8, not one of the two
    formats, or that are the other format than declared; :class:`ImportTooLarge` for size limits.
    """
    if source not in _FORMAT_NAMES:
        raise ImportParseError("not a book CSV source")
    text = _decode_text(data)
    reader = csv.reader(io.StringIO(text, newline=""), strict=True)
    try:
        header = next(reader, None)
    except csv.Error as exc:
        raise ImportParseError(f"invalid CSV: {exc}") from exc
    if not header:
        raise ImportParseError("the file is empty")
    header = [name.strip() for name in header]
    detected = detect_format(header)
    if detected is None:
        raise ImportParseError(
            "not a Goodreads or StoryGraph library export (the header row matches neither)"
        )
    if detected is not source:
        raise ImportParseError(_mismatch(detected, source))
    if "Title" not in header:
        raise ImportParseError("the header has no Title column")

    parsed = ParsedImport(source)
    seen: set[str] = set()
    count = 0
    try:
        for cells in reader:
            if not any(cell.strip() for cell in cells):
                continue
            count += 1
            if count > limits.MAX_ENTRIES:
                raise ImportTooLarge(f"more than {limits.MAX_ENTRIES} entries")
            row = dict(zip(header, cells, strict=False))
            _add_row(parsed, seen, len(parsed.items) + len(parsed.rejected), row, source)
    except csv.Error as exc:
        raise ImportParseError(f"invalid CSV: {exc}") from exc
    return parsed


def _decode_text(data: bytes) -> str:
    raw = decode_upload(data)
    try:
        return raw.decode("utf-8-sig")  # a leading byte-order mark is dropped
    except UnicodeDecodeError as exc:
        raise ImportParseError("the file is not UTF-8 text") from exc


def _add_row(
    parsed: ParsedImport, seen: set[str], index: int, row: Mapping[str, str], source: ImportSource
) -> None:
    title = _cell(row, "Title")
    if not title:
        parsed.rejected.append(RejectedItem(index, "(untitled)", MediaType.BOOK, "no title"))
        return
    warnings: list[str] = []
    item = (
        _goodreads_item(index, row, warnings)
        if source is ImportSource.GOODREADS
        else _storygraph_item(index, row, warnings)
    )
    keys = _dedupe_keys(item.title, item.authors, item.refs)
    if any(key in seen for key in keys):
        parsed.warnings.append(f"{title}: a row for this book appears twice; the first one is used")
        return
    seen.update(keys)
    parsed.items.append(item)


__all__ = ["clean_isbn", "detect_format", "parse_book_csv", "parse_date"]
