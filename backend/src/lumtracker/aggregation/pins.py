"""Book fields a user edited by hand (issue #121): a provider refresh keeps them.

``media.pinned_fields`` lists the names below. ``PATCH /api/media/{id}/book`` adds the fields it
changed; ``reset`` takes them off again. ``AggregationService._persist`` skips a pinned field.
The names are the API's; the mapping to the ``Media`` attribute (or ISBN namespace) is here.
"""

from __future__ import annotations

from lumtracker.models import Media

#: Every name a user can pin on a book, in the order the API lists them.
PINNABLE_FIELDS: tuple[str, ...] = (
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

#: Pinned names that are plain ``Media`` columns, with the column each one keeps.
PINNED_ATTRIBUTES: dict[str, str] = {
    "title": "title",
    "subtitle": "subtitle",
    "publisher": "publisher",
    "language": "language",
    "edition": "edition",
    "description": "description",
    "year": "start_date",
    "page_count": "unit_count",
}

#: The ISBN pins, which are also the ISBN external-id namespaces.
ISBN_PINS: tuple[str, ...] = ("isbn10", "isbn13")


def pinned_fields(media: Media) -> frozenset[str]:
    """The pinned names of ``media`` (empty for a new object not yet flushed)."""
    return frozenset(media.pinned_fields or ())
