"""MangaUpdates provider: manga search, details and the newest released chapter.

MangaUpdates (https://www.mangaupdates.com, API ``https://api.mangaupdates.com/v1``) tracks
scanlation and licensed releases. Public reads need no key. Its value for LumTracker is the
*latest released chapter* of a manga that is still running, which AniList/MAL do not know and
MangaDex only reveals once a series has finished (``capabilities.has_latest_chapter``).

Ids: the API numbers series with large integers (``series_id``); the site URLs use the same
number in base 36 (``/series/pb3dh4i/...``). ``external_id`` is always the numeric id as a
string. The shapes parsed here are hand-written from the documented API; they were not
recorded against the live service (see ``docs/providers/mangaupdates.md``).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from datetime import UTC, date, datetime
from typing import Any, ClassVar

import httpx
from pydantic import ValidationError

from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    ReleaseStatus,
    TitleKind,
)
from lumtracker.providers.base import MetadataProvider, ProviderCapabilities
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache
from lumtracker.providers.dto import (
    ChapterRelease,
    CreditDTO,
    ImageDTO,
    LatestChapter,
    MediaDetails,
    SearchResult,
    TitleDTO,
    alternate_titles,
)
from lumtracker.providers.errors import NotFound, ProviderError
from lumtracker.providers.registry import register_provider

API_BASE = "https://api.mangaupdates.com/v1"
SITE_BASE = "https://www.mangaupdates.com"
USER_AGENT = "LumTracker (self-hosted anime/manga tracker; https://github.com/JeroenLam/LumTracker)"
MAX_SEARCH_LIMIT = 50
#: Releases fetched per series (one page, newest first); enough to see the newest chapters
#: and to spot volume-restart numbering without paging through a long history.
RELEASE_PAGE_SIZE = 100
#: How many distinct recent chapters are kept in :attr:`LatestChapter.releases`.
KEEP_RELEASES = 10
#: Chapter numbers above this are not chapters (a year, a page count, a typo).
MAX_CHAPTER = 9999.0
SEARCH_CACHE_TTL = 3600.0
SERIES_CACHE_TTL = 1800.0

_FORMAT: dict[str, MediaFormat] = {
    "manga": MediaFormat.MANGA,
    "manhwa": MediaFormat.MANHWA,
    "manhua": MediaFormat.MANHUA,
    "novel": MediaFormat.NOVEL,
    "oel": MediaFormat.MANGA,
    "filipino": MediaFormat.MANGA,
    "indonesian": MediaFormat.MANGA,
    "thai": MediaFormat.MANGA,
    "vietnamese": MediaFormat.MANGA,
    "malaysian": MediaFormat.MANGA,
}
_COUNTRY: dict[str, str] = {"manga": "JP", "manhwa": "KR", "manhua": "CN"}
_ADULT_GENRES = frozenset({"adult", "hentai"})

_NUMBER = re.compile(r"\d+(?:\.\d+)?")
_VOLUME_WORD = re.compile(r"\bvol(?:ume)?\.?\s*\d+(?:\.\d+)?", re.IGNORECASE)
_PARENTHETICAL = re.compile(r"\([^)]*\)|\[[^\]]*\]")
_ONE_SHOT = re.compile(r"one[\s-]?shot", re.IGNORECASE)
_HTML_BREAK = re.compile(r"<\s*br\s*/?\s*>", re.IGNORECASE)
_HTML_TAG = re.compile(r"<[^>]+>")
_CHAPTER_COUNT = re.compile(r"(\d+)\s+chapters?\s*\(\s*complete", re.IGNORECASE)
_MAPPING_ERRORS = (ValidationError, KeyError, TypeError, ValueError, AttributeError)


def _number(value: Any, default: float, low: float, high: float) -> float:
    """A numeric option clamped to ``[low, high]``; anything unusable gives ``default``."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return default
    try:
        parsed = float(value)
    except ValueError:
        return default
    return min(max(parsed, low), high)


def series_id_from_short(value: str) -> str | None:
    """The numeric series id behind a site URL id (base 36), ``None`` when it is not one.

    ``pb3dh4i`` is how the website writes a series; the API wants the number. All-digit input
    is already numeric and returned unchanged.
    """
    text = value.strip().lower()
    if not text.isascii() or not text.isalnum():
        return None
    if text.isdigit():
        return text
    return str(int(text, 36))


def parse_chapter_numbers(raw: Any) -> list[float]:
    """The chapter numbers named by a release's ``chapter`` text (empty: not a numbered chapter).

    Handles ``"1123"``, decimals (``"12.5"``), ranges and lists (``"10-11"``, ``"10, 11"``: every
    number counts, the highest wins later), prefixes (``"c.12"``, ``"Chapter 12"``) and trailing
    notes (``"12 (end)"``). One-shots, extras, ``0`` and numbers that cannot be chapters give
    nothing, and a volume mention (``"Vol.3"``) is never read as a chapter.
    """
    if not isinstance(raw, str | int | float) or isinstance(raw, bool):
        return []
    text = _PARENTHETICAL.sub(" ", str(raw))
    if _ONE_SHOT.search(text):
        return []
    text = _VOLUME_WORD.sub(" ", text)
    return [n for n in (float(m) for m in _NUMBER.findall(text)) if 1 <= n <= MAX_CHAPTER]


def _volume(raw: Any) -> str | None:
    """A release's volume as comparable text (``"3"``), or ``None`` when it has none."""
    if not isinstance(raw, str | int) or isinstance(raw, bool):
        return None
    numbers = _NUMBER.findall(str(raw))
    return numbers[0] if numbers else None


def _clean_description(text: Any) -> str | None:
    if not isinstance(text, str):
        return None
    text = _HTML_TAG.sub("", _HTML_BREAK.sub("\n", text)).replace("\r\n", "\n").strip()
    return text or None


def _parse_date(value: Any) -> datetime | None:
    """``"2026-12-10"`` or an RFC 3339 timestamp as an aware UTC datetime."""
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        try:
            parsed = datetime.combine(date.fromisoformat(text[:10]), datetime.min.time())
        except ValueError:
            return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _record_id(record: Mapping[str, Any]) -> str:
    series_id = record["series_id"]
    if isinstance(series_id, bool) or not isinstance(series_id, int | str):
        raise TypeError("series_id")
    text = str(series_id)
    if not text.isascii() or not text.isdigit():
        raise ValueError("series_id")
    return text


def _release_status(status: Any) -> ReleaseStatus | None:
    """The status of a ``"110 Chapters (Ongoing)"``-style text; the first keyword wins."""
    if not isinstance(status, str):
        return None
    text = status.lower()
    for keyword, mapped in (
        ("hiatus", ReleaseStatus.HIATUS),
        ("cancel", ReleaseStatus.CANCELLED),
        ("discontinued", ReleaseStatus.CANCELLED),
        ("ongoing", ReleaseStatus.RELEASING),
        ("complete", ReleaseStatus.FINISHED),
    ):
        if keyword in text:
            return mapped
    return None


@register_provider
class MangaUpdatesProvider(MetadataProvider):
    """Manga from MangaUpdates, with the highest released chapter number."""

    name: ClassVar[str] = "mangaupdates"
    display_name: ClassVar[str] = "MangaUpdates"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA}),
        has_units=False,
        has_schedule=False,
        has_images=True,
        has_latest_chapter=True,
        # Fills gaps only: AniList, MangaDex and Jikan describe a work better, while the
        # latest chapter is picked by its own field group (``latest_chapter``).
        default_priority=130,
        options=("timeout_seconds", "retries", "deadline_seconds"),
    )

    def __init__(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(options)
        self._http = ProviderHttpClient(
            self.name,
            base_url=API_BASE,
            user_agent=USER_AGENT,
            # No documented limit; stay at one request per second (a refresh of one series
            # costs two requests) and cache what is fetched.
            rate_limiter=RateLimiter(1, 1.0),
            cache=TTLCache(ttl=SERIES_CACHE_TTL),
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
        if not query.strip():
            return []
        per_page = min(max(limit, 1), MAX_SEARCH_LIMIT)
        data = await self._http.post_json(
            "/series/search",
            {"search": query.strip(), "page": 1, "perpage": per_page},
            cache=True,
            cache_ttl=SEARCH_CACHE_TTL,
        )
        try:
            results = [
                self._to_search_result(hit["record"], hit.get("hit_title"))
                for hit in data.get("results") or []
            ]
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                "unexpected MangaUpdates search response", provider=self.name
            ) from exc
        return results[:limit]

    def _to_search_result(self, record: Mapping[str, Any], hit_title: Any) -> SearchResult:
        series_id = _record_id(record)
        year = self._year(record.get("year"))
        kind = str(record.get("type") or "").lower()
        return SearchResult(
            provider=self.name,
            external_id=series_id,
            media_type=MediaType.MANGA,
            title=str(record["title"]).strip(),
            titles=alternate_titles(english=str(record["title"])),
            format=_FORMAT.get(kind, MediaFormat.OTHER if kind else None),
            year=year,
            cover_url=self._cover(record),
            description=_clean_description(record.get("description")),
            url=self._url(record, series_id),
        )

    @staticmethod
    def _year(value: Any) -> int | None:
        text = str(value or "").strip()[:4]
        return int(text) if text.isascii() and text.isdigit() and len(text) == 4 else None

    @staticmethod
    def _cover(record: Mapping[str, Any]) -> str | None:
        image = record.get("image")
        urls = image.get("url") if isinstance(image, dict) else None
        if isinstance(urls, dict):
            for key in ("original", "thumb"):
                if isinstance(urls.get(key), str) and urls[key]:
                    return str(urls[key])
        return None

    @staticmethod
    def _url(record: Mapping[str, Any], series_id: str) -> str:
        url = record.get("url")
        return url if isinstance(url, str) and url else f"{SITE_BASE}/series/{series_id}"

    # -- details --------------------------------------------------------------------

    @staticmethod
    def _check_id(external_id: str) -> str:
        text = external_id.strip()
        if not text.isascii() or not text.isdigit():
            raise NotFound(f"invalid MangaUpdates id {external_id!r}", provider="mangaupdates")
        return text

    async def _series(self, external_id: str) -> Mapping[str, Any]:
        series_id = self._check_id(external_id)
        data = await self._http.get_json(f"/series/{series_id}")
        if not isinstance(data, dict) or "series_id" not in data:
            raise ProviderError("unexpected MangaUpdates series response", provider=self.name)
        return data

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        item = await self._series(external_id)
        try:
            return self._to_details(item)
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                "unexpected MangaUpdates series response", provider=self.name
            ) from exc

    def _to_details(self, item: Mapping[str, Any]) -> MediaDetails:
        series_id = _record_id(item)
        title = str(item["title"]).strip()
        kind = str(item.get("type") or "").lower()
        titles = [TitleDTO(kind=TitleKind.ENGLISH, title=title)]
        for alias in item.get("associated") or []:
            text = alias.get("title") if isinstance(alias, dict) else None
            if isinstance(text, str) and text.strip():
                titles.append(TitleDTO(kind=TitleKind.SYNONYM, title=text.strip()))
        genres = [
            str(g["genre"]).strip()
            for g in item.get("genres") or []
            if isinstance(g, dict) and str(g.get("genre") or "").strip()
        ]
        cover = self._cover(item)
        status = item.get("status")
        complete = _CHAPTER_COUNT.search(status) if isinstance(status, str) else None
        return MediaDetails(
            provider=self.name,
            external_id=series_id,
            media_type=MediaType.MANGA,
            title=title,
            format=_FORMAT.get(kind, MediaFormat.OTHER if kind else None),
            release_status=_release_status(status),
            titles=tuple(dict.fromkeys(titles)),
            description=_clean_description(item.get("description")),
            # MangaUpdates only knows the year, and a chapter total only once complete.
            unit_count=int(complete.group(1)) if complete else None,
            country_of_origin=_COUNTRY.get(kind),
            is_adult=any(g.casefold() in _ADULT_GENRES for g in genres),
            genres=tuple(genres),
            credits=self._credits(item),
            images=(ImageDTO(kind=ImageKind.COVER, url=cover),) if cover else (),
            url=self._url(item, series_id),
        )

    @staticmethod
    def _credits(item: Mapping[str, Any]) -> tuple[CreditDTO, ...]:
        credits: dict[tuple[str, CreditRole], CreditDTO] = {}
        for author in item.get("authors") or []:
            if not isinstance(author, dict):
                continue
            name = str(author.get("name") or "").strip()
            role = CreditRole.ARTIST if author.get("type") == "Artist" else CreditRole.AUTHOR
            if name:
                credits.setdefault(
                    (name, role),
                    CreditDTO(
                        name=name,
                        kind=CreatorKind.PERSON,
                        role=role,
                        is_main=role is CreditRole.AUTHOR,
                    ),
                )
        return tuple(credits.values())

    # -- latest chapter -------------------------------------------------------------

    async def latest_chapter(self, external_id: str, media_type: MediaType) -> LatestChapter | None:
        """Highest released chapter number of a series, with dates when the release list has them.

        The series record carries the site's own ``latest_chapter``; the release list (one
        row per scanlation group) is read for decimals, the date and a sanity check. When the
        releases show *volume-restart numbering* (the same chapter number in several volumes)
        no single number can be trusted and ``None`` is returned. A failing release list only
        costs the date and the decimals.
        """
        self.require_support(media_type)
        item = await self._series(external_id)
        try:
            series_id = _record_id(item)
            site_latest = self._site_latest(item.get("latest_chapter"))
            title = str(item["title"]).strip()
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                "unexpected MangaUpdates series response", provider=self.name
            ) from exc
        try:
            rows = await self._release_rows(series_id, title)
        except ProviderError:
            rows = []
        by_number, restarted = self._distinct_chapters(rows)
        if restarted:
            return None
        best = max(by_number, default=None)
        number = max((n for n in (site_latest, best) if n is not None), default=None)
        if number is None:
            return None
        released = by_number.get(number)
        if released is None and number == site_latest:
            stamp = item.get("last_updated")
            released = _parse_date(stamp.get("as_rfc3339")) if isinstance(stamp, dict) else None
        recent = sorted(by_number.items(), reverse=True)[:KEEP_RELEASES]
        return LatestChapter(
            provider=self.name,
            number=number,
            released_at=released,
            releases=tuple(ChapterRelease(number=n, released_at=d) for n, d in recent),
        )

    @staticmethod
    def _site_latest(value: Any) -> float | None:
        if isinstance(value, bool) or not isinstance(value, int | float):
            return None
        return float(value) if 1 <= value <= MAX_CHAPTER else None

    async def _release_rows(self, series_id: str, title: str) -> list[Mapping[str, Any]]:
        """Release records of this series (the release search is by text, so filter by id)."""
        data = await self._http.post_json(
            "/releases/search",
            {
                "search": title,
                "search_type": "series",
                "include_metadata": True,
                "page": 1,
                "perpage": RELEASE_PAGE_SIZE,
            },
            cache=True,
            cache_ttl=SERIES_CACHE_TTL,
        )
        try:
            rows = []
            for hit in data.get("results") or []:
                meta = (hit.get("metadata") or {}).get("series") or {}
                if str(meta.get("series_id")) == series_id:
                    rows.append(hit["record"])
            return rows
        except _MAPPING_ERRORS as exc:
            raise ProviderError(
                "unexpected MangaUpdates releases response", provider=self.name
            ) from exc

    @staticmethod
    def _distinct_chapters(
        rows: list[Mapping[str, Any]],
    ) -> tuple[dict[float, datetime | None], bool]:
        """Release rows folded to ``{chapter number: earliest date}`` and a restart flag.

        A number seen in two different volumes means every volume restarts at chapter 1, so the
        highest number would be the length of one volume, not the series.
        """
        dates: dict[float, datetime | None] = {}
        volumes: dict[float, set[str]] = {}
        for row in rows:
            released = _parse_date(row.get("release_date"))
            volume = _volume(row.get("volume"))
            for number in parse_chapter_numbers(row.get("chapter")):
                if volume is not None:
                    volumes.setdefault(number, set()).add(volume)
                current = dates.get(number)
                if number not in dates or (
                    released is not None and (current is None or released < current)
                ):
                    dates[number] = released
        restarted = any(len(seen) > 1 for seen in volumes.values())
        return dates, restarted

    async def aclose(self) -> None:
        await self._http.aclose()
