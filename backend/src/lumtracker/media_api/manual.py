"""Books that no provider knows: create a ``Media`` from what the user typed (issue #88).

The row has ``source = manual``, no provider ids unless ISBNs were given, and is never refreshed
from a provider (see ``AggregationService.refresh``). Adding it to a library goes through the
normal ``POST /api/library`` with the returned id; a provider match can be linked later with the
mismatch fixer (``POST /api/library/{id}/relink``).

ISBNs are stored as external ids (``isbn10`` / ``isbn13``), the same as provider books, so they
take part in the usual duplicate rules: a number that already belongs to a book is a ``409``.
"""

from __future__ import annotations

import logging
import re
from datetime import date
from urllib.parse import urlsplit

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.images import ImageCache
from lumtracker.aggregation.matching import isbn13_of, normalize_isbn
from lumtracker.errors import error_response
from lumtracker.models import (
    Creator,
    CreatorKind,
    CreditRole,
    ExternalId,
    ImageKind,
    Media,
    MediaCredit,
    MediaImage,
    MediaSource,
    MediaType,
    ReleaseStatus,
)

logger = logging.getLogger(__name__)

MAX_AUTHORS = 20
_LANGUAGE = re.compile(r"^[a-z]{2,3}(?:-[a-z0-9]{2,8})*$")
#: Stored ISBN keys; the same providers keys provider books use.
ISBN_KEYS = ("isbn10", "isbn13")


def _isbn10_from_isbn13(isbn13: str) -> str:
    """The ISBN-10 of a ``978`` ISBN-13 (the caller checks the prefix)."""
    nine = isbn13[3:12]
    check = (11 - sum((10 - i) * int(c) for i, c in enumerate(nine)) % 11) % 11
    return nine + ("X" if check == 10 else str(check))


def _clean_isbn(value: str, length: int, label: str) -> str:
    isbn = normalize_isbn(value)
    if isbn is None or len(isbn) != length:
        digits = "10 digits (the last may be X)" if length == 10 else "13 digits"
        raise ValueError(f"{label} must have {digits}")
    if isbn13_of(isbn) is None:
        raise ValueError(f"{label} is not valid (the check digit is wrong)")
    return isbn


def clean_authors(raw_names: list[object]) -> list[str]:
    """Author names as typed: spaces collapsed; blanks and repeats (any case) dropped."""
    seen: set[str] = set()
    names: list[str] = []
    for raw in raw_names:
        name = " ".join(str(raw).split())
        if not name or name.casefold() in seen:
            continue
        if len(name) > 256:
            raise ValueError("An author name can be at most 256 characters")
        seen.add(name.casefold())
        names.append(name)
    if len(names) > MAX_AUTHORS:
        raise ValueError(f"A book can list at most {MAX_AUTHORS} authors")
    return names


def clean_language(value: str | None) -> str | None:
    """A short language code (``en``, ``pt-BR``), lower-cased; ``None`` stays ``None``."""
    if value is None:
        return None
    if not _LANGUAGE.match(value.lower()):
        raise ValueError("Language must be a short code such as en or pt-BR")
    return value.lower()


def clean_cover_url(value: str | None) -> str | None:
    """The cover must be an http or https URL; ``None`` stays ``None``."""
    if value is None:
        return None
    parts = urlsplit(value)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("The cover must be an http or https image URL")
    return value


class ManualBookIn(BaseModel):
    """What the user typed for a book. Blank strings are treated as not given."""

    media_type: MediaType = MediaType.BOOK
    title: str = Field(max_length=512)
    subtitle: str | None = Field(default=None, max_length=512)
    authors: list[str] = Field(default_factory=list)
    publisher: str | None = Field(default=None, max_length=256)
    year: int | None = Field(default=None, ge=1, le=9999)
    language: str | None = Field(default=None, max_length=16)
    edition: str | None = Field(default=None, max_length=256)
    page_count: int | None = Field(default=None, ge=1)
    description: str | None = Field(default=None, max_length=20000)
    cover_url: str | None = Field(default=None, max_length=1024)
    isbn10: str | None = Field(default=None, max_length=32)
    isbn13: str | None = Field(default=None, max_length=32)

    @field_validator(
        "subtitle", "publisher", "language", "edition", "description", "cover_url", mode="before"
    )
    @classmethod
    def _blank_to_none(cls, value: object) -> object:
        if isinstance(value, str):
            return value.strip() or None
        return value

    @field_validator("title", mode="before")
    @classmethod
    def _title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("title")
    @classmethod
    def _title_not_blank(cls, value: str) -> str:
        if not value:
            raise ValueError("A book needs a title")
        return value

    @field_validator("authors", mode="before")
    @classmethod
    def _authors(cls, value: object) -> object:
        return clean_authors(value) if isinstance(value, list) else value

    @field_validator("language")
    @classmethod
    def _language(cls, value: str | None) -> str | None:
        return clean_language(value)

    @field_validator("cover_url")
    @classmethod
    def _cover(cls, value: str | None) -> str | None:
        return clean_cover_url(value)

    @field_validator("isbn10")
    @classmethod
    def _isbn10(cls, value: str | None) -> str | None:
        return None if value is None else _clean_isbn(value, 10, "ISBN-10")

    @field_validator("isbn13")
    @classmethod
    def _isbn13(cls, value: str | None) -> str | None:
        return None if value is None else _clean_isbn(value, 13, "ISBN-13")

    @model_validator(mode="after")
    def _same_edition(self) -> ManualBookIn:
        if self.isbn10 and self.isbn13 and isbn13_of(self.isbn10) != self.isbn13:
            raise ValueError("The ISBN-10 and ISBN-13 are not the same edition")
        return self


class ManualMediaOut(BaseModel):
    """The created book. ``warnings`` lists what was not saved (for example the cover)."""

    id: int
    media_type: MediaType
    title: str
    warnings: list[str]


def isbn_keys_of(isbn10: str | None, isbn13: str | None) -> dict[str, str]:
    """The ISBN external ids of one edition: the given numbers, and the other form if there is one.

    An ISBN-10 always has an ISBN-13 form; an ISBN-13 has an ISBN-10 form only with the ``978``
    prefix (``979`` books have no ISBN-10). Storing both lets a later duplicate check, or a
    provider's record, match the edition whichever form it uses. The numbers are already clean.
    """
    keys: dict[str, str] = {}
    if isbn10:
        keys["isbn10"] = isbn10
        keys["isbn13"] = isbn13_of(isbn10) or ""
    if isbn13:
        keys["isbn13"] = isbn13
        if isbn13.startswith("978"):
            keys.setdefault("isbn10", _isbn10_from_isbn13(isbn13))
    return {k: v for k, v in keys.items() if v}


def isbn_keys(body: ManualBookIn) -> dict[str, str]:
    """The ISBN external ids to store for a manual book (see :func:`isbn_keys_of`)."""
    return isbn_keys_of(body.isbn10, body.isbn13)


async def _find_isbn(
    session: AsyncSession, values: set[str], *, except_media_id: int | None = None
) -> ExternalId | None:
    """The book that already owns one of ``values``; ``except_media_id`` is not counted."""
    if not values:
        return None
    stmt = select(ExternalId).where(
        ExternalId.media_type == MediaType.BOOK,
        ExternalId.provider.in_(ISBN_KEYS),
        ExternalId.external_id.in_(values),
    )
    if except_media_id is not None:
        stmt = stmt.where(ExternalId.media_id != except_media_id)
    return await session.scalar(stmt.limit(1))


def _duplicate(found: ExternalId) -> JSONResponse:
    """``409`` in the standard error envelope, with the existing book's id in ``details``."""
    return error_response(
        409,
        "conflict",
        "A book with this ISBN already exists",
        details={"media_id": found.media_id, "isbn": found.external_id},
    )


async def fetch_cover(images: ImageCache | None, url: str) -> MediaImage | str:
    """The cover row for ``url``, or the reason it could not be cached (a ``str``).

    With caching switched off the URL is kept without a download, as provider covers are kept.
    """
    if images is None:
        return MediaImage(kind=ImageKind.COVER, url=url, provider="manual")
    try:
        local = await images.fetch(url)
    except Exception as exc:  # any fetch or validation failure only costs the cover
        logger.info("Manual cover %s not saved: %s", url, exc)
        return f"The cover could not be saved ({exc})"
    return MediaImage(kind=ImageKind.COVER, url=url, local_path=local, provider="manual")


async def cache_cover(
    images: ImageCache | None, url: str, warnings: list[str], what: str = "book"
) -> MediaImage | None:
    """Cache the cover through the image pipeline; a failure is a warning, never an error.

    ``what`` names the item in the warning (books and manual series share this).
    """
    cover = await fetch_cover(images, url)
    if isinstance(cover, str):
        warnings.append(f"{cover}; the {what} was created without it")
        return None
    return cover


async def _author_credits(session: AsyncSession, names: list[str]) -> list[MediaCredit]:
    credits: list[MediaCredit] = []
    for name in names:
        creator = await session.scalar(
            select(Creator).where(Creator.kind == CreatorKind.PERSON, Creator.name == name)
        )
        if creator is None:
            creator = Creator(kind=CreatorKind.PERSON, name=name)
            session.add(creator)
        credits.append(MediaCredit(creator=creator, role=CreditRole.AUTHOR, is_main=True))
    return credits


async def find_manual_book(session: AsyncSession, body: ManualBookIn) -> Media | None:
    """A book added by hand with the same title, authors and page count, if one exists.

    Used by backup restores: a manual book without an ISBN has nothing else to match on, so a
    restore onto the same installation reuses it instead of creating a second copy.
    """
    candidates = await session.scalars(
        select(Media).where(
            Media.source == MediaSource.MANUAL,
            Media.media_type == MediaType.BOOK,
            func.lower(Media.title) == body.title.lower(),
        )
    )
    wanted = sorted(name.casefold() for name in body.authors)
    for media in candidates:
        names = sorted(
            c.creator.name.casefold() for c in media.credits if c.role is CreditRole.AUTHOR
        )
        if media.unit_count == body.page_count and names == wanted:
            return media
    return None


async def add_manual_media(
    session: AsyncSession,
    body: ManualBookIn,
    images: ImageCache | None,
    warnings: list[str],
) -> Media:
    """Build the book in ``session`` (flushed, not committed); used by the endpoint and restores.

    The caller checks for duplicate ISBNs first. A cover that cannot be cached is appended to
    ``warnings`` and the book is created without it.
    """
    keys = isbn_keys(body)
    media = Media(
        media_type=MediaType.BOOK,
        release_status=ReleaseStatus.FINISHED,  # a book is a finished work (see docs/books.md)
        title=body.title,
        subtitle=body.subtitle,
        publisher=body.publisher,
        language=body.language,
        edition=body.edition,
        description=body.description,
        unit_count=body.page_count,
        start_date=date(body.year, 1, 1) if body.year else None,
        source=MediaSource.MANUAL,
    )
    media.external_ids = [
        ExternalId(media_type=MediaType.BOOK, provider=key, external_id=value)
        for key, value in keys.items()
    ]
    media.credits = await _author_credits(session, body.authors)
    if body.cover_url:
        cover = await cache_cover(images, body.cover_url, warnings)
        if cover is not None:
            media.images = [cover]
    session.add(media)
    await session.flush()
    return media


async def create_manual_book(
    session: AsyncSession, images: ImageCache | None, body: ManualBookIn
) -> ManualMediaOut | JSONResponse:
    """Create the book, or ``409`` (with the existing media id) when an ISBN is already known."""
    if body.media_type is not MediaType.BOOK:
        raise HTTPException(
            status_code=422,
            detail="Adding by hand is only supported for books for now (media_type must be book)",
        )
    found = await _find_isbn(session, set(isbn_keys(body).values()))
    if found is not None:
        return _duplicate(found)

    warnings: list[str] = []
    try:
        media = await add_manual_media(session, body, images, warnings)
        media_id = media.id
        await session.commit()
    except IntegrityError:
        # Another request stored the same ISBN between the check and the insert.
        await session.rollback()
        again = await _find_isbn(session, set(isbn_keys(body).values()))
        if again is not None:
            return _duplicate(again)
        return error_response(409, "conflict", "A book with this ISBN already exists")
    return ManualMediaOut(
        id=media_id, media_type=MediaType.BOOK, title=body.title, warnings=warnings
    )
