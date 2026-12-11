"""Jellyfin connector: two-way watch state, deep links and availability.

Talks to the Jellyfin REST API with an API key (``Authorization: MediaBrowser Token="..."``,
header only). Matching, per-unit reconciliation and the sync report are shared with the Plex
connector in :mod:`lumtracker.integrations.mediaserver`. See ``docs/integrations/jellyfin.md``.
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

_GUID = re.compile(
    r"[0-9a-fA-F]{8}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{4}-?[0-9a-fA-F]{12}"
)
_KINDS = {"Movie": "movie", "Series": "series"}
#: Webhook plugin notification types that report a play in progress or just ended.
_PLAYBACK_EVENTS = frozenset({"PlaybackProgress", "PlaybackStop"})
_CLIENT = 'Client="LumTracker", Device="LumTracker", DeviceId="lumtracker", Version="1"'


class JellyfinConfig(IntegrationConfig):
    """Settings of a Jellyfin server."""

    base_url: str = Field(
        title="Server URL", description="Address of the Jellyfin server, e.g. http://nas:8096"
    )
    api_key: SecretStr = Field(
        title="API key", description="Dashboard > API Keys. Sent as a header, never in a URL."
    )
    user_id: str = Field(
        title="Jellyfin user ID",
        description="The Jellyfin user whose watch state is synced (the GUID in the user's "
        "profile URL, userId=...)",
    )
    library_ids: str = Field(
        default="",
        title="Libraries",
        description="Optional: comma-separated library/collection ids to sync. Empty means all.",
    )
    public_url: str | None = Field(
        default=None,
        title="Public URL",
        description="Optional address used for the 'Play in Jellyfin' link when the server URL "
        "is an internal address",
    )
    page_size: int = Field(default=200, ge=50, le=500, title="Page size")
    timeout_seconds: int = Field(default=20, ge=1, le=120, title="Timeout (seconds)")
    scrobble: bool = scrobble_enabled_field()
    scrobble_threshold: int = scrobble_threshold_field()

    @field_validator("base_url")
    @classmethod
    def _base_url(cls, value: str) -> str:
        return validate_http_url(value)

    @field_validator("public_url", mode="before")
    @classmethod
    def _public_url(cls, value: Any) -> str | None:
        return optional_url(value) if value is None or isinstance(value, str) else value

    @field_validator("user_id")
    @classmethod
    def _user_id(cls, value: str) -> str:
        if not _GUID.fullmatch(value):
            raise ValueError("must be a Jellyfin user id (a GUID)")
        return value

    @field_validator("library_ids")
    @classmethod
    def _library_ids(cls, value: str) -> str:
        if any(not _GUID.fullmatch(i) for i in split_ids(value)):
            raise ValueError("must be a comma-separated list of library ids (GUIDs)")
        return ", ".join(split_ids(value))

    @field_validator("api_key")
    @classmethod
    def _api_key(cls, value: SecretStr) -> SecretStr:
        key = value.get_secret_value()
        if not key or re.search(r'[\s"\\]', key) or not key.isprintable():
            raise ValueError("is not a valid API key")
        return value


def _provider_ids(item: Mapping[str, Any]) -> dict[str, str]:
    raw = item.get("ProviderIds")
    if not isinstance(raw, dict):
        return {}
    ids = {str(k).lower(): str(v).strip() for k, v in raw.items() if v}
    return {k: v for k, v in ids.items() if k in ID_PROVIDERS}


def _user_data(item: Mapping[str, Any]) -> Mapping[str, Any]:
    data = item.get("UserData")
    return data if isinstance(data, dict) else {}


def _check_id(value: object) -> str:
    text = str(value or "")
    if not _GUID.fullmatch(text):
        raise IntegrationError("Jellyfin sent an item without a valid id")
    return text


def _episode_units(item: Mapping[str, Any]) -> list[RemoteUnit]:
    """The unit(s) of an episode item; a multi-episode file covers IndexNumber..IndexNumberEnd."""
    first = item.get("IndexNumber")
    season = item.get("ParentIndexNumber")
    if not isinstance(first, int) or not isinstance(season, int):
        return []
    last = item.get("IndexNumberEnd")
    last = last if isinstance(last, int) and first < last <= first + 50 else first
    data = _user_data(item)
    played = bool(data.get("Played"))
    when = parse_datetime(data.get("LastPlayedDate"))
    rid = _check_id(item.get("Id"))
    return [RemoteUnit(rid, season, float(n), played, when) for n in range(first, last + 1)]


def _play_finished(payload: Mapping[str, Any], threshold: int) -> bool | None:
    """Did this playback event reach the watched threshold? ``None`` when it does not say."""
    flag = payload.get("PlayedToCompletion")
    if flag is True or (isinstance(flag, str) and flag.strip().lower() == "true"):
        return True
    ratio = playback_ratio(payload.get("PlaybackPositionTicks"), payload.get("RunTimeTicks"))
    if ratio is None:
        return None
    return ratio * 100 >= threshold


@register_integration
class JellyfinIntegration(Integration[JellyfinConfig]):
    """Syncs per-episode/movie watch state with a Jellyfin user."""

    id: ClassVar[str] = "jellyfin"
    name: ClassVar[str] = "Jellyfin"
    description: ClassVar[str] = (
        "Two-way watch state for movies and series, webhook updates and 'Play in Jellyfin' links."
    )
    config_model: ClassVar[type[IntegrationConfig]] = JellyfinConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_webhook=True, supports_media_info=True
    )
    source: ProgressSource = ProgressSource.JELLYFIN

    def __init__(
        self, config: JellyfinConfig, *, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        super().__init__(config)
        token = config.api_key.get_secret_value()
        self._client = MediaServerClient(
            config.base_url,
            {
                "Authorization": f'MediaBrowser {_CLIENT}, Token="{token}"',
                "Accept": "application/json",
            },
            timeout_seconds=config.timeout_seconds,
            service="Jellyfin",
            transport=transport,
        )

    # -- connection ---------------------------------------------------------------------

    async def test_connection(self) -> ConnectionStatus:
        public = await self._client.request("GET", "/System/Info/Public")
        if not isinstance(public, dict):
            raise IntegrationError("that address does not look like a Jellyfin server")
        # The public endpoint needs no credentials, so also prove the key and user work.
        user = await self._client.request("GET", f"/Users/{self.config.user_id}")
        name = str(user.get("Name", "?")) if isinstance(user, dict) else "?"
        details = {"version": str(public.get("Version", "unknown")), "user": name}
        if public.get("ServerName"):
            details["server"] = str(public["ServerName"])
        return ConnectionStatus(True, "Connected to Jellyfin", details)

    # -- reading ------------------------------------------------------------------------

    def _scopes(self) -> list[str | None]:
        return [*split_ids(self.config.library_ids)] or [None]

    def _work(self, item: Mapping[str, Any]) -> RemoteWork | None:
        kind = _KINDS.get(str(item.get("Type")))
        if kind is None or not item.get("Name"):
            return None
        work = RemoteWork(
            kind=kind,
            remote_id=_check_id(item.get("Id")),
            title=str(item["Name"]),
            year=item.get("ProductionYear")
            if isinstance(item.get("ProductionYear"), int)
            else None,
            ids=_provider_ids(item),
        )
        if kind == "movie":
            data = _user_data(item)
            work.units = [
                RemoteUnit(
                    work.remote_id,
                    0,
                    1.0,
                    bool(data.get("Played")),
                    parse_datetime(data.get("LastPlayedDate")),
                )
            ]
        return work

    async def works(self, result: SyncResult) -> AsyncIterator[RemoteWork]:
        for scope in self._scopes():
            params: dict[str, Any] = {
                "Recursive": "true",
                "IncludeItemTypes": "Movie,Series",
                "Fields": "ProviderIds,ProductionYear",
                "EnableUserData": "true",
                "SortBy": "SortName",
            }
            if scope:
                params["ParentId"] = scope

            async def fetch(
                start: int, size: int, params: dict[str, Any] = params
            ) -> tuple[list[dict[str, Any]], int | None]:
                data = await self._client.request(
                    "GET",
                    f"/Users/{self.config.user_id}/Items",
                    {**params, "StartIndex": start, "Limit": size},
                )
                return _items(data)

            async for item in paginate(
                fetch, page_size=self.config.page_size, label="Jellyfin items", result=result
            ):
                try:
                    work = self._work(item)
                except IntegrationError as exc:  # one malformed item must not stop the run
                    result.add_error(str(item.get("Name", "?")), str(exc))
                    continue
                if work is not None:
                    yield work

    async def units(self, work: RemoteWork) -> list[RemoteUnit]:
        out: list[RemoteUnit] = []

        async def fetch(start: int, size: int) -> tuple[list[dict[str, Any]], int | None]:
            data = await self._client.request(
                "GET",
                f"/Shows/{work.remote_id}/Episodes",
                {
                    "userId": self.config.user_id,
                    "EnableUserData": "true",
                    "StartIndex": start,
                    "Limit": size,
                },
            )
            return _items(data)

        scratch = SyncResult()
        async for item in paginate(
            fetch, page_size=self.config.page_size, label=work.title, result=scratch
        ):
            out.extend(_episode_units(item))
        if scratch.errors:  # too many episodes: report, but use what was read
            raise IntegrationError(scratch.errors[0].message)
        return out

    # -- writing ------------------------------------------------------------------------

    async def push(self, unit: RemoteUnit, played: bool) -> None:
        path = f"/Users/{self.config.user_id}/PlayedItems/{_check_id(unit.remote_id)}"
        await self._client.request("POST" if played else "DELETE", path)

    # -- operations ---------------------------------------------------------------------

    async def sync_in(self, ctx: SyncContext) -> SyncResult:
        return await run_sync(self, ctx, do_in=True, do_out=False)

    async def sync_out(self, ctx: SyncContext) -> SyncResult:
        return await run_sync(self, ctx, do_in=False, do_out=True)

    async def handle_webhook(
        self, ctx: SyncContext, payload: dict[str, Any], headers: Mapping[str, str]
    ) -> SyncResult:
        """Apply the one item named by a Jellyfin Webhook plugin event.

        Only ``ItemId`` is trusted to *identify* the item: it (and our user's watch state of
        it) is read back from the server, so a forged or stale event cannot set state.

        Playback events (``PlaybackProgress``/``PlaybackStop``) are scrobbles: they are ignored
        when the instance has ``scrobble`` off or the play has not reached the threshold
        (``PlayedToCompletion``, or ``PlaybackPositionTicks / RunTimeTicks`` of the payload
        against ``scrobble_threshold``); otherwise exactly that unit is marked played now,
        under the instance's direction and conflict policy and at most once per few minutes.
        A playback event without any position information falls back to the server's state.
        """
        result = SyncResult()
        if ctx.direction is SyncDirection.OUT:
            result.skipped += 1  # an export-only instance never imports
            return result
        raw = payload.get("ItemId")
        with result.guard(str(raw or "?")[:64]):
            if not isinstance(raw, str) or not _GUID.fullmatch(raw):
                raise IntegrationError("webhook payload has no valid ItemId")
            playback = payload.get("NotificationType") in _PLAYBACK_EVENTS
            finished: bool | None = False
            if playback:
                if not self.config.scrobble:
                    result.skipped += 1
                    return result
                finished = _play_finished(payload, self.config.scrobble_threshold)
                if finished is False or (finished and scrobble_seen(ctx, raw)):
                    result.skipped += 1  # not there yet, or already counted a moment ago
                    return result
            wanted = str(payload.get("UserId") or "").replace("-", "").lower()
            if wanted and wanted != self.config.user_id.replace("-", "").lower():
                result.skipped += 1  # another Jellyfin user's event
                return result
            try:
                item = await self._item(raw)
            except NotFound:
                result.skipped += 1  # deleted since the event
                return result
            kind = item.get("Type")
            if kind == "Episode":
                series = await self._item(_check_id(item.get("SeriesId")))
                work = self._work(series)
                units = _episode_units(item)
                if work is None or not units:
                    result.skipped += 1
                    return result
                work.units = units
            elif kind in _KINDS:
                work = self._work(item)
                if work is None:  # pragma: no cover - Type/Name checked above
                    result.skipped += 1
                    return result
            else:
                result.skipped += 1  # music, photos, ...
                return result
            if finished:
                mark_units_played(work, ctx.now())
                result.merge(await scrobble_single(self, ctx, work, dedupe_key=raw))
            else:
                result.merge(await sync_single(self, ctx, work))
        return result

    async def _item(self, item_id: str) -> dict[str, Any]:
        data = await self._client.request(
            "GET",
            f"/Users/{self.config.user_id}/Items/{_check_id(item_id)}",
            {"EnableUserData": "true"},
        )
        if not isinstance(data, dict):
            raise IntegrationError("Jellyfin sent an unexpected response")
        return data

    # -- media page ---------------------------------------------------------------------

    async def media_info(self, media: MediaRef) -> MediaInfo | None:
        item_type = {"movie": "Movie", "series": "Series"}.get(media.media_type)
        if item_type is None:
            return None
        item = await self._find(media, item_type)
        if item is None:
            return None
        item_id = _check_id(item.get("Id"))
        root = (self.config.public_url or self.config.base_url).rstrip("/")
        link = MediaLink("Play in Jellyfin", f"{root}/web/index.html#!/details?id={quote(item_id)}")
        if item_type == "Movie":
            return MediaInfo(
                "available",
                "Available on Jellyfin",
                [link],
                [UnitState(0, 1.0, "available")],
            )
        data = await self._client.request(
            "GET",
            f"/Shows/{item_id}/Episodes",
            {"userId": self.config.user_id, "Limit": 5000},
        )
        episodes, _ = _items(data)
        units: list[UnitState] = []
        missing = 0
        for ep in episodes:
            season, number = ep.get("ParentIndexNumber"), ep.get("IndexNumber")
            if not isinstance(season, int) or not isinstance(number, int):
                continue
            virtual = ep.get("LocationType") == "Virtual"
            missing += int(virtual)
            units.append(UnitState(season, float(number), "missing" if virtual else "available"))
        present = len(units) - missing
        if not units:
            return MediaInfo("unknown", "No episodes on Jellyfin yet", [link], [])
        status = "partial" if missing else "available"
        summary = (
            f"{present} of {len(units)} episodes available" if missing else f"{present} episodes"
        )
        return MediaInfo(status, summary, [link], units)

    async def _find(self, media: MediaRef, item_type: str) -> dict[str, Any] | None:
        base = {
            "Recursive": "true",
            "IncludeItemTypes": item_type,
            "Fields": "ProviderIds,ProductionYear",
            "Limit": 5,
        }
        for provider in ID_PROVIDERS:
            value = media.external_ids.get(provider)
            if not value:
                continue
            data = await self._client.request(
                "GET",
                f"/Users/{self.config.user_id}/Items",
                {**base, "AnyProviderIdEquals": f"{provider}.{value}"},
            )
            hits, _ = _items(data)
            hits = [h for h in hits if _provider_ids(h).get(provider, "").lower() == value.lower()]
            if len(hits) == 1:
                return hits[0]
        # Title fallback: only when the answer is unambiguous.
        data = await self._client.request(
            "GET",
            f"/Users/{self.config.user_id}/Items",
            {**base, "SearchTerm": media.title},
        )
        hits, _ = _items(data)
        norm = normalise_title(media.title)
        hits = [h for h in hits if normalise_title(str(h.get("Name", ""))) == norm]
        return hits[0] if len(hits) == 1 else None

    async def aclose(self) -> None:
        await self._client.aclose()


def _items(data: Any) -> tuple[list[dict[str, Any]], int | None]:
    if not isinstance(data, dict) or not isinstance(data.get("Items"), list):
        raise IntegrationError("Jellyfin sent an unexpected response")
    total = data.get("TotalRecordCount")
    return [i for i in data["Items"] if isinstance(i, dict)], total if isinstance(
        total, int
    ) else None
