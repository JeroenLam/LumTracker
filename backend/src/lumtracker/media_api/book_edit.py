"""Editing the metadata of any book, manual or provider-sourced (issue #121).

``PATCH /api/media/{id}/book``. Every check runs before anything is written, so a refused request
changes nothing (as ``patch_manual_series``). A field the request changes is *pinned*
(``media.pinned_fields``, see ``aggregation/pins.py``): the provider refresh keeps the stored
value. ``reset`` hands fields back to the providers: it unpins them, and the route refreshes a
provider-sourced book. A book added by hand has no provider, so ``reset`` is refused for it.

Only a field whose value actually changes is pinned, so a client that sends the whole form back
does not pin everything. ISBNs are one edition: sending either one rewrites the pair from what was
sent (see ``isbn_keys_of``).
"""

from __future__ import annotations

from datetime import date
from typing import Self

from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.images import ImageCache
from lumtracker.aggregation.matching import isbn13_of
from lumtracker.aggregation.pins import PINNABLE_FIELDS, PINNED_ATTRIBUTES, pinned_fields
from lumtracker.media_api.manual import (
    ISBN_KEYS,
    _author_credits,
    _clean_isbn,
    _duplicate,
    _find_isbn,
    clean_authors,
    clean_cover_url,
    clean_language,
    fetch_cover,
    isbn_keys_of,
)
from lumtracker.models import (
    CreditRole,
    ExternalId,
    ImageKind,
    Media,
    MediaImage,
    MediaSource,
    MediaTitle,
    MediaType,
    TitleKind,
)


def _blank_to_none(value: object) -> object:
    if isinstance(value, str):
        return value.strip() or None
    return value


def _pin_name(field_name: str) -> str:
    """The pinnable name of a request field (``cover_url`` pins ``cover``)."""
    return "cover" if field_name == "cover_url" else field_name


class BookPatch(BaseModel):
    """Changes to a book. Use ``model_fields_set``: an omitted field is unchanged.

    A field sent as ``null`` (or blank) clears it, where the field allows that. ``title`` cannot be
    cleared. ``authors`` takes the full list (``null`` or ``[]`` clears it). ``reset`` lists fields
    to hand back to the providers; a field cannot be edited and reset in the same request.
    """

    title: str | None = Field(default=None, max_length=512)
    subtitle: str | None = Field(default=None, max_length=512)
    publisher: str | None = Field(default=None, max_length=256)
    language: str | None = Field(default=None, max_length=16)
    edition: str | None = Field(default=None, max_length=256)
    description: str | None = Field(default=None, max_length=20000)
    authors: list[str] | None = None
    year: int | None = Field(default=None, ge=1, le=9999)
    page_count: int | None = Field(default=None, ge=1)
    isbn10: str | None = Field(default=None, max_length=32)
    isbn13: str | None = Field(default=None, max_length=32)
    cover_url: str | None = Field(default=None, max_length=1024)
    reset: list[str] = Field(default_factory=list)

    @field_validator(
        "title",
        "subtitle",
        "publisher",
        "language",
        "edition",
        "description",
        "cover_url",
        "isbn10",
        "isbn13",
        mode="before",
    )
    @classmethod
    def _blank_to_null(cls, value: object) -> object:
        return _blank_to_none(value)

    @field_validator("title", mode="before")
    @classmethod
    def _strip_title(cls, value: object) -> object:
        return value.strip() if isinstance(value, str) else value

    @field_validator("authors", mode="before")
    @classmethod
    def _authors(cls, value: object) -> object:
        if value is None:
            return []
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

    @field_validator("reset", mode="before")
    @classmethod
    def _reset_null(cls, value: object) -> object:
        return [] if value is None else value

    @field_validator("reset")
    @classmethod
    def _reset_names(cls, value: list[str]) -> list[str]:
        unknown = [name for name in value if name not in PINNABLE_FIELDS]
        if unknown:
            raise ValueError(f"Unknown field(s) to reset: {', '.join(unknown)}")
        return list(dict.fromkeys(value))

    @model_validator(mode="after")
    def _consistent(self) -> Self:
        sent = self.model_fields_set
        if "title" in sent and not self.title:
            raise ValueError("A book needs a title")
        if self.isbn10 and self.isbn13 and isbn13_of(self.isbn10) != self.isbn13:
            raise ValueError("The ISBN-10 and ISBN-13 are not the same edition")
        edited = {_pin_name(name) for name in sent if name != "reset"}
        clash = sorted(name for name in self.reset if name in edited)
        if clash:
            raise ValueError(f"A field cannot be edited and reset in one request: {clash[0]}")
        return self


def _current_scalar(media: Media, name: str) -> object:
    """The stored value of a scalar pin, in the API's terms (``year``, ``page_count``)."""
    if name == "year":
        return media.start_date.year if media.start_date else None
    if name == "page_count":
        return media.unit_count
    return getattr(media, name)


def _store_scalar(media: Media, name: str, value: object) -> None:
    if name == "year":
        media.start_date = date(value, 1, 1) if isinstance(value, int) else None
    elif name == "page_count":
        media.unit_count = value if isinstance(value, int) else None
    else:
        setattr(media, name, value)


def _isbn_pair(body: BookPatch) -> dict[str, str]:
    """The ISBN numbers a PATCH stores: the sent ones, the other form derived from them."""
    sent = body.model_fields_set
    if "isbn10" in sent and "isbn13" in sent:
        return isbn_keys_of(body.isbn10, body.isbn13)
    if "isbn10" in sent:
        return isbn_keys_of(body.isbn10, None)
    return isbn_keys_of(None, body.isbn13)


def _rename_english_title(media: Media, title: str) -> None:
    """The title the book shows, and its English title row, follow the edit."""
    media.title = title
    english = [t for t in media.titles if t.kind is TitleKind.ENGLISH]
    for row in english:
        row.title = title
    if not english:
        media.titles.append(MediaTitle(kind=TitleKind.ENGLISH, title=title, language="en"))


def _write_isbns(media: Media, keys: dict[str, str]) -> None:
    """Make the stored ISBN external ids exactly ``keys``; rows are updated, not recreated."""
    rows = {e.provider: e for e in media.external_ids if e.provider in ISBN_KEYS}
    for key in ISBN_KEYS:
        row = rows.get(key)
        value = keys.get(key)
        if value is None and row is not None:
            media.external_ids.remove(row)
        elif value is not None and row is None:
            media.external_ids.append(
                ExternalId(media_type=MediaType.BOOK, provider=key, external_id=value)
            )
        elif value is not None and row is not None:
            row.external_id = value


async def patch_book(
    session: AsyncSession, images: ImageCache | None, media_id: int, body: BookPatch
) -> JSONResponse | bool:
    """Apply ``body`` to a book and commit. Returns ``True`` when a provider refresh is due.

    ``404`` unknown media, ``422`` not a book, ``422`` reset on a book added by hand, ``409`` an
    ISBN another book owns (with its id), ``422`` a cover that cannot be cached. Nothing is written
    before every check has passed.
    """
    media = await session.get(Media, media_id)
    if media is None:
        raise HTTPException(status_code=404, detail="Media not found")
    if media.media_type is not MediaType.BOOK:
        raise HTTPException(status_code=422, detail="Only books can be changed this way")
    manual = media.source is MediaSource.MANUAL
    if body.reset and manual:
        raise HTTPException(
            status_code=422,
            detail="A book added by hand has no provider to hand fields back to; "
            "edit the fields instead",
        )

    sent = body.model_fields_set
    edited: set[str] = set()

    # Checks. Each one compares with what is stored, so an unchanged value is not pinned.
    scalars = [
        n for n in PINNED_ATTRIBUTES if n in sent and getattr(body, n) != _current_scalar(media, n)
    ]

    new_authors: list[str] | None = None
    if "authors" in sent:
        wanted = body.authors or []
        stored = sorted(
            c.creator.name.casefold() for c in media.credits if c.role is CreditRole.AUTHOR
        )
        if stored != sorted(n.casefold() for n in wanted):
            new_authors = wanted

    isbn_keys: dict[str, str] | None = None
    if "isbn10" in sent or "isbn13" in sent:
        keys = _isbn_pair(body)
        stored_keys = {
            e.provider: e.external_id for e in media.external_ids if e.provider in ISBN_KEYS
        }
        if keys != stored_keys:
            found = await _find_isbn(session, set(keys.values()), except_media_id=media.id)
            if found is not None:
                return _duplicate(found)
            isbn_keys = keys
            edited.update(key for key in ISBN_KEYS if keys.get(key) != stored_keys.get(key))

    clear_cover = False
    new_cover: MediaImage | None = None
    if "cover_url" in sent:
        stored_covers = {i.url for i in media.images if i.kind is ImageKind.COVER}
        wanted_covers = {body.cover_url} if body.cover_url else set()
        if stored_covers != wanted_covers:
            if body.cover_url is None:
                clear_cover = True
            else:
                fetched = await fetch_cover(images, body.cover_url)
                if isinstance(fetched, str):
                    raise HTTPException(status_code=422, detail=f"{fetched}; the book is unchanged")
                new_cover = fetched

    # Writes.
    for name in scalars:
        _store_scalar(media, name, getattr(body, name))
        edited.add(name)
    if "title" in scalars:
        _rename_english_title(media, body.title or "")
    if new_authors is not None:
        wanted_keys = {n.casefold() for n in new_authors}
        kept = [
            c
            for c in media.credits
            if c.role is not CreditRole.AUTHOR or c.creator.name.casefold() in wanted_keys
        ]
        have = {c.creator.name.casefold() for c in kept if c.role is CreditRole.AUTHOR}
        media.credits = kept + await _author_credits(
            session, [n for n in new_authors if n.casefold() not in have]
        )
        edited.add("authors")
    if isbn_keys is not None:
        _write_isbns(media, isbn_keys)
    if clear_cover or new_cover is not None:
        media.images = [i for i in media.images if i.kind is not ImageKind.COVER] + (
            [new_cover] if new_cover is not None else []
        )
        edited.add("cover")

    pins = (pinned_fields(media) | edited) - set(body.reset)
    media.pinned_fields = [name for name in PINNABLE_FIELDS if name in pins]
    await session.commit()
    return not manual and bool(body.reset)
