"""BoardGameGeek source for adding games (XML API 2).

Board games are not :class:`~lumtracker.models.media.Media`, so this is a small interface of its
own instead of a metadata provider in the media registry: :meth:`BggClient.search` and
:meth:`BggClient.get`. It reuses the shared :class:`~lumtracker.providers.client.ProviderHttpClient`
(retry, backoff, deadline, cache, rate limit, ``bypass_caches``) and the provider error types
(``ProviderError``, ``NotFound``, ``ProviderConfigError``, ...), so callers map failures exactly
like for other providers. See ``docs/providers/bgg.md``.

BGG now requires a registered application and an access token (``Authorization: Bearer``); the
token is ``providers.bgg.token`` / ``LUMTRACKER_PROVIDERS__BGG__TOKEN``. Without it, or when BGG
answers 401/403, calls raise :class:`ProviderConfigError`; creating games by hand keeps working.
The XML shapes parsed here are hand-written from the documented API, not recorded.
"""

from __future__ import annotations

import html
import re
from collections.abc import Mapping
from typing import Any
from xml.etree.ElementTree import Element, ParseError

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from pydantic import BaseModel, ConfigDict, SecretStr

from lumtracker.config import Settings, get_settings
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache
from lumtracker.providers.errors import NotFound, ProviderConfigError, ProviderError

PROVIDER = "bgg"
BASE_URL = "https://boardgamegeek.com/xmlapi2"
USER_AGENT = (
    "LumTracker (self-hosted media and game tracker; https://github.com/JeroenLam/LumTracker)"
)
SEARCH_CACHE_TTL = 3600.0
THING_CACHE_TTL = 6 * 3600.0
MAX_XML_BYTES = 2_000_000

CONFIG_HELP = (
    "BoardGameGeek requires an access token: set providers.bgg.token "
    "(LUMTRACKER_PROVIDERS__BGG__TOKEN). You can still add games manually without it"
)
_TAGS = re.compile(r"<[^>]+>")


class _Dto(BaseModel):
    model_config = ConfigDict(frozen=True)


class GameSearchResult(_Dto):
    """One search hit (BGG's search lists names and years only)."""

    bgg_id: int
    name: str
    year: int | None = None
    is_expansion: bool = False


class GameDetails(_Dto):
    """What fills a game record."""

    bgg_id: int
    name: str
    alternate_names: tuple[str, ...] = ()
    year: int | None = None
    is_expansion: bool = False
    image_url: str | None = None
    thumbnail_url: str | None = None
    min_players: int | None = None
    max_players: int | None = None
    playing_time: int | None = None  # minutes
    min_playtime: int | None = None
    max_playtime: int | None = None
    weight: float | None = None  # BGG "averageweight", 1 (light) to 5 (heavy)
    rating: float | None = None  # BGG average rating, 0 to 10
    designers: tuple[str, ...] = ()
    categories: tuple[str, ...] = ()
    description: str | None = None


def _int(value: Any, *, minimum: int = 1) -> int | None:
    try:
        number = int(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number >= minimum else None


def _float(value: Any) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number > 0 else None  # BGG uses 0 for "not enough votes"


def _attr(element: Element | None, name: str = "value") -> str | None:
    if element is None:
        return None
    value = element.get(name)
    return value.strip() if value and value.strip() else None


def _text(element: Element | None) -> str | None:
    if element is None or not element.text or not element.text.strip():
        return None
    return element.text.strip()


def _parse(xml: str, what: str) -> Element:
    """Parse a response safely: DTDs and entities are refused, never expanded."""
    if len(xml) > MAX_XML_BYTES:
        raise ProviderError(f"BoardGameGeek {what} response is too large", provider=PROVIDER)
    try:
        root: Element = fromstring(xml, forbid_dtd=True)
    except DefusedXmlException as exc:
        raise ProviderError(
            f"BoardGameGeek {what} response contains a DTD or entities; refused", provider=PROVIDER
        ) from exc
    except ParseError as exc:
        raise ProviderError(
            f"BoardGameGeek {what} response is not valid XML", provider=PROVIDER
        ) from exc
    if root.tag != "items":
        raise ProviderError(f"BoardGameGeek {what} response has no <items>", provider=PROVIDER)
    return root


def _names(item: Element) -> tuple[str | None, list[str]]:
    """``(primary, alternates)``; falls back to the first name when none is marked primary."""
    primary: str | None = None
    alternates: list[str] = []
    for name in item.findall("name"):
        value = _attr(name)
        if value is None:
            continue
        if name.get("type") == "primary" and primary is None:
            primary = value
        else:
            alternates.append(value)
    if primary is None and alternates:
        primary = alternates.pop(0)
    return primary, [n for n in dict.fromkeys(alternates) if n != primary]


def _clean_description(raw: str | None) -> str | None:
    if not raw:
        return None
    # BGG double-encodes: after XML parsing the text still holds ``&amp;#10;``-style entities.
    text = html.unescape(html.unescape(raw))
    text = _TAGS.sub("", text).replace("\r", "")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    return text or None


def parse_search(xml: str, *, include_expansions: bool = False) -> list[GameSearchResult]:
    """Parse ``/search`` output, keeping base games (and expansions when asked)."""
    results: list[GameSearchResult] = []
    for item in _parse(xml, "search").findall("item"):
        kind = item.get("type") or "boardgame"
        is_expansion = kind == "boardgameexpansion"
        if kind not in ("boardgame", "boardgameexpansion") or (
            is_expansion and not include_expansions
        ):
            continue
        bgg_id = _int(item.get("id"))
        primary, _ = _names(item)
        if bgg_id is None or primary is None:
            continue
        results.append(
            GameSearchResult(
                bgg_id=bgg_id,
                name=primary,
                year=_int(_attr(item.find("yearpublished")), minimum=1),
                is_expansion=is_expansion,
            )
        )
    return results


def parse_thing(xml: str, bgg_id: int) -> GameDetails:
    """Parse ``/thing?stats=1`` output for ``bgg_id``; :class:`NotFound` when it is empty."""
    root = _parse(xml, "thing")
    item = next((i for i in root.findall("item") if i.get("id") == str(bgg_id)), None)
    if item is None:
        item = root.find("item")
    primary, alternates = _names(item) if item is not None else (None, [])
    if item is None or primary is None:
        raise NotFound(f"BoardGameGeek has no game {bgg_id}", provider=PROVIDER)
    links = [
        (link.get("type"), _attr(link)) for link in item.findall("link") if _attr(link) is not None
    ]
    ratings = item.find("statistics/ratings")
    playing = _int(_attr(item.find("playingtime")))
    return GameDetails(
        bgg_id=bgg_id,
        name=primary,
        alternate_names=tuple(alternates),
        year=_int(_attr(item.find("yearpublished")), minimum=1),
        is_expansion=item.get("type") == "boardgameexpansion",
        image_url=_text(item.find("image")),
        thumbnail_url=_text(item.find("thumbnail")),
        min_players=_int(_attr(item.find("minplayers"))),
        max_players=_int(_attr(item.find("maxplayers"))),
        playing_time=playing,
        min_playtime=_int(_attr(item.find("minplaytime"))),
        max_playtime=_int(_attr(item.find("maxplaytime"))),
        weight=_float(_attr(ratings.find("averageweight")) if ratings is not None else None),
        rating=_float(_attr(ratings.find("average")) if ratings is not None else None),
        designers=tuple(v for t, v in links if t == "boardgamedesigner" and v),
        categories=tuple(v for t, v in links if t == "boardgamecategory" and v),
        description=_clean_description(_text(item.find("description"))),
    )


class BggClient:
    """Search and fetch games at BoardGameGeek."""

    def __init__(
        self,
        token: str | SecretStr | None,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        retries: int = 4,
        backoff: float = 1.0,
        deadline: float = 30.0,
        **client_options: Any,
    ) -> None:
        raw = token.get_secret_value() if isinstance(token, SecretStr) else (token or "")
        self._token = raw.strip()
        self._http: ProviderHttpClient | None = None
        if self._token:
            options: dict[str, Any] = {
                # BGG asks clients to stay well under a couple of requests per second.
                "rate_limiter": RateLimiter(1, 1.0),
                "cache": TTLCache(ttl=SEARCH_CACHE_TTL),
                **client_options,
            }
            self._http = ProviderHttpClient(
                PROVIDER,
                base_url=BASE_URL,
                user_agent=USER_AGENT,
                headers={
                    "Authorization": f"Bearer {self._token}",
                    "Accept": "application/xml, text/xml",
                },
                transport=transport,
                retries=retries,
                backoff=backoff,
                deadline=deadline,
                secrets=(self._token,),
                auth_statuses=(401, 403),
                auth_error=(
                    "BoardGameGeek rejected the access token; check providers.bgg.token. "
                    "You can still add games manually"
                ),
                **options,
            )

    @property
    def configured(self) -> bool:
        """Whether a token is set (searching and fetching are impossible without one)."""
        return self._http is not None

    def _require(self) -> ProviderHttpClient:
        if self._http is None:
            raise ProviderConfigError(CONFIG_HELP, provider=PROVIDER)
        return self._http

    async def search(
        self, query: str, *, include_expansions: bool = False, limit: int = 20
    ) -> list[GameSearchResult]:
        """Games whose name matches ``query`` (base games unless ``include_expansions``)."""
        http = self._require()
        query = query.strip()
        if not query:
            return []
        kinds = "boardgame,boardgameexpansion" if include_expansions else "boardgame"
        xml = await http.get_text(
            "/search", params={"query": query, "type": kinds}, cache_ttl=SEARCH_CACHE_TTL
        )
        return parse_search(xml, include_expansions=include_expansions)[: max(limit, 0)]

    async def get(self, bgg_id: int) -> GameDetails:
        """Full details of one game; :class:`NotFound` if BGG does not know the id."""
        http = self._require()
        if isinstance(bgg_id, bool) or not isinstance(bgg_id, int) or bgg_id < 1:
            raise NotFound(f"invalid BoardGameGeek id {bgg_id!r}", provider=PROVIDER)
        xml = await http.get_text(
            "/thing",
            params={"id": bgg_id, "stats": 1},
            retry_accepted=True,
            cache_ttl=THING_CACHE_TTL,
        )
        return parse_thing(xml, bgg_id)

    async def aclose(self) -> None:
        if self._http is not None:
            await self._http.aclose()


_CLIENTS: dict[str, BggClient] = {}


def bgg_token(settings: Settings) -> str:
    """The configured token (empty when unset or the source is disabled)."""
    config = settings.providers.get(PROVIDER)
    if config is None or not config.enabled:
        return ""
    raw: Mapping[str, Any] = config.options
    value = raw.get("token")
    if isinstance(value, SecretStr):
        value = value.get_secret_value()
    return str(value or "").strip()


def get_bgg_client(settings: Settings | None = None) -> BggClient:
    """The shared client for the configured token (one per token, so caches are reused)."""
    token = bgg_token(settings or get_settings())
    client = _CLIENTS.get(token)
    if client is None:
        _CLIENTS.clear()  # keep at most one; a changed token replaces the old client
        client = _CLIENTS[token] = BggClient(token)
    return client


def reset_bgg_client() -> None:
    """Forget the shared client (tests; connection pools close with the process)."""
    _CLIENTS.clear()
