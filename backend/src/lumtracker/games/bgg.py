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

import asyncio
import html
import re
from collections.abc import Awaitable, Callable, Mapping
from datetime import date
from typing import Any
from xml.etree.ElementTree import Element, ParseError

import httpx
from defusedxml import DefusedXmlException
from defusedxml.ElementTree import fromstring
from pydantic import BaseModel, ConfigDict, SecretStr

from lumtracker.config import Settings, get_settings
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache, bypass_caches
from lumtracker.providers.errors import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
)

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


def _parse(xml: str, what: str, root_tag: str = "items") -> Element:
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
    if root.tag != root_tag:
        raise ProviderError(f"BoardGameGeek {what} response has no <{root_tag}>", provider=PROVIDER)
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


# --- user data: collection and plays (used by the BGG import) -------------------------------


class CollectionItem(_Dto):
    """One game of a user's collection (``/collection?own=1&stats=1``)."""

    bgg_id: int
    name: str
    year: int | None = None
    image_url: str | None = None
    thumbnail_url: str | None = None
    min_players: int | None = None
    max_players: int | None = None
    playing_time: int | None = None  # minutes
    is_expansion: bool = False
    num_plays: int = 0


class PlayPlayer(_Dto):
    """One player line of a logged play. BGG stores names, not accounts: ``username`` is only
    set when the player picked a BGG account when logging."""

    name: str | None = None
    username: str | None = None
    user_id: int | None = None
    #: The raw score text (BGG scores are free text, e.g. ``"12"``, ``"3.5"``, ``"A+"``).
    score_text: str | None = None
    #: ``score_text`` as a number, ``None`` when it is not one.
    score: float | None = None
    win: bool = False
    new: bool = False
    rating: float | None = None
    start_position: str | None = None
    color: str | None = None


class BggPlay(_Dto):
    """One logged play (``/plays``)."""

    play_id: int
    played_on: date | None = None
    quantity: int = 1
    length: int | None = None  # minutes
    location: str | None = None
    comments: str | None = None
    incomplete: bool = False
    no_win_stats: bool = False
    game_id: int
    game_name: str
    is_expansion: bool = False
    players: tuple[PlayPlayer, ...] = ()


class PlaysPage(_Dto):
    """One page of ``/plays`` (BGG pages hold 100 plays)."""

    username: str | None = None
    total: int = 0
    page: int = 1
    plays: tuple[BggPlay, ...] = ()
    #: Plays on the page that were not board games or had no usable game id.
    skipped: int = 0


def _flag(value: Any) -> bool:
    return str(value).strip() == "1"


def _date(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value).strip()[:10])
    except ValueError:
        return None  # BGG sends "0000-00-00" or an empty string for "unknown"


def _score(text: str | None) -> float | None:
    if text is None:
        return None
    try:
        number = float(text.replace(",", "."))
    except ValueError:
        return None
    return number if number == number and abs(number) != float("inf") else None  # noqa: PLR0124


def _check_errors(what: str, root: Element) -> None:
    """BGG reports bad requests as ``<errors><error><message>`` (sometimes with HTTP 200)."""
    message = next(
        (m.text.strip() for m in root.iter("message") if m.text and m.text.strip()),
        "unknown error",
    )
    if "invalid username" in message.lower() or "not found" in message.lower():
        raise NotFound(f"BoardGameGeek has no user for this {what} request", provider=PROVIDER)
    raise ProviderError(f"BoardGameGeek {what} request failed: {message[:200]}", provider=PROVIDER)


class CollectionQueued(ProviderUnavailable):
    """BGG answered 202 / ``<message>`` ("request accepted, try again later")."""


def parse_collection(xml: str) -> list[CollectionItem]:
    """Parse ``/collection`` output.

    Raises :class:`CollectionQueued` for BGG's "accepted, try again later" answer (a bare
    ``<message>`` document) and :class:`NotFound` for an unknown user.
    """
    root = _parse_any(xml, "collection")
    if root.tag == "message":
        raise CollectionQueued("BoardGameGeek is still preparing the collection", provider=PROVIDER)
    if root.tag == "errors":
        _check_errors("collection", root)
    if root.tag != "items":
        raise ProviderError("BoardGameGeek collection response has no <items>", provider=PROVIDER)
    items: dict[int, CollectionItem] = {}
    for item in root.findall("item"):
        if (item.get("objecttype") or "thing") != "thing":
            continue
        bgg_id = _int(item.get("objectid"))
        name = _text(item.find("name"))
        if bgg_id is None or name is None or bgg_id in items:
            continue
        stats = item.find("stats")
        items[bgg_id] = CollectionItem(
            bgg_id=bgg_id,
            name=name,
            year=_int(_text(item.find("yearpublished"))),
            image_url=_text(item.find("image")),
            thumbnail_url=_text(item.find("thumbnail")),
            min_players=_int(stats.get("minplayers")) if stats is not None else None,
            max_players=_int(stats.get("maxplayers")) if stats is not None else None,
            playing_time=_int(stats.get("playingtime")) if stats is not None else None,
            is_expansion=item.get("subtype") == "boardgameexpansion",
            num_plays=_int(_text(item.find("numplays")), minimum=0) or 0,
        )
    return list(items.values())


def parse_plays(xml: str) -> PlaysPage:
    """Parse one ``/plays`` page. Plays without a game id or of other subtypes are counted in
    ``skipped``; missing optional fields become ``None``; unknown users raise :class:`NotFound`.
    """
    root = _parse_any(xml, "plays")
    if root.tag == "errors":
        _check_errors("plays", root)
    if root.tag != "plays":
        raise ProviderError("BoardGameGeek plays response has no <plays>", provider=PROVIDER)
    plays: list[BggPlay] = []
    skipped = 0
    for play in root.findall("play"):
        item = play.find("item")
        game_id = _int(item.get("objectid")) if item is not None else None
        play_id = _int(play.get("id"))
        name = (item.get("name") or "").strip() if item is not None else ""
        subtypes = [s.get("value") for s in play.findall("item/subtypes/subtype")]
        is_expansion = "boardgameexpansion" in subtypes
        if (
            item is None
            or game_id is None
            or play_id is None
            or not name
            or (item.get("objecttype") or "thing") != "thing"
            or (subtypes and not {"boardgame", "boardgameexpansion"} & set(subtypes))
        ):
            skipped += 1
            continue
        players = tuple(
            PlayPlayer(
                name=_attr(p, "name"),
                username=_attr(p, "username"),
                user_id=_int(p.get("userid")),
                score_text=_attr(p, "score"),
                score=_score(_attr(p, "score")),
                win=_flag(p.get("win")),
                new=_flag(p.get("new")),
                rating=_float(p.get("rating")),
                start_position=_attr(p, "startposition"),
                color=_attr(p, "color"),
            )
            for p in play.findall("players/player")
        )
        plays.append(
            BggPlay(
                play_id=play_id,
                played_on=_date(play.get("date")),
                quantity=_int(play.get("quantity")) or 1,
                length=_int(play.get("length")),
                location=_attr(play, "location"),
                comments=_text(play.find("comments")),
                incomplete=_flag(play.get("incomplete")),
                no_win_stats=_flag(play.get("nowinstats")),
                game_id=game_id,
                game_name=name,
                is_expansion=is_expansion,
                players=players,
            )
        )
    return PlaysPage(
        username=_attr(root, "username"),
        total=_int(root.get("total"), minimum=0) or 0,
        page=_int(root.get("page")) or 1,
        plays=tuple(plays),
        skipped=skipped,
    )


def _parse_any(xml: str, what: str) -> Element:
    """Like :func:`_parse` but accepts any root element (``plays``, ``message``, ``errors``)."""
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
    return root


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
        self._sleep: Callable[[float], Awaitable[None]] = client_options.get("sleep", asyncio.sleep)
        self._queue_attempts = 5
        self._queue_backoff = 2.0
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

    async def _user_xml(self, path: str, params: Mapping[str, Any]) -> str:
        """GET user data (never cached). A 400 means BGG does not know the user."""
        http = self._require()
        try:
            with bypass_caches():
                return await http.get_text(path, params=params)
        except ProviderError as exc:
            if type(exc) is ProviderError and "HTTP 400" in str(exc):
                raise NotFound("BoardGameGeek does not know this user", provider=PROVIDER) from exc
            raise

    async def collection(self, username: str) -> list[CollectionItem]:
        """The owned base games of ``username``.

        BGG may answer 202 ("queued") while it prepares a collection: the request is repeated
        with exponential backoff (up to 5 attempts, about a minute) and then fails with
        :class:`ProviderUnavailable` ("try again later"). Unknown users raise :class:`NotFound`.
        """
        self._require()
        username = username.strip()
        if not username:
            raise NotFound("a BoardGameGeek username is required", provider=PROVIDER)
        params = {"username": username, "own": 1, "subtype": "boardgame", "stats": 1}
        for attempt in range(self._queue_attempts):
            xml = await self._user_xml("/collection", params)
            try:
                return parse_collection(xml)
            except CollectionQueued:
                if attempt + 1 < self._queue_attempts:
                    await self._sleep(self._queue_backoff * (2**attempt))
        raise ProviderUnavailable(
            "BoardGameGeek is still preparing this collection; try again later", provider=PROVIDER
        )

    async def plays(
        self,
        username: str,
        page: int = 1,
        *,
        mindate: date | None = None,
        maxdate: date | None = None,
    ) -> PlaysPage:
        """One page (100 plays) of the plays logged by ``username``, oldest first."""
        self._require()
        username = username.strip()
        if not username:
            raise NotFound("a BoardGameGeek username is required", provider=PROVIDER)
        params: dict[str, Any] = {"username": username, "page": max(page, 1), "type": "thing"}
        if mindate is not None:
            params["mindate"] = mindate.isoformat()
        if maxdate is not None:
            params["maxdate"] = maxdate.isoformat()
        return parse_plays(await self._user_xml("/plays", params))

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
