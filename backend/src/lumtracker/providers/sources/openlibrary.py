"""Open Library provider: books (search by title or ISBN, works, editions, covers).

Open Library (https://openlibrary.org) is a free, open catalogue of books. No key is needed;
it asks API users to identify themselves with a ``User-Agent`` and to stay polite, so requests
are limited to one per second and cached for 24 hours.

Ids: ``external_id`` is the **work** key (``OL45883W``), not an edition. A work is the book as
an idea ("Dune"); its *editions* carry the page count, ISBNs, publisher and publish date, so
``get`` also reads ``/works/{id}/editions.json`` and picks one edition deterministically (see
:func:`pick_edition`). The ISBNs of that edition are returned as ``cross_references``
(``isbn10`` / ``isbn13``), which aggregation stores as external ids.

The response shapes parsed here are hand-written from the documented API; they were not
recorded against the live service (see ``docs/providers/openlibrary.md``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any, ClassVar

import httpx
from pydantic import ValidationError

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
from lumtracker.providers.dto import (
    CreditDTO,
    ImageDTO,
    MediaDetails,
    SearchResult,
    TitleDTO,
)
from lumtracker.providers.errors import NotFound, ProviderError
from lumtracker.providers.registry import register_provider

API_BASE = "https://openlibrary.org"
COVERS_BASE = "https://covers.openlibrary.org/b/id"
USER_AGENT = "LumTracker (self-hosted book tracker)"
MAX_SEARCH_LIMIT = 50
CACHE_TTL = 24 * 3600.0
#: Editions read per work (one page). Enough to find one with pages and ISBNs.
EDITION_PAGE_SIZE = 50
#: Authors looked up per work (one request each); the rest are dropped.
MAX_AUTHORS = 5
MAX_GENRES = 10
MAX_PAGES = 20000
SEARCH_FIELDS = "key,title,subtitle,author_name,first_publish_year,cover_i,isbn"
#: ISBNs kept per search hit (the API lists every edition's); enough to match a Google volume.
MAX_SEARCH_ISBNS = 60

_WORK_ID = re.compile(r"^OL\d+W$")
_AUTHOR_KEY = re.compile(r"^/authors/(OL\d+A)$")
_ISBN = re.compile(r"^(?:\d{9}[\dXx]|\d{13})$")
_MAPPING_ERRORS = (ValidationError, KeyError, TypeError, ValueError, AttributeError)
_CONTRIBUTION = re.compile(r"^(?P<name>.+?)\s*\((?P<role>translator|illustrator)s?\)\s*$", re.I)
_SEPARATOR = re.compile(r"\r?\n\s*-{5,}.*", re.S)
_MONTHS = {
    m: i
    for i, m in enumerate(
        ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"), 1
    )
}
#: Subjects that say nothing about the content (library bookkeeping and program tags).
_NOISE_SUBJECTS = frozenset(
    {
        "accessible book",
        "protected daisy",
        "in library",
        "lending library",
        "large type books",
        "open library staff picks",
        "overdrive",
        "reading level-grade 11",
        "reading level-grade 12",
        "internet archive wishlist",
        "long now manual for civilization",
    }
)
#: ISO 639-2/B (what Open Library uses) to the short codes used on ``media.language``.
_LANGUAGES = {
    "eng": "en",
    "fre": "fr",
    "ger": "de",
    "dut": "nl",
    "spa": "es",
    "ita": "it",
    "por": "pt",
    "rus": "ru",
    "jpn": "ja",
    "chi": "zh",
    "kor": "ko",
    "pol": "pl",
    "swe": "sv",
    "dan": "da",
    "nor": "no",
    "fin": "fi",
    "lat": "la",
    "cze": "cs",
    "gre": "el",
    "heb": "he",
    "ara": "ar",
    "tur": "tr",
}


def _number(value: Any, default: float, low: float, high: float) -> float:
    """A numeric option clamped to ``[low, high]``; anything unusable gives ``default``."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return default
    try:
        parsed = float(value)
    except ValueError:
        return default
    return min(max(parsed, low), high)


def normalize_isbn(query: str) -> str | None:
    """The bare ISBN (digits, final ``X`` upper-cased) when ``query`` is one, else ``None``.

    Hyphens and spaces are allowed (``978-0-441-17271-9``). Only the shape is checked (10 or 13
    digits); an invalid check digit simply finds nothing at Open Library.
    """
    text = re.sub(r"(?<=\d)[\s-]+(?=[\dXx])", "", query.strip())
    text = re.sub(r"^isbn[:\s]*", "", text, flags=re.I)
    return text.upper() if _ISBN.match(text) else None


def work_id(value: str) -> str:
    """``OL45883W`` from a bare id or a ``/works/OL45883W`` key; :class:`NotFound` otherwise."""
    text = value.strip().rsplit("/", 1)[-1].upper()
    if not _WORK_ID.match(text):
        raise NotFound(f"invalid Open Library work id {value!r}", provider="openlibrary")
    return text


def cover_url(cover_id: Any, size: str = "L") -> str | None:
    """The cover image URL for an Open Library cover id; ``None`` for a missing id (or ``-1``)."""
    if isinstance(cover_id, bool) or not isinstance(cover_id, int) or cover_id <= 0:
        return None
    return f"{COVERS_BASE}/{cover_id}-{size}.jpg"


def clean_description(value: Any) -> str | None:
    """A description given as text or ``{"type": ..., "value": ...}``, without OL's footer."""
    if isinstance(value, Mapping):
        value = value.get("value")
    if not isinstance(value, str):
        return None
    text = _SEPARATOR.sub("", value).replace("\r\n", "\n").strip()
    return text or None


def clean_subjects(subjects: Any) -> list[str]:
    """Subjects as genres: trimmed, deduplicated (case-insensitive), no structured or noise tags.

    ``place:``/``person:``/``time:`` style subjects, library bookkeeping tags and very long
    phrases are dropped; at most :data:`MAX_GENRES` are kept, in the order Open Library gives.
    """
    if not isinstance(subjects, list):
        return []
    seen: set[str] = set()
    out: list[str] = []
    for raw in subjects:
        if not isinstance(raw, str):
            continue
        text = " ".join(raw.split())
        key = text.casefold()
        if not text or len(text) > 40 or ":" in text or key in _NOISE_SUBJECTS or key in seen:
            continue
        seen.add(key)
        out.append(text)
    return out[:MAX_GENRES]


def parse_publish_date(value: Any) -> date | None:
    """``"1965"``, ``"August 1965"``, ``"Aug 12, 1965"`` or ``"1965-08-12"`` as a date.

    A year alone becomes 1 January, a month 1st of that month. Anything else gives ``None``.
    """
    if not isinstance(value, str):
        return None
    text = value.strip()
    if m := re.fullmatch(r"(\d{4})-(\d{2})-(\d{2})", text):
        try:
            return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError:
            return None
    year_match = re.search(r"\b(1[0-9]{3}|20[0-9]{2})\b", text)
    if year_match is None:
        return None
    year = int(year_match[1])
    month_match = re.search(r"\b([A-Za-z]{3})[a-z]*\b", text)
    month = _MONTHS.get(month_match[1].lower(), 1) if month_match else 1
    day_match = re.search(r"\b(\d{1,2})\b(?!\d)", text.replace(year_match[1], " "))
    day = int(day_match[1]) if day_match and month_match else 1
    try:
        return date(year, month, day)
    except ValueError:
        return date(year, month, 1)


def _strings(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [v.strip() for v in value if isinstance(v, str) and v.strip()]


def _language_code(edition: Mapping[str, Any]) -> str | None:
    """The first language of an edition as a short code (``eng`` -> ``en``)."""
    langs = edition.get("languages")
    if not isinstance(langs, list):
        return None
    for lang in langs:
        key = lang.get("key") if isinstance(lang, Mapping) else None
        if isinstance(key, str) and key.startswith("/languages/"):
            code = key.rsplit("/", 1)[-1].lower()
            if code:
                return code
    return None


def _pages(edition: Mapping[str, Any]) -> int | None:
    value = edition.get("number_of_pages")
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    pages = int(value)
    return pages if 0 < pages <= MAX_PAGES else None


def pick_edition(
    editions: Sequence[Mapping[str, Any]], language: str | None = "eng"
) -> Mapping[str, Any] | None:
    """The edition whose page count, ISBNs and publisher are used for the work.

    Ranking (first difference wins): language equals the preferred one (an edition with no
    language beats a foreign one), has a page count, has an ISBN-13, has an ISBN-10, has a
    publisher; ties go to the lowest edition key, so the result never depends on the order the
    API happened to list them in.
    """
    wanted = language.lower() if language else None

    def rank(edition: Mapping[str, Any]) -> tuple[int, int, int, int, int, str]:
        code = _language_code(edition)
        lang = 1 if wanted is None else 2 if code == wanted else 1 if code is None else 0
        return (
            -lang,
            0 if _pages(edition) else 1,
            0 if _strings(edition.get("isbn_13")) else 1,
            0 if _strings(edition.get("isbn_10")) else 1,
            0 if _strings(edition.get("publishers")) else 1,
            str(edition.get("key") or "~"),
        )

    usable = [e for e in editions if isinstance(e, Mapping)]
    return min(usable, key=rank, default=None)


@register_provider
class OpenLibraryProvider(MetadataProvider):
    """Books from Open Library, keyed by work id."""

    name: ClassVar[str] = "openlibrary"
    display_name: ClassVar[str] = "Open Library"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.BOOK}),
        has_units=False,
        has_schedule=False,
        has_images=True,
        default_priority=100,
        options=("timeout_seconds", "retries", "deadline_seconds", "language"),
    )

    def __init__(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(options)
        lang = self.options.get("language")
        #: Preferred edition language, ISO 639-2 (``eng``); ``None`` accepts any.
        self._language: str | None = (
            lang.strip().lower() if isinstance(lang, str) and lang.strip() else "eng"
        )
        self._http = ProviderHttpClient(
            self.name,
            base_url=API_BASE,
            user_agent=USER_AGENT,
            # Open Library asks for politeness (a few requests per second at most for
            # identified clients); one per second and a 24 h cache keeps a refresh cheap.
            rate_limiter=RateLimiter(1, 1.0),
            cache=TTLCache(ttl=CACHE_TTL),
            transport=transport,
            timeout=_number(self.options.get("timeout_seconds"), 15.0, 1.0, 120.0),
            retries=int(_number(self.options.get("retries"), 2, 0, 6)),
            deadline=_number(self.options.get("deadline_seconds"), 25.0, 5.0, 300.0),
        )

    # -- search ---------------------------------------------------------------------

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        text = query.strip()
        if not text:
            return []
        isbn = normalize_isbn(text)
        data = await self._http.get_json(
            "/search.json",
            params={
                "q": f"isbn:{isbn}" if isbn else text,
                "fields": SEARCH_FIELDS,
                "limit": min(max(limit, 1), MAX_SEARCH_LIMIT),
            },
        )
        try:
            docs = data.get("docs") or []
            results: dict[str, SearchResult] = {}
            for doc in docs:
                hit = self._to_search_result(doc)
                if hit is not None:
                    results.setdefault(hit.external_id, hit)
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                "unexpected Open Library search response", provider=self.name
            ) from exc
        return list(results.values())[:limit]

    def _to_search_result(self, doc: Mapping[str, Any]) -> SearchResult | None:
        title = str(doc.get("title") or "").strip()
        key = str(doc.get("key") or "").rsplit("/", 1)[-1]
        if not title or not _WORK_ID.match(key):
            return None
        authors = _strings(doc.get("author_name"))
        year = doc.get("first_publish_year")
        subtitle = str(doc.get("subtitle") or "").strip()
        description = " - ".join(
            p for p in (f"by {', '.join(authors[:3])}" if authors else "", subtitle) if p
        )
        return SearchResult(
            provider=self.name,
            external_id=key,
            media_type=MediaType.BOOK,
            title=title,
            year=year if isinstance(year, int) and not isinstance(year, bool) else None,
            cover_url=cover_url(doc.get("cover_i"), "M"),
            description=description or None,
            url=f"{API_BASE}/works/{key}",
            authors=tuple(authors),
            isbns=tuple(
                dict.fromkeys(
                    i for i in (normalize_isbn(x) for x in _strings(doc.get("isbn"))) if i
                )
            )[:MAX_SEARCH_ISBNS],
        )

    # -- details --------------------------------------------------------------------

    async def _work(self, key: str) -> Mapping[str, Any]:
        data = await self._http.get_json(f"/works/{key}.json")
        if isinstance(data, Mapping):
            kind = data.get("type")
            type_key = kind.get("key") if isinstance(kind, Mapping) else None
            if type_key == "/type/redirect" and isinstance(data.get("location"), str):
                # A merged duplicate: follow once to the surviving work.
                target = work_id(str(data["location"]))
                data = await self._http.get_json(f"/works/{target}.json")
            elif type_key == "/type/delete":
                raise NotFound(f"Open Library work {key} was deleted", provider=self.name)
        if not isinstance(data, Mapping) or not data.get("title"):
            raise ProviderError("unexpected Open Library work response", provider=self.name)
        return data

    async def _editions(self, key: str) -> list[Mapping[str, Any]]:
        """Editions of the work; a failure only costs the edition data."""
        try:
            data = await self._http.get_json(
                f"/works/{key}/editions.json", params={"limit": EDITION_PAGE_SIZE}
            )
        except ProviderError:
            return []
        entries = data.get("entries") if isinstance(data, Mapping) else None
        return [e for e in entries or [] if isinstance(e, Mapping)]

    async def _author_names(self, work: Mapping[str, Any]) -> list[str]:
        """Names of the work's authors; a failed lookup skips that author."""
        names: list[str] = []
        for entry in (work.get("authors") or [])[:MAX_AUTHORS]:
            author = entry.get("author") if isinstance(entry, Mapping) else None
            raw = author.get("key") if isinstance(author, Mapping) else None
            match = _AUTHOR_KEY.match(raw) if isinstance(raw, str) else None
            if match is None:
                continue
            try:
                data = await self._http.get_json(f"/authors/{match[1]}.json")
            except ProviderError:
                continue
            name = ""
            if isinstance(data, Mapping):
                name = str(data.get("name") or data.get("personal_name") or "").strip()
            if name and name not in names:
                names.append(name)
        return names

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        key = work_id(external_id)
        work = await self._work(key)
        editions = await self._editions(key)
        authors = await self._author_names(work)
        try:
            return self._to_details(key, work, pick_edition(editions, self._language), authors)
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                "unexpected Open Library work response", provider=self.name
            ) from exc

    def _to_details(
        self,
        key: str,
        work: Mapping[str, Any],
        edition: Mapping[str, Any] | None,
        authors: Sequence[str],
    ) -> MediaDetails:
        edition = edition or {}
        title = str(work["title"]).strip()
        titles = [TitleDTO(kind=TitleKind.ENGLISH, title=title)]
        edition_title = str(edition.get("title") or "").strip()
        if edition_title and edition_title != title:
            titles.append(TitleDTO(kind=TitleKind.SYNONYM, title=edition_title))
        isbn13 = next(iter(_strings(edition.get("isbn_13"))), None)
        isbn10 = next(iter(_strings(edition.get("isbn_10"))), None)
        cross = {
            ns: isbn.replace("-", "").upper()
            for ns, isbn in (("isbn13", isbn13), ("isbn10", isbn10))
            if isbn
        }
        covers = [c for c in (work.get("covers") or []) if cover_url(c)]
        covers += [c for c in (edition.get("covers") or []) if cover_url(c)]
        image = cover_url(covers[0]) if covers else None
        series = next(iter(_strings(edition.get("series"))), None)
        description = clean_description(work.get("description"))
        if series:
            # Open Library has no addressable series object, so no relation can be built;
            # the series name is kept in the text instead.
            description = "\n\n".join(p for p in (description, f"Series: {series}") if p)
        publisher = next(iter(_strings(edition.get("publishers"))), None)
        language = _language_code(edition)
        edition_name = ", ".join(
            p
            for p in (
                str(edition.get("edition_name") or "").strip(),
                str(edition.get("physical_format") or "").strip(),
            )
            if p
        )
        subtitle = str(work.get("subtitle") or edition.get("subtitle") or "").strip()
        return MediaDetails(
            provider=self.name,
            external_id=key,
            media_type=MediaType.BOOK,
            title=title,
            release_status=ReleaseStatus.FINISHED,
            titles=tuple(titles),
            description=description,
            start_date=parse_publish_date(work.get("first_publish_date"))
            or parse_publish_date(edition.get("publish_date")),
            unit_count=_pages(edition),
            genres=tuple(clean_subjects(work.get("subjects"))),
            credits=self._credits(authors, edition),
            images=(ImageDTO(kind=ImageKind.COVER, url=image),) if image else (),
            cross_references=cross,
            url=f"{API_BASE}/works/{key}",
            subtitle=subtitle or None,
            publisher=publisher,
            language=_LANGUAGES.get(language, language) if language else None,
            edition=edition_name or None,
        )

    @staticmethod
    def _credits(authors: Sequence[str], edition: Mapping[str, Any]) -> tuple[CreditDTO, ...]:
        credits: dict[tuple[str, CreditRole], CreditDTO] = {}
        for name in authors:
            credits.setdefault(
                (name, CreditRole.AUTHOR),
                CreditDTO(name=name, kind=CreatorKind.PERSON, role=CreditRole.AUTHOR, is_main=True),
            )
        for line in _strings(edition.get("contributions")):
            match = _CONTRIBUTION.match(line)
            if match is None:
                continue
            role = CreditRole(match["role"].lower())
            name = match["name"].strip()
            credits.setdefault(
                (name, role), CreditDTO(name=name, kind=CreatorKind.PERSON, role=role)
            )
        return tuple(credits.values())

    async def aclose(self) -> None:
        await self._http.aclose()
