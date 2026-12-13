"""MangaDex provider: manga metadata and per-chapter release data.

Metadata and tracking only. Nothing here fetches chapter pages or images. API docs:
https://api.mangadex.org/docs/ (documented limit: about 5 requests/second per client).
"""

from __future__ import annotations

import re
import uuid
from collections.abc import Mapping
from datetime import UTC, datetime
from typing import Any, ClassVar

import httpx

from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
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
    TagDTO,
    TitleDTO,
    UnitInfo,
    alternate_titles,
)
from lumtracker.providers.errors import NotFound, ProviderError
from lumtracker.providers.registry import register_provider
from lumtracker.providers.sources.mangaupdates import series_id_from_short

API_BASE = "https://api.mangadex.org"
COVER_BASE = "https://uploads.mangadex.org/covers"
SITE_BASE = "https://mangadex.org/title"

ALL_RATINGS = ("safe", "suggestive", "erotica", "pornographic")
DEFAULT_RATINGS = ("safe", "suggestive")
ADULT_RATINGS = frozenset({"erotica", "pornographic"})

FEED_PAGE_SIZE = 500
#: Hard stop for the chapter feed loop (500 * 40 = 20k chapters) so a misbehaving server
#: that keeps claiming more results cannot make us loop forever.
MAX_FEED_PAGES = 40
MAX_SEARCH_LIMIT = 100
#: Rows read for the newest chapter (ordered by chapter, newest first): one page is plenty
#: because several scanlation groups per chapter still leave many distinct numbers.
LATEST_PAGE_SIZE = 100
KEEP_RELEASES = 10
MAX_CHAPTER = 9999.0

_STATUS: dict[Any, ReleaseStatus] = {
    "ongoing": ReleaseStatus.RELEASING,
    "completed": ReleaseStatus.FINISHED,
    "hiatus": ReleaseStatus.HIATUS,
    "cancelled": ReleaseStatus.CANCELLED,
}
_FORMAT_BY_LANGUAGE: dict[Any, MediaFormat] = {
    "ko": MediaFormat.MANHWA,
    "zh": MediaFormat.MANHUA,
    "zh-hk": MediaFormat.MANHUA,
}
_COUNTRY_BY_LANGUAGE: dict[Any, str] = {"ja": "JP", "ko": "KR", "zh": "CN", "zh-hk": "HK"}
#: ``attributes.links`` keys that carry an id for another provider.
_LINK_PROVIDERS = {
    "al": "anilist",
    "mal": "mal",
    "kt": "kitsu",
    "ap": "animeplanet",
    "mu": "mangaupdates",
    "nu": "novelupdates",
}
_PLAIN_ID = re.compile(r"^[A-Za-z0-9_-]+$")
_NUMERIC = re.compile(r"^\d+$")


def _split(value: Any, default: tuple[str, ...]) -> tuple[str, ...]:
    if value is None:
        return default
    items = value.split(",") if isinstance(value, str) else list(value)
    cleaned = tuple(dict.fromkeys(str(i).strip().lower() for i in items if str(i).strip()))
    return cleaned or default


def _valid_id(external_id: str) -> str | None:
    """Canonical lowercase UUID, or ``None`` if ``external_id`` is not a UUID."""
    try:
        return str(uuid.UUID(external_id.strip()))
    except (ValueError, AttributeError):
        return None


def _pick(mapping: Any) -> str | None:
    """Pick the English entry of a ``{lang: text}`` map, else the first non-empty one."""
    if not isinstance(mapping, dict):
        return None
    if isinstance(mapping.get("en"), str) and mapping["en"].strip():
        return str(mapping["en"]).strip()
    for value in mapping.values():
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def _clean_description(text: str | None) -> str | None:
    """Lightly strip markdown: trailing ``---`` link sections, links, emphasis."""
    if not text:
        return None
    text = re.split(r"\n\s*(?:---+|\*\*\*+)\s*(?:\n|$)", text, maxsplit=1)[0]
    text = re.sub(r"\[([^\]]+)\]\([^)]*\)", r"\1", text)
    text = re.sub(r"(\*\*|__|~~)", "", text)
    text = text.replace("\r\n", "\n").strip()
    return text or None


def _parse_dt(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _relationships(item: Mapping[str, Any], kind: str) -> list[Mapping[str, Any]]:
    rels = item.get("relationships")
    if not isinstance(rels, list):
        return []
    return [r for r in rels if isinstance(r, dict) and r.get("type") == kind]


def _cover_file(item: Mapping[str, Any]) -> str | None:
    for rel in _relationships(item, "cover_art"):
        name = (rel.get("attributes") or {}).get("fileName")
        if isinstance(name, str) and name:
            return name
    return None


@register_provider
class MangaDexProvider(MetadataProvider):
    """Manga from MangaDex, including a deduplicated per-chapter release feed."""

    name: ClassVar[str] = "mangadex"
    display_name: ClassVar[str] = "MangaDex"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset({MediaType.MANGA}),
        has_units=True,
        has_schedule=True,
        has_images=True,
        has_latest_chapter=True,
        options=("languages", "content_ratings"),
    )

    def __init__(
        self,
        options: Mapping[str, Any] | None = None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(options)
        self._languages = _split(self.options.get("languages"), ("en",))
        wanted = _split(self.options.get("content_ratings"), DEFAULT_RATINGS)
        self._ratings = tuple(r for r in wanted if r in ALL_RATINGS) or DEFAULT_RATINGS
        self._http = ProviderHttpClient(
            self.name,
            base_url=API_BASE,
            rate_limiter=RateLimiter(5, 1.0),
            cache=TTLCache(ttl=600),
            transport=transport,
        )

    # -- search ---------------------------------------------------------------------

    async def search(
        self, query: str, media_type: MediaType, *, limit: int = 20
    ) -> list[SearchResult]:
        self.require_support(media_type)
        params: dict[str, Any] = {
            "title": query,
            "limit": min(max(limit, 1), MAX_SEARCH_LIMIT),
            "includes[]": ["cover_art"],
            "contentRating[]": list(self._ratings),
            "order[relevance]": "desc",
        }
        data = await self._http.get_json("/manga", params=params)
        try:
            return [self._to_search_result(item) for item in data.get("data", [])][:limit]
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ProviderError("unexpected MangaDex search response", provider=self.name) from exc

    def _to_search_result(self, item: Mapping[str, Any]) -> SearchResult:
        attrs = item.get("attributes") or {}
        manga_id = str(item["id"])
        cover = _cover_file(item)
        year = attrs.get("year")
        return SearchResult(
            provider=self.name,
            external_id=manga_id,
            media_type=MediaType.MANGA,
            title=self._main_title(attrs),
            titles=self._alternate_titles(attrs),
            format=_FORMAT_BY_LANGUAGE.get(attrs.get("originalLanguage"), MediaFormat.MANGA),
            year=year if isinstance(year, int) else None,
            cover_url=f"{COVER_BASE}/{manga_id}/{cover}.256.jpg" if cover else None,
            description=_clean_description(_pick(attrs.get("description"))),
            url=f"{SITE_BASE}/{manga_id}",
        )

    @classmethod
    def _alternate_titles(cls, attrs: Mapping[str, Any]) -> tuple[TitleDTO, ...]:
        """english / romaji / native titles from ``title`` and ``altTitles`` (per language code).

        Same classification as the details mapping (:meth:`_title_kind`): ``en`` is english,
        ``*-ro`` is romaji, the work's original language is native. The first one found wins.
        """
        original = attrs.get("originalLanguage")
        maps = [attrs.get("title") or {}, *(attrs.get("altTitles") or [])]
        found: dict[TitleKind, str] = {}
        for mapping in maps:
            if not isinstance(mapping, dict):
                continue
            for lang, text in mapping.items():
                if isinstance(text, str) and text.strip() and isinstance(lang, str):
                    found.setdefault(cls._title_kind(lang, original), text.strip())
        return alternate_titles(
            romaji=found.get(TitleKind.ROMAJI),
            english=found.get(TitleKind.ENGLISH),
            native=found.get(TitleKind.NATIVE),
        )

    @staticmethod
    def _main_title(attrs: Mapping[str, Any]) -> str:
        title = _pick(attrs.get("title"))
        if title:
            return title
        for alt in attrs.get("altTitles") or []:
            title = _pick(alt)
            if title:
                return title
        return "Untitled"

    # -- details --------------------------------------------------------------------

    async def get(self, external_id: str, media_type: MediaType) -> MediaDetails:
        self.require_support(media_type)
        manga_id = _valid_id(external_id)
        if manga_id is None:
            raise NotFound(f"invalid MangaDex id {external_id!r}", provider=self.name)
        payload = await self._http.get_json(
            f"/manga/{manga_id}", params={"includes[]": ["cover_art", "author", "artist"]}
        )
        try:
            return self._to_details(payload["data"])
        except (KeyError, TypeError, ValueError, AttributeError) as exc:
            raise ProviderError("unexpected MangaDex manga response", provider=self.name) from exc

    def _to_details(self, item: Mapping[str, Any]) -> MediaDetails:
        attrs = item.get("attributes") or {}
        manga_id = str(item["id"])
        language = attrs.get("originalLanguage")
        title = self._main_title(attrs)

        main = attrs.get("title") or {}
        titles = [
            TitleDTO(kind=self._title_kind(lang, language), title=text, language=lang)
            for lang, text in main.items()
            if isinstance(text, str) and text.strip()
        ]
        for alt in attrs.get("altTitles") or []:
            for lang, text in alt.items():
                if isinstance(text, str) and text.strip():
                    titles.append(
                        TitleDTO(kind=self._title_kind(lang, language), title=text, language=lang)
                    )
        titles = list(dict.fromkeys(titles))

        genres: list[str] = []
        tags: list[TagDTO] = []
        for tag in attrs.get("tags") or []:
            tag_attrs = tag.get("attributes") or {}
            tag_name = _pick(tag_attrs.get("name"))
            if not tag_name:
                continue
            group = tag_attrs.get("group")
            if group == "genre":
                genres.append(tag_name)
            else:
                tags.append(TagDTO(name=tag_name, category=group))

        credits = self._credits(item)
        cover = _cover_file(item)
        images = (
            (ImageDTO(kind=ImageKind.COVER, url=f"{COVER_BASE}/{manga_id}/{cover}"),)
            if cover
            else ()
        )
        rating = attrs.get("contentRating")
        return MediaDetails(
            provider=self.name,
            external_id=manga_id,
            media_type=MediaType.MANGA,
            title=title,
            format=_FORMAT_BY_LANGUAGE.get(language, MediaFormat.MANGA),
            release_status=_STATUS.get(attrs.get("status")),
            titles=tuple(titles),
            description=_clean_description(_pick(attrs.get("description"))),
            unit_count=self._int_or_none(attrs.get("lastChapter")),
            volume_count=self._int_or_none(attrs.get("lastVolume")),
            country_of_origin=_COUNTRY_BY_LANGUAGE.get(language),
            is_adult=rating in ADULT_RATINGS,
            genres=tuple(genres),
            tags=tuple(tags),
            credits=tuple(credits),
            images=images,
            cross_references=self._cross_references(attrs.get("links")),
            url=f"{SITE_BASE}/{manga_id}",
        )

    @staticmethod
    def _title_kind(lang: str, original_language: str | None) -> TitleKind:
        if lang == "en":
            return TitleKind.ENGLISH
        if lang.endswith("-ro"):
            return TitleKind.ROMAJI
        if lang == original_language:
            return TitleKind.NATIVE
        return TitleKind.SYNONYM

    @staticmethod
    def _int_or_none(value: Any) -> int | None:
        return int(value) if isinstance(value, str) and _NUMERIC.match(value) else None

    @staticmethod
    def _credits(item: Mapping[str, Any]) -> list[CreditDTO]:
        credits: dict[tuple[str, CreditRole], CreditDTO] = {}
        for kind, role in (("author", CreditRole.AUTHOR), ("artist", CreditRole.ARTIST)):
            for rel in _relationships(item, kind):
                name = (rel.get("attributes") or {}).get("name")
                if isinstance(name, str) and name.strip():
                    credits.setdefault(
                        (name, role),
                        CreditDTO(
                            name=name.strip(),
                            kind=CreatorKind.PERSON,
                            role=role,
                            is_main=role is CreditRole.AUTHOR,
                        ),
                    )
        return list(credits.values())

    @staticmethod
    def _cross_references(links: Any) -> dict[str, str]:
        refs: dict[str, str] = {}
        if not isinstance(links, dict):
            return refs
        for key, provider in _LINK_PROVIDERS.items():
            value = links.get(key)
            if not isinstance(value, str) or not _PLAIN_ID.match(value):
                continue
            if provider == "mangaupdates":
                # The API wants the numeric id; the site's short id is that number in base 36.
                value = series_id_from_short(value) or ""
            if value:
                refs[provider] = value
        return refs

    # -- units ----------------------------------------------------------------------

    async def get_units(self, external_id: str, media_type: MediaType) -> list[UnitInfo]:
        self.require_support(media_type)
        manga_id = _valid_id(external_id)
        if manga_id is None:
            raise NotFound(f"invalid MangaDex id {external_id!r}", provider=self.name)

        chapters: dict[float, tuple[datetime | None, str | None]] = {}
        offset = 0
        for _ in range(MAX_FEED_PAGES):
            page = await self._http.get_json(
                f"/manga/{manga_id}/feed",
                params={
                    "limit": FEED_PAGE_SIZE,
                    "offset": offset,
                    "order[chapter]": "asc",
                    "translatedLanguage[]": list(self._languages),
                    "contentRating[]": list(ALL_RATINGS),
                    "includeFutureUpdates": "0",
                },
            )
            try:
                rows = page.get("data") or []
                total = int(page.get("total") or 0)
                for row in rows:
                    self._merge_chapter(chapters, row.get("attributes") or {})
            except (KeyError, TypeError, ValueError, AttributeError) as exc:
                raise ProviderError(
                    "unexpected MangaDex feed response", provider=self.name
                ) from exc
            offset += len(rows)
            if not rows or offset >= total:
                break

        return [
            UnitInfo(kind=UnitKind.CHAPTER, number=number, title=title, released_at=released)
            for number, (released, title) in sorted(chapters.items())
        ]

    @staticmethod
    def _merge_chapter(
        chapters: dict[float, tuple[datetime | None, str | None]], attrs: Mapping[str, Any]
    ) -> None:
        raw = attrs.get("chapter")
        try:
            number = 0.0 if raw is None else float(raw)
        except (TypeError, ValueError):
            return
        if number < 0:
            return
        released = _parse_dt(attrs.get("publishAt"))
        title = attrs.get("title")
        title = title.strip() if isinstance(title, str) and title.strip() else None
        if number not in chapters:
            chapters[number] = (released, title)
            return
        old_released, old_title = chapters[number]
        if released is not None and (old_released is None or released < old_released):
            old_released = released
        chapters[number] = (old_released, old_title or title)

    async def latest_chapter(self, external_id: str, media_type: MediaType) -> LatestChapter | None:
        """Highest chapter number in the feed (newest first, one entry per number).

        Used as the fallback when MangaUpdates has no match. Chapters without a number
        (one-shots), chapter 0 and unparseable numbers are ignored; a decimal such as
        ``12.5`` is kept. ``None`` when the feed has no numbered chapter.
        """
        self.require_support(media_type)
        manga_id = _valid_id(external_id)
        if manga_id is None:
            raise NotFound(f"invalid MangaDex id {external_id!r}", provider=self.name)
        page = await self._http.get_json(
            f"/manga/{manga_id}/feed",
            params={
                "limit": LATEST_PAGE_SIZE,
                "order[chapter]": "desc",
                "translatedLanguage[]": list(self._languages),
                "contentRating[]": list(ALL_RATINGS),
                "includeFutureUpdates": "0",
            },
        )
        dates: dict[float, datetime | None] = {}
        try:
            for row in page.get("data") or []:
                attrs = row.get("attributes") or {}
                try:
                    number = float(attrs["chapter"])
                except (KeyError, TypeError, ValueError):
                    continue  # no number: a one-shot or extra
                if not 1 <= number <= MAX_CHAPTER:  # chapter 0, nan, inf, nonsense
                    continue
                released = _parse_dt(attrs.get("publishAt"))
                current = dates.get(number)
                if number not in dates or (
                    released is not None and (current is None or released < current)
                ):
                    dates[number] = released
        except (TypeError, AttributeError) as exc:
            raise ProviderError("unexpected MangaDex feed response", provider=self.name) from exc
        if not dates:
            return None
        newest = max(dates)
        recent = sorted(dates.items(), reverse=True)[:KEEP_RELEASES]
        return LatestChapter(
            provider=self.name,
            number=newest,
            released_at=dates[newest],
            releases=tuple(ChapterRelease(number=n, released_at=d) for n, d in recent),
        )

    async def aclose(self) -> None:
        await self._http.aclose()
