"""Steam source: computer games from the Steam store (``store.steampowered.com``).

Steam serves **no media type**: its ``media_types`` is empty, so aggregation, search and
discovery never ask it (``types_in_scope`` is empty for it). It is registered like the other
sources so that *Settings > Sources* (per-user on/off, Test) and the server switch
(``[providers.steam] enabled``) work the same way. The Games module adds games through
:meth:`SteamProvider.search_store` and :meth:`SteamProvider.app_details`; see
``docs/providers/steam.md``.

Two public, undocumented store endpoints, no key: ``/api/storesearch/`` (search by name) and
``/api/appdetails`` (one app). The response shapes parsed here are hand-written from what the
endpoints are known to return; they were **not** recorded against the live store (the
development sandbox cannot reach it). Parsing is defensive: missing fields become ``None``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from typing import Any, ClassVar

import httpx
from pydantic import BaseModel, ConfigDict

from lumtracker.models.enums import MediaType
from lumtracker.providers.base import MetadataProvider, ProviderCapabilities
from lumtracker.providers.client import ProviderHttpClient, RateLimiter, TTLCache
from lumtracker.providers.errors import NotFound, ProviderError, ProviderUnavailable
from lumtracker.providers.registry import register_provider

PROVIDER = "steam"
#: The provider name (also the ``[providers.steam]`` key and the Sources id).
STEAM_PROVIDER = PROVIDER
STORE_BASE = "https://store.steampowered.com"
STORE_URL = "https://store.steampowered.com/app/{app_id}/"
USER_AGENT = "LumTracker (self-hosted media and game tracker)"
SEARCH_CACHE_TTL = 3600.0
DETAILS_CACHE_TTL = 6 * 3600.0
#: Steam's store endpoints are undocumented and throttled per IP; the community estimate is
#: about 200 appdetails calls per 5 minutes. 30 per minute stays well below that.
RATE_PER_MINUTE = 30
MAX_SEARCH_LIMIT = 50
_YEAR = re.compile(r"\b((?:19|20)\d{2})\b")
_TAG = re.compile(r"<[^>]+>")


class _Dto(BaseModel):
    model_config = ConfigDict(frozen=True)


class SteamSearchHit(_Dto):
    """One store search hit. Store search has no year, type or details: those come from
    :meth:`SteamProvider.app_details`."""

    app_id: int
    name: str


class SteamAppDetails(_Dto):
    """What fills a game added from Steam."""

    app_id: int
    name: str
    #: The store's type: ``game`` for games; ``dlc``, ``demo``, ``music`` and others are refused
    #: when adding. ``None`` when the store does not say.
    app_type: str | None = None
    is_free: bool = False
    year: int | None = None
    image_url: str | None = None
    developers: tuple[str, ...] = ()
    #: The store's category names, e.g. ``Single-player``, ``Multi-player``, ``Co-op``.
    categories: tuple[str, ...] = ()


def store_url(app_id: int) -> str:
    """The Steam store page of an app."""
    return STORE_URL.format(app_id=app_id)


def _text(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = _TAG.sub("", value).strip()
    return text or None


def _unique(values: list[str]) -> tuple[str, ...]:
    return tuple(dict.fromkeys(values))


def parse_store_search(data: Any) -> list[SteamSearchHit]:
    """Hits of ``/api/storesearch/``: apps only (packages and bundles have other ids), in the
    store's order, de-duplicated."""
    if not isinstance(data, dict):
        raise ProviderError("Steam search response is not an object", provider=PROVIDER)
    items = data.get("items")
    if items is None:
        return []
    if not isinstance(items, list):
        raise ProviderError("Steam search response has no items list", provider=PROVIDER)
    hits: dict[int, SteamSearchHit] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        kind = item.get("type")
        if kind is not None and kind != "app":
            continue
        app_id = item.get("id")
        name = _text(item.get("name"))
        if isinstance(app_id, bool) or not isinstance(app_id, int) or app_id < 1 or not name:
            continue
        hits.setdefault(app_id, SteamSearchHit(app_id=app_id, name=name))
    return list(hits.values())


def parse_app_details(data: Any, app_id: int) -> SteamAppDetails:
    """Details of one app from ``/api/appdetails?appids=``.

    ``{"<id>": {"success": false}}`` is :class:`NotFound` (unknown app). A ``null`` entry is
    what the store sends while it throttles, so it is :class:`ProviderUnavailable`.
    """
    if not isinstance(data, dict):
        raise ProviderError("Steam app details response is not an object", provider=PROVIDER)
    entry = data.get(str(app_id))
    if entry is None:
        raise ProviderUnavailable(
            "Steam returned no data for this app (it may be throttling requests)", provider=PROVIDER
        )
    if not isinstance(entry, dict):
        raise ProviderError("Steam app details entry is malformed", provider=PROVIDER)
    if entry.get("success") is not True:
        raise NotFound(f"Steam has no app {app_id}", provider=PROVIDER)
    body = entry.get("data")
    if not isinstance(body, dict):
        raise NotFound(f"Steam has no app {app_id}", provider=PROVIDER)
    name = _text(body.get("name"))
    if name is None:
        raise ProviderError("Steam app details have no name", provider=PROVIDER)
    app_type = body.get("type")
    release = body.get("release_date")
    date_text = release.get("date") if isinstance(release, dict) else None
    year_match = _YEAR.search(date_text) if isinstance(date_text, str) else None
    image = body.get("header_image")
    developers = body.get("developers")
    categories = body.get("categories")
    return SteamAppDetails(
        app_id=app_id,
        name=name,
        app_type=app_type if isinstance(app_type, str) and app_type else None,
        is_free=body.get("is_free") is True,
        year=int(year_match.group(1)) if year_match else None,
        image_url=image if isinstance(image, str) and image.startswith("https://") else None,
        developers=_unique(
            [d.strip() for d in developers if isinstance(d, str) and d.strip()]
            if isinstance(developers, list)
            else []
        ),
        categories=_unique(
            [
                c["description"].strip()
                for c in categories
                if isinstance(c, dict)
                and isinstance(c.get("description"), str)
                and c["description"].strip()
            ]
            if isinstance(categories, list)
            else []
        ),
    )


@register_provider
class SteamProvider(MetadataProvider):
    """Computer games from the Steam store. No key; see the module docstring."""

    name: ClassVar[str] = PROVIDER
    display_name: ClassVar[str] = "Steam"
    capabilities: ClassVar[ProviderCapabilities] = ProviderCapabilities(
        media_types=frozenset(),  # serves no media type: only the Games module uses it
        default_priority=100,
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
            base_url=STORE_BASE,
            user_agent=USER_AGENT,
            rate_limiter=RateLimiter(RATE_PER_MINUTE, 60.0),
            cache=TTLCache(ttl=DETAILS_CACHE_TTL),
            transport=transport,
            timeout=_option(self.options.get("timeout_seconds"), 15.0, 1.0, 120.0),
            retries=int(_option(self.options.get("retries"), 2, 0, 6)),
            deadline=_option(self.options.get("deadline_seconds"), 25.0, 5.0, 300.0),
        )

    # -- the Games module's calls -----------------------------------------------------

    async def search_store(self, query: str, *, limit: int = 20) -> list[SteamSearchHit]:
        """Store search by name (apps only), best first; ``[]`` for a blank query."""
        text = query.strip()
        if not text:
            return []
        data = await self._http.request_json(
            "GET",
            "/api/storesearch/",
            params={"term": text, "l": "english", "cc": "us"},
            cache_ttl=SEARCH_CACHE_TTL,
        )
        return parse_store_search(data)[: min(max(limit, 0), MAX_SEARCH_LIMIT)]

    async def app_details(self, app_id: int) -> SteamAppDetails:
        """Details of one app; :class:`NotFound` for an unknown id."""
        if isinstance(app_id, bool) or not isinstance(app_id, int) or app_id < 1:
            raise NotFound(f"invalid Steam app id {app_id!r}", provider=PROVIDER)
        data = await self._http.request_json(
            "GET",
            "/api/appdetails",
            params={"appids": app_id, "l": "english"},
            cache_ttl=DETAILS_CACHE_TTL,
        )
        return parse_app_details(data, app_id)

    async def probe(self) -> None:
        """Settings > Sources > Test: one store search for a well-known title."""
        await self.search_store("portal", limit=1)

    # -- the metadata interface (Steam serves no media type) --------------------------

    async def search(self, query: str, media_type: MediaType, *, limit: int = 20) -> list[Any]:
        self.require_support(media_type)  # always raises: Steam serves no media type
        raise NotFound("Steam serves no media type", provider=PROVIDER)

    async def get(self, external_id: str, media_type: MediaType) -> Any:
        self.require_support(media_type)  # always raises: Steam serves no media type
        raise NotFound("Steam serves no media type", provider=PROVIDER)

    async def aclose(self) -> None:
        await self._http.aclose()


def _option(value: Any, default: float, low: float, high: float) -> float:
    """A numeric option clamped to ``[low, high]``; anything unusable gives ``default``."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return default
    try:
        parsed = float(value)
    except ValueError:
        return default
    return min(max(parsed, low), high)
