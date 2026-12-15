"""Google Books provider (books, richer metadata than Open Library).

Reads the public Google Books API v1 (``https://www.googleapis.com/books/v1``): search with
``GET /volumes?q=...`` and details with ``GET /volumes/{id}``. It works without a key at a low
shared quota; an optional key (``providers.googlebooks.api_key`` /
``LUMTRACKER_PROVIDERS__GOOGLEBOOKS__API_KEY``) is sent as the ``key`` query parameter and
raises the quota. The key is wrapped in a :class:`~pydantic.SecretStr`, kept out of cache keys
and scrubbed from every log line and error message by the shared HTTP client.

Mapping of ``volumeInfo`` (see ``docs/providers/googlebooks.md``): title, subtitle, authors
(credits), publisher, ``publishedDate`` (``YYYY``, ``YYYY-MM`` or a full date), description (HTML
turned into text), ISBN-10 / ISBN-13 (``cross_references`` ``isbn10`` / ``isbn13``), page count
(``unit_count``; 0 or missing gives ``None``), categories (genres), cover and language.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from datetime import date
from typing import Any, ClassVar
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

import httpx
from pydantic import SecretStr, ValidationError

from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaType,
    ReleaseStatus,
    TitleKind,
)
from lumtracker.providers.base import MetadataProvider, ProviderCapabilities
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache
from lumtracker.providers.dto import CreditDTO, ImageDTO, MediaDetails, SearchResult, TitleDTO
from lumtracker.providers.errors import NotFound, ProviderError, RateLimited
from lumtracker.providers.registry import register_provider

BASE_URL = "https://www.googleapis.com/books/v1"
WEB_URL = "https://books.google.com/books"
USER_AGENT = "LumTracker (self-hosted media tracker; https://github.com/JeroenLam/LumTracker)"
#: The API returns at most 40 volumes per request.
MAX_RESULTS = 40
SEARCH_CACHE_TTL = 30 * 60.0
VOLUME_CACHE_TTL = 6 * 3600.0
#: Zoom used when a cover only exists as a (tiny) thumbnail link; the API accepts 0-6.
COVER_ZOOM = "2"

_ID = re.compile(r"[A-Za-z0-9_-]{1,40}")
_ISBN = re.compile(r"(?:\d[\s-]?){9}[\dXx]|(?:\d[\s-]?){12}\d")
_BREAKS = re.compile(r"<\s*(?:br|/p|/div|/li|/h[1-6])\s*/?\s*>", re.IGNORECASE)
_TAG = re.compile(r"<[^>]+>")
_BLANKS = re.compile(r"[ \t\r\f\v]+")
_NEWLINES = re.compile(r"\s*\n\s*(?:\n\s*)*")
_DATE = re.compile(r"(\d{4})(?:-(\d{1,2}))?(?:-(\d{1,2}))?")
#: Image link names from largest to smallest; the last two are thumbnails.
_COVER_ORDER = ("extraLarge", "large", "medium", "small", "thumbnail", "smallThumbnail")
_THUMBNAILS = frozenset({"thumbnail", "smallThumbnail"})
_MAPPING_ERRORS = (ValidationError, KeyError, TypeError, ValueError, AttributeError)

_HINT = (
    "set providers.googlebooks.api_key (LUMTRACKER_PROVIDERS__GOOGLEBOOKS__API_KEY) "
    "for a higher quota"
)


def _as_mapping(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _text(value: Any) -> str | None:
    return value.strip() or None if isinstance(value, str) else None


def html_to_text(value: Any) -> str | None:
    """Plain text of a Google Books description (it carries ``<br>``, ``<p>``, ``<b>``...)."""
    text = _text(value)
    if text is None:
        return None
    text = _BREAKS.sub("\n", text)
    text = html.unescape(_TAG.sub("", text)).replace("\xa0", " ")
    text = _NEWLINES.sub("\n", _BLANKS.sub(" ", text)).strip()
    return text or None


def parse_published(value: Any) -> date | None:
    """``publishedDate``: ``YYYY``, ``YYYY-MM`` or ``YYYY-MM-DD``; missing parts become 1."""
    text = _text(value)
    match = _DATE.fullmatch(text) if text else None
    if match is None:
        return None
    year, month, day = int(match[1]), int(match[2] or 1), int(match[3] or 1)
    try:
        return date(year, month, day)
    except ValueError:
        return None


def cover_url(image_links: Mapping[str, Any]) -> str | None:
    """The best cover link: https, without the page-curl effect, thumbnails zoomed up."""
    for name in _COVER_ORDER:
        raw = _text(image_links.get(name))
        if raw is None:
            continue
        parts = urlsplit(raw.replace("http://", "https://", 1))
        query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k != "edge"]
        if name in _THUMBNAILS:
            query = [(k, v) for k, v in query if k != "zoom"] + [("zoom", COVER_ZOOM)]
        return urlunsplit(parts._replace(query=urlencode(query)))
    return None


def split_categories(categories: Any) -> tuple[str, ...]:
    """Genres from ``["Fiction / Science Fiction / General", ...]``: split, trimmed, distinct."""
    seen: dict[str, str] = {}
    for raw in _as_list(categories):
        for part in (_text(raw) or "").split("/"):
            name = part.strip()
            if name and name.casefold() != "general":
                seen.setdefault(name.casefold(), name)
    return tuple(seen.values())


def isbn_query(query: str) -> str | None:
    """The bare ISBN when ``query`` is one (hyphens and spaces allowed), else ``None``."""
    text = query.strip()
    if _ISBN.fullmatch(text):
        return re.sub(r"[\s-]", "", text).upper()
    return None


def _isbns(info: Mapping[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}
    for raw in _as_list(info.get("industryIdentifiers")):
        ident = _as_mapping(raw)
        number = _text(ident.get("identifier"))
        key = {"ISBN_10": "isbn10", "ISBN_13": "isbn13"}.get(str(ident.get("type")))
        if number and key:
            out.setdefault(key, re.sub(r"[\s-]", "", number).upper())
    return out


def _pages(info: Mapping[str, Any]) -> int | None:
    for field in ("pageCount", "printedPageCount"):
        value = info.get(field)
        if isinstance(value, int) and not isinstance(value, bool) and value > 0:
            return value
    return None


def _author_names(info: Mapping[str, Any]) -> tuple[str, ...]:
    """Author names in the order given, blanks and repeats dropped."""
    names = (_text(a) for a in _as_list(info.get("authors")))
    return tuple(dict.fromkeys(n for n in names if n))


@register_provider
class GoogleBooksProvider(MetadataProvider):
    """Books from the Google Books API v1. An API key is optional."""

    name: ClassVar[str] = "googlebooks"
    display_name: ClassVar[str] = "Google Books"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.BOOK}),
        requires_api_key=False,
        options=("api_key", "language"),
    )

    def __init__(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(options)
        raw = self.options.get("api_key")
        key = raw if isinstance(raw, SecretStr) else SecretStr(str(raw or ""))
        secret = key.get_secret_value().strip()
        self._has_key = bool(secret)
        # Keep the secret masked even if the options mapping is ever logged.
        self.options = {**self.options, "api_key": key}
        self._http = ProviderHttpClient(
            self.name,
            base_url=BASE_URL,
            user_agent=USER_AGENT,
            rate_limiter=RateLimiter(2, 1.0),
            cache=TTLCache(ttl=SEARCH_CACHE_TTL),
            default_params={"key": secret} if secret else None,
            secrets=(secret,) if secret else (),
            auth_statuses=(401, 403),
            auth_error=(
                "Google Books refused the request (HTTP 403): the API key is invalid, restricted "
                "or over quota; check providers.googlebooks.api_key"
                if secret
                else f"Google Books refused the request (HTTP 403): the keyless quota is "
                f"probably used up; {_HINT}"
            ),
            transport=transport,
        )

    # -- helpers ---------------------------------------------------------------------

    async def _get(self, url: str, params: Mapping[str, Any] | None = None, ttl: float = 0) -> Any:
        try:
            payload = await self._http.request_json(
                "GET", url, params=params, cache_ttl=ttl or None
            )
        except RateLimited as exc:
            hint = "" if self._has_key else f"; {_HINT}"
            raise RateLimited(
                f"Google Books rate limit or quota reached{hint}",
                provider=self.name,
                retry_after=exc.retry_after,
            ) from exc
        if not isinstance(payload, Mapping):
            raise ProviderError("Google Books response is not an object", provider=self.name)
        return payload

    # -- search ----------------------------------------------------------------------

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        text = query.strip()
        if not text:
            return []
        isbn = isbn_query(text)
        params: dict[str, Any] = {
            # An ISBN becomes ``isbn:``; text (also with intitle:/inauthor:) is passed through.
            "q": f"isbn:{isbn}" if isbn else text,
            "printType": "books",
            "maxResults": min(max(limit, 1), MAX_RESULTS),
        }
        language = _text(self.options.get("language"))
        if language:
            params["langRestrict"] = language
        payload = await self._get("/volumes", params, SEARCH_CACHE_TTL)
        results: list[SearchResult] = []
        for raw in _as_list(payload.get("items")):
            hit = self._search_result(_as_mapping(raw))
            if hit is not None and all(r.external_id != hit.external_id for r in results):
                results.append(hit)
            if len(results) >= limit:
                break
        return results

    def _search_result(self, item: Mapping[str, Any]) -> SearchResult | None:
        volume_id = _text(item.get("id"))
        info = _as_mapping(item.get("volumeInfo"))
        title = _text(info.get("title"))
        if volume_id is None or title is None:
            return None  # an unusable hit is skipped rather than failing the whole search
        published = parse_published(info.get("publishedDate"))
        return SearchResult(
            provider=self.name,
            external_id=volume_id,
            media_type=MediaType.BOOK,
            title=title,
            year=published.year if published else None,
            cover_url=cover_url(_as_mapping(info.get("imageLinks"))),
            description=html_to_text(info.get("description")),
            url=f"{WEB_URL}?id={volume_id}",
            authors=_author_names(info),
            isbns=tuple(_isbns(info).values()),
        )

    # -- details ---------------------------------------------------------------------

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        if not _ID.fullmatch(external_id):
            raise NotFound(f"invalid Google Books id {external_id!r}", provider=self.name)
        payload = await self._get(f"/volumes/{external_id}", None, VOLUME_CACHE_TTL)
        try:
            return self._details(payload, external_id)
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                "unexpected Google Books volume response", provider=self.name
            ) from exc

    def _details(self, item: Mapping[str, Any], requested_id: str) -> MediaDetails:
        info = _as_mapping(item.get("volumeInfo"))
        title = _text(info.get("title"))
        if title is None:
            raise NotFound(f"Google Books volume {requested_id} has no title", provider=self.name)
        volume_id = _text(item.get("id")) or requested_id
        published = parse_published(info.get("publishedDate"))
        language = _text(info.get("language"))
        rating = info.get("averageRating")
        score = (
            float(rating) * 20
            if isinstance(rating, int | float) and not isinstance(rating, bool) and 0 < rating <= 5
            else None
        )
        cover = cover_url(_as_mapping(info.get("imageLinks")))
        return MediaDetails(
            provider=self.name,
            external_id=volume_id,
            media_type=MediaType.BOOK,
            title=title,
            titles=(
                TitleDTO(
                    kind=TitleKind.ENGLISH
                    if (language or "").startswith("en")
                    else TitleKind.NATIVE,
                    title=title,
                    language=language,
                ),
            ),
            subtitle=_text(info.get("subtitle")),
            publisher=_text(info.get("publisher")),
            language=language,
            description=html_to_text(info.get("description")),
            start_date=published,
            release_status=(
                None
                if published is None
                else ReleaseStatus.FINISHED
                if published <= date.today()
                else ReleaseStatus.NOT_YET_RELEASED
            ),
            unit_count=_pages(info),
            average_score=score,
            genres=split_categories(info.get("categories")),
            credits=tuple(
                CreditDTO(name=name, kind=CreatorKind.PERSON, role=CreditRole.AUTHOR, is_main=True)
                for name in _author_names(info)
            ),
            images=(ImageDTO(kind=ImageKind.COVER, url=cover),) if cover else (),
            cross_references=_isbns(info),
            url=f"{WEB_URL}?id={volume_id}",
        )

    async def aclose(self) -> None:
        await self._http.aclose()
