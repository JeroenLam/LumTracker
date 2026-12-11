"""Plex connector: two-way watch state, webhooks (Plex Pass), deep links and availability.

Talks to a Plex Media Server with ``X-Plex-Token`` as a **header** (never in a URL) and
``Accept: application/json``. Matching and reconciliation are shared with the Jellyfin
connector in :mod:`lumtracker.integrations.mediaserver`. See ``docs/integrations/plex.md``.
"""

from __future__ import annotations

import re
from collections.abc import AsyncIterator, Mapping
from typing import Any, ClassVar
from urllib.parse import quote

import httpx
from pydantic import Field, SecretStr, field_validator

from lumtracker.integrations.base import (
    Capabilities,
    ConnectionStatus,
    Integration,
    MediaInfo,
    MediaLink,
    MediaRef,
    SyncContext,
    SyncResult,
    UnitState,
)
from lumtracker.integrations.errors import IntegrationError
from lumtracker.integrations.mediaserver import (
    ID_PROVIDERS,
    MediaServerClient,
    NotFound,
    RemoteUnit,
    RemoteWork,
    mark_units_played,
    normalise_title,
    optional_url,
    paginate,
    parse_datetime,
    playback_ratio,
    run_sync,
    scrobble_enabled_field,
    scrobble_seen,
    scrobble_single,
    scrobble_threshold_field,
    split_ids,
    sync_single,
    validate_http_url,
)
from lumtracker.integrations.registry import register_integration
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.models import ProgressSource
from lumtracker.models.integrations import SyncDirection

IDENTIFIER = "com.plexapp.plugins.library"
_DIGITS = re.compile(r"\d{1,12}")
_SECTION_TYPES = {"movie": ("movie", 1), "show": ("series", 2)}
#: Webhook events that may change a watch state; the state itself is re-read from the server.
_WEBHOOK_EVENTS = frozenset(
    {"media.scrobble", "media.stop", "media.markplayed", "media.markunplayed"}
)
#: Playback events that scrobble; ``media.scrobble`` is Plex's own "watched" flag, ``media.stop``
#: carries the final position.
_PLAYBACK_EVENTS = frozenset({"media.scrobble", "media.stop"})
_LEGACY = {
    "thetvdb": "tvdb",
    "themoviedb": "tmdb",
    "imdb": "imdb",
}


class PlexConfig(IntegrationConfig):
    """Settings of a Plex Media Server."""

    base_url: str = Field(
        title="Server URL", description="Address of the Plex Media Server, e.g. http://nas:32400"
    )
    token: SecretStr = Field(
        title="Plex token",
        description="X-Plex-Token of the account whose watch state is synced; sent as a header",
    )
    machine_identifier: str | None = Field(
        default=None,
        title="Machine identifier",
        description="Optional: the server's machine identifier (for links); detected if empty",
    )
    section_keys: str = Field(
        default="",
        title="Library sections",
        description="Optional: comma-separated section keys (numbers) to sync. Empty means all "
        "movie and TV libraries.",
    )
    public_url: str | None = Field(
        default=None,
        title="Public URL",
        description="Optional address used for the 'Play in Plex' link instead of app.plex.tv",
    )
    page_size: int = Field(default=200, ge=50, le=500, title="Page size")
    timeout_seconds: int = Field(default=20, ge=1, le=120, title="Timeout (seconds)")
    scrobble: bool = scrobble_enabled_field()
    scrobble_threshold: int = scrobble_threshold_field()
    account_name: str | None = Field(
        default=None,
        title="Plex account (scrobbling)",
        description="Optional: only playback events of this Plex user name are scrobbled. "
        "Leave empty to accept events of every account on the server.",
    )

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, value: str) -> str:
        return validate_http_url(value)

    @field_validator("public_url", mode="before")
    @classmethod
    def _public_url(cls, value: Any) -> str | None:
        return optional_url(value) if value is None or isinstance(value, str) else value

    @field_validator("account_name", mode="before")
    @classmethod
    def _account(cls, value: Any) -> str | None:
        if value is None or not str(value).strip():
            return None
        return str(value).strip()

    @field_validator("machine_identifier", mode="before")
    @classmethod
    def _machine(cls, value: Any) -> str | None:
        if value is None or not str(value).strip():
            return None
        text = str(value).strip()
        if not re.fullmatch(r"[0-9A-Za-z_-]{8,64}", text):
            raise ValueError("is not a valid machine identifier")
        return text

    @field_validator("section_keys")
    @classmethod
    def _sections(cls, value: str) -> str:
        if any(not _DIGITS.fullmatch(k) for k in split_ids(value)):
            raise ValueError("must be a comma-separated list of section numbers")
        return ", ".join(split_ids(value))

    @field_validator("token")
    @classmethod
    def _token(cls, value: SecretStr) -> SecretStr:
        text = value.get_secret_value()
        if not text or re.search(r"\s", text) or not text.isprintable():
            raise ValueError("is not a valid Plex token")
        return value


def parse_guids(item: Mapping[str, Any]) -> dict[str, str]:
    """``tvdb``/``tmdb``/``imdb`` ids from a Plex item's ``Guid`` array (and legacy ``guid``)."""
    found: dict[str, str] = {}
    candidates: list[str] = []
    guids = item.get("Guid")
    if isinstance(guids, list):
        candidates.extend(str(g["id"]) for g in guids if isinstance(g, dict) and g.get("id"))
    legacy = item.get("guid")
    if isinstance(legacy, str):
        candidates.append(legacy)
    for text in candidates:
        scheme, sep, rest = text.partition("://")
        if not sep:
            continue
        provider = _LEGACY.get(scheme.rpartition(".")[2], scheme)
        value = re.split(r"[/?]", rest, maxsplit=1)[0]
        if provider in ID_PROVIDERS and value:
            found.setdefault(provider, value)
    return found


def _key(value: object) -> str:
    text = str(value if value is not None else "")
    if not _DIGITS.fullmatch(text):
        raise IntegrationError("Plex sent an item without a valid rating key")
    return text


def _unit(item: Mapping[str, Any], *, season: int, number: float) -> RemoteUnit:
    views = item.get("viewCount")
    return RemoteUnit(
        _key(item.get("ratingKey")),
        season,
        number,
        isinstance(views, int) and views > 0,
        parse_datetime(item.get("lastViewedAt")),
    )


def _episode(item: Mapping[str, Any]) -> RemoteUnit | None:
    season, number = item.get("parentIndex"), item.get("index")
    if not isinstance(season, int) or not isinstance(number, int):
        return None
    return _unit(item, season=season, number=float(number))


def _metadata(data: Any) -> tuple[list[dict[str, Any]], int | None]:
    container = data.get("MediaContainer") if isinstance(data, dict) else None
    if not isinstance(container, dict):
        raise IntegrationError("Plex sent an unexpected response")
    items = container.get("Metadata", [])
    if not isinstance(items, list):
        raise IntegrationError("Plex sent an unexpected response")
    total = container.get("totalSize")
    return [i for i in items if isinstance(i, dict)], total if isinstance(total, int) else None


@register_integration
class PlexIntegration(Integration[PlexConfig]):
    """Syncs per-episode/movie watch state with the Plex account that owns the token."""

    id: ClassVar[str] = "plex"
    name: ClassVar[str] = "Plex"
    description: ClassVar[str] = (
        "Two-way watch state for movies and series, webhook updates (Plex Pass) and "
        "'Play in Plex' links."
    )
    config_model: ClassVar[type[IntegrationConfig]] = PlexConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_webhook=True, supports_media_info=True
    )
    source: ProgressSource = ProgressSource.PLEX

    def __init__(
        self, config: PlexConfig, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        super().__init__(config)
        self._client = MediaServerClient(
            config.base_url,
            {
                "X-Plex-Token": config.token.get_secret_value(),
                "Accept": "application/json",
                "X-Plex-Product": "LumTracker",
                "X-Plex-Client-Identifier": "lumtracker",
            },
            timeout_seconds=config.timeout_seconds,
            service="Plex",
            transport=transport,
        )

    # -- connection ---------------------------------------------------------------------

    async def _sections(self) -> list[dict[str, Any]]:
        data = await self._client.request("GET", "/library/sections")
        container = data.get("MediaContainer") if isinstance(data, dict) else None
        dirs = container.get("Directory", []) if isinstance(container, dict) else None
        if not isinstance(dirs, list):
            raise IntegrationError("Plex sent an unexpected response")
        return [d for d in dirs if isinstance(d, dict)]

    async def _identity(self) -> dict[str, Any]:
        data = await self._client.request("GET", "/identity")
        container = data.get("MediaContainer") if isinstance(data, dict) else None
        if not isinstance(container, dict) or "machineIdentifier" not in container:
            raise IntegrationError("that address does not look like a Plex Media Server")
        return container

    async def test_connection(self) -> ConnectionStatus:
        identity = await self._identity()
        machine = str(identity["machineIdentifier"])
        wanted = self.config.machine_identifier
        if wanted and wanted != machine:
            return ConnectionStatus(False, "The server's machine identifier does not match")
        sections = await self._sections()  # needs the token: proves it works
        known = {str(d.get("key")) for d in sections}
        missing = [k for k in split_ids(self.config.section_keys) if k not in known]
        if missing:
            return ConnectionStatus(False, f"Library section(s) not found: {', '.join(missing)}")
        usable = [d for d in sections if d.get("type") in _SECTION_TYPES]
        return ConnectionStatus(
            True,
            "Connected to Plex",
            {
                "version": str(identity.get("version", "unknown")),
                "machine_identifier": machine,
                "sections": str(len(usable)),
            },
        )

    # -- reading ------------------------------------------------------------------------

    async def _selected(self) -> list[tuple[str, str, int]]:
        """``(section key, kind, plex type id)`` for the movie/show sections to sync."""
        chosen = set(split_ids(self.config.section_keys))
        out = []
        for d in await self._sections():
            kind = _SECTION_TYPES.get(str(d.get("type")))
            key = str(d.get("key"))
            if kind and _DIGITS.fullmatch(key) and (not chosen or key in chosen):
                out.append((key, kind[0], kind[1]))
        return out

    def _work(self, item: Mapping[str, Any], kind: str) -> RemoteWork | None:
        if not item.get("title"):
            return None
        work = RemoteWork(
            kind=kind,
            remote_id=_key(item.get("ratingKey")),
            title=str(item["title"]),
            year=item.get("year") if isinstance(item.get("year"), int) else None,
            ids=parse_guids(item),
        )
        if kind == "movie":
            work.units = [_unit(item, season=0, number=1.0)]
        return work

    async def works(self, result: SyncResult) -> AsyncIterator[RemoteWork]:
        for key, kind, type_id in await self._selected():

            async def fetch(
                start: int, size: int, key: str = key, type_id: int = type_id
            ) -> tuple[list[dict[str, Any]], int | None]:
                data = await self._client.request(
                    "GET",
                    f"/library/sections/{key}/all",
                    {
                        "type": type_id,
                        "includeGuids": 1,
                        "X-Plex-Container-Start": start,
                        "X-Plex-Container-Size": size,
                    },
                )
                return _metadata(data)

            async for item in paginate(
                fetch,
                page_size=self.config.page_size,
                label=f"Plex section {key}",
                result=result,
            ):
                try:
                    work = self._work(item, kind)
                except IntegrationError as exc:  # one malformed item must not stop the run
                    result.add_error(str(item.get("title", "?")), str(exc))
                    continue
                if work is not None:
                    yield work

    async def units(self, work: RemoteWork) -> list[RemoteUnit]:
        async def fetch(start: int, size: int) -> tuple[list[dict[str, Any]], int | None]:
            data = await self._client.request(
                "GET",
                f"/library/metadata/{_key(work.remote_id)}/allLeaves",
                {"X-Plex-Container-Start": start, "X-Plex-Container-Size": size},
            )
            return _metadata(data)

        scratch = SyncResult()
        out: list[RemoteUnit] = []
        async for item in paginate(
            fetch, page_size=self.config.page_size, label=work.title, result=scratch
        ):
            unit = _episode(item)
            if unit is not None:
                out.append(unit)
        if scratch.errors:
            raise IntegrationError(scratch.errors[0].message)
        return out

    # -- writing ------------------------------------------------------------------------

    async def push(self, unit: RemoteUnit, played: bool) -> None:
        path = "/:/scrobble" if played else "/:/unscrobble"
        await self._client.request(
            "GET", path, {"key": _key(unit.remote_id), "identifier": IDENTIFIER}
        )

    # -- operations ---------------------------------------------------------------------

    async def sync_in(self, ctx: SyncContext) -> SyncResult:
        return await run_sync(self, ctx, do_in=True, do_out=False)

    async def sync_out(self, ctx: SyncContext) -> SyncResult:
        return await run_sync(self, ctx, do_in=False, do_out=True)

    async def _item(self, rating_key: str) -> dict[str, Any]:
        data = await self._client.request(
            "GET", f"/library/metadata/{_key(rating_key)}", {"includeGuids": 1}
        )
        items, _ = _metadata(data)
        if not items:
            raise NotFound("Plex does not know that item")
        return items[0]

    async def handle_webhook(
        self, ctx: SyncContext, payload: dict[str, Any], headers: Mapping[str, str]
    ) -> SyncResult:
        """Apply the item named by a Plex webhook event (read back from the server).

        ``media.scrobble`` (Plex's own "watched" flag) and ``media.stop`` are scrobbles: ignored
        when the instance has ``scrobble`` off or the event is for another ``account_name``.
        ``media.scrobble`` marks the unit played now; ``media.stop`` does so when
        ``Metadata.viewOffset / duration`` reaches ``scrobble_threshold`` (and is skipped below
        it; a ``media.stop`` without both numbers falls back to the server's state). Writes go
        through the instance's direction and conflict policy and happen at most once per few
        minutes per item. ``media.markplayed``/``markunplayed`` just re-read the server state.
        """
        result = SyncResult()
        if ctx.direction is SyncDirection.OUT:
            result.skipped += 1
            return result
        meta = payload.get("Metadata")
        raw = meta.get("ratingKey") if isinstance(meta, dict) else None
        with result.guard(str(raw or payload.get("event") or "?")[:64]):
            if payload.get("event") not in _WEBHOOK_EVENTS:
                result.skipped += 1  # play/pause/rate/library events do not change watch state
                return result
            if not isinstance(meta, dict) or meta.get("type") not in ("movie", "episode"):
                result.skipped += 1
                return result
            finished: bool | None = False
            if payload.get("event") in _PLAYBACK_EVENTS:
                if not self.config.scrobble or not self._wanted_account(payload):
                    result.skipped += 1
                    return result
                finished = self._play_finished(payload, meta)
                if finished is False or (finished and scrobble_seen(ctx, _key(raw))):
                    result.skipped += 1  # stopped before the threshold, or already counted
                    return result
            try:
                item = await self._item(_key(raw))
                if not self._in_selection(item):
                    result.skipped += 1
                    return result
                if item.get("type") == "episode":
                    show = await self._item(_key(item.get("grandparentRatingKey")))
                    work = self._work(show, "series")
                    unit = _episode(item)
                    if work is None or unit is None:
                        result.skipped += 1
                        return result
                    work.units = [unit]
                else:
                    work = self._work(item, "movie")
                    if work is None:
                        result.skipped += 1
                        return result
            except NotFound:
                result.skipped += 1  # removed since the event
                return result
            if finished:
                mark_units_played(work, ctx.now())
                result.merge(await scrobble_single(self, ctx, work, dedupe_key=_key(raw)))
            else:
                result.merge(await sync_single(self, ctx, work))
        return result

    def _wanted_account(self, payload: Mapping[str, Any]) -> bool:
        wanted = self.config.account_name
        if not wanted:
            return True
        account = payload.get("Account")
        title = account.get("title") if isinstance(account, dict) else None
        return isinstance(title, str) and title.casefold() == wanted.casefold()

    def _play_finished(self, payload: Mapping[str, Any], meta: Mapping[str, Any]) -> bool | None:
        """Is this playback event a finished play? ``None``: it does not say (use the server)."""
        if payload.get("event") == "media.scrobble":
            return True
        ratio = playback_ratio(meta.get("viewOffset"), meta.get("duration"))
        if ratio is None:
            return None
        return ratio * 100 >= self.config.scrobble_threshold

    def _in_selection(self, item: Mapping[str, Any]) -> bool:
        chosen = split_ids(self.config.section_keys)
        section = item.get("librarySectionID")
        return not chosen or str(section) in chosen

    # -- media page ---------------------------------------------------------------------

    async def media_info(self, media: MediaRef) -> MediaInfo | None:
        kind = media.media_type
        if kind not in ("movie", "series"):
            return None
        item = await self._find(media, kind)
        if item is None:
            return None
        rating_key = _key(item.get("ratingKey"))
        machine = self.config.machine_identifier or str(
            (await self._identity())["machineIdentifier"]
        )
        details = quote(f"/library/metadata/{rating_key}", safe="")
        if self.config.public_url:
            url = (
                f"{self.config.public_url}/web/index.html#!/server/{machine}/details?key={details}"
            )
        else:
            url = f"https://app.plex.tv/desktop/#!/server/{machine}/details?key={details}"
        link = MediaLink("Play in Plex", url)
        if kind == "movie":
            return MediaInfo(
                "available", "Available on Plex", [link], [UnitState(0, 1.0, "available")]
            )
        episodes = await self.units(RemoteWork("series", rating_key, media.title))
        if not episodes:
            return MediaInfo("unknown", "No episodes on Plex yet", [link], [])
        units = [UnitState(u.season, u.number, "available") for u in episodes]
        return MediaInfo("available", f"{len(units)} episodes", [link], units)

    async def _find(self, media: MediaRef, kind: str) -> dict[str, Any] | None:
        norm = normalise_title(media.title)
        by_title: list[dict[str, Any]] = []
        for key, section_kind, type_id in await self._selected():
            if section_kind != kind:
                continue
            data = await self._client.request(
                "GET",
                f"/library/sections/{key}/all",
                {
                    "type": type_id,
                    "title": media.title,
                    "includeGuids": 1,
                    "X-Plex-Container-Start": 0,
                    "X-Plex-Container-Size": 50,
                },
            )
            items, _ = _metadata(data)
            for item in items:
                ids = parse_guids(item)
                if any(
                    ids.get(p, "").lower() == v.lower()
                    for p, v in media.external_ids.items()
                    if p in ID_PROVIDERS
                ):
                    return item
                if normalise_title(str(item.get("title", ""))) == norm:
                    by_title.append(item)
        return by_title[0] if len(by_title) == 1 else None

    async def aclose(self) -> None:
        await self._client.aclose()
