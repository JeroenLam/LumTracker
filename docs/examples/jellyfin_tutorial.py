"""Tutorial connector: a small Jellyfin integration (see docs/tutorial-adding-an-integration.md)."""

from __future__ import annotations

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
)
from lumtracker.integrations.errors import IntegrationError
from lumtracker.integrations.mediaserver import (
    MediaServerClient,
    RemoteUnit,
    RemoteWork,
    paginate,
    parse_datetime,
    run_sync,
    sync_single,
    validate_http_url,
)
from lumtracker.integrations.registry import register_integration
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.models import ProgressSource


class JellyfinTutorialConfig(IntegrationConfig):
    """What an administrator fills in. Each field becomes a form input."""

    base_url: str = Field(title="Server URL", description="e.g. http://nas:8096")
    api_key: SecretStr = Field(title="API key", description="Dashboard > API Keys")
    user_id: str = Field(title="Jellyfin user ID", description="Whose watch state to sync")
    page_size: int = Field(default=200, ge=50, le=500, title="Page size")

    @field_validator("base_url")
    @classmethod
    def _check_url(cls, value: str) -> str:
        return validate_http_url(value)


@register_integration
class JellyfinTutorialIntegration(Integration[JellyfinTutorialConfig]):
    """Two-way watch state for movies and series."""

    id: ClassVar[str] = "jellyfin_tutorial"
    name: ClassVar[str] = "Jellyfin (tutorial)"
    description: ClassVar[str] = "Tutorial connector: watch state, webhook and media page link."
    config_model: ClassVar[type[IntegrationConfig]] = JellyfinTutorialConfig
    capabilities: ClassVar[Capabilities] = Capabilities(
        supports_in=True, supports_out=True, supports_webhook=True, supports_media_info=True
    )
    source: ProgressSource = ProgressSource.JELLYFIN

    def __init__(
        self,
        config: JellyfinTutorialConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        super().__init__(config)
        token = config.api_key.get_secret_value()
        self._client = MediaServerClient(
            config.base_url,
            {"Authorization": f'MediaBrowser Token="{token}"', "Accept": "application/json"},
            timeout_seconds=20,
            service="Jellyfin",
            transport=transport,
        )

    # -- step 3: test the connection ------------------------------------------------------
    async def test_connection(self) -> ConnectionStatus:
        public = await self._client.request("GET", "/System/Info/Public")
        if not isinstance(public, dict):
            raise IntegrationError("that address does not look like a Jellyfin server")
        user = await self._client.request("GET", f"/Users/{self.config.user_id}")
        name = str(user.get("Name", "?")) if isinstance(user, dict) else "?"
        return ConnectionStatus(
            True, "Connected to Jellyfin", {"version": str(public.get("Version")), "user": name}
        )

    # -- step 4: read what the server has -------------------------------------------------
    async def works(self, result: SyncResult) -> AsyncIterator[RemoteWork]:
        async def fetch(start: int, size: int) -> tuple[list[dict[str, Any]], int | None]:
            data = await self._client.request(
                "GET",
                f"/Users/{self.config.user_id}/Items",
                {
                    "Recursive": "true",
                    "IncludeItemTypes": "Movie,Series",
                    "Fields": "ProviderIds,ProductionYear",
                    "EnableUserData": "true",
                    "StartIndex": start,
                    "Limit": size,
                },
            )
            return _items(data)

        async for item in paginate(
            fetch, page_size=self.config.page_size, label="Jellyfin items", result=result
        ):
            work = self._work(item)
            if work is not None:
                yield work

    def _work(self, item: Mapping[str, Any]) -> RemoteWork | None:
        kind = {"Movie": "movie", "Series": "series"}.get(str(item.get("Type")))
        if kind is None or not item.get("Name") or not item.get("Id"):
            return None
        ids = item.get("ProviderIds") or {}
        work = RemoteWork(
            kind=kind,
            remote_id=str(item["Id"]),
            title=str(item["Name"]),
            year=item.get("ProductionYear"),
            ids={
                k.lower(): str(v) for k, v in ids.items() if k.lower() in ("tvdb", "tmdb", "imdb")
            },
        )
        if kind == "movie":  # a movie is its own single "unit"; series units are fetched lazily
            data = item.get("UserData") or {}
            work.units = [
                RemoteUnit(
                    work.remote_id, 0, 1.0, bool(data.get("Played")),
                    parse_datetime(data.get("LastPlayedDate")),
                )
            ]  # fmt: skip
        return work

    async def units(self, work: RemoteWork) -> list[RemoteUnit]:
        data = await self._client.request(
            "GET",
            f"/Shows/{work.remote_id}/Episodes",
            {"userId": self.config.user_id, "EnableUserData": "true", "Limit": 5000},
        )
        units: list[RemoteUnit] = []
        for ep in _items(data)[0]:
            season, number = ep.get("ParentIndexNumber"), ep.get("IndexNumber")
            if isinstance(season, int) and isinstance(number, int):
                state = ep.get("UserData") or {}
                units.append(
                    RemoteUnit(
                        str(ep["Id"]),
                        season,
                        float(number),
                        bool(state.get("Played")),
                        parse_datetime(state.get("LastPlayedDate")),
                    )  # fmt: skip
                )
        return units

    # -- step 5: write watch state back ---------------------------------------------------
    async def push(self, unit: RemoteUnit, played: bool) -> None:
        path = f"/Users/{self.config.user_id}/PlayedItems/{quote(unit.remote_id)}"
        await self._client.request("POST" if played else "DELETE", path)

    # -- step 6: the operations the engine calls ------------------------------------------
    async def sync_in(self, ctx: SyncContext) -> SyncResult:
        return await run_sync(self, ctx, do_in=True, do_out=False)

    async def sync_out(self, ctx: SyncContext) -> SyncResult:
        return await run_sync(self, ctx, do_in=False, do_out=True)

    # -- step 8: webhook (optional) -------------------------------------------------------
    async def handle_webhook(
        self, ctx: SyncContext, payload: dict[str, Any], headers: Mapping[str, str]
    ) -> SyncResult:
        result = SyncResult()
        item_id = payload.get("ItemId")
        with result.guard(str(item_id or "?")):
            if not isinstance(item_id, str) or not item_id:
                raise IntegrationError("webhook payload has no ItemId")
            # Trust only the id; read the real state back from the server.
            item = await self._client.request(
                "GET",
                f"/Users/{self.config.user_id}/Items/{quote(item_id)}",
                {"EnableUserData": "true"},
            )
            work = self._work(item) if isinstance(item, dict) else None
            if work is None:
                result.skipped += 1  # an episode, music, ... (the full connector handles episodes)
            else:
                result.merge(await sync_single(self, ctx, work))
        return result

    # -- step 9: link on the media page (optional) ----------------------------------------
    async def media_info(self, media: MediaRef) -> MediaInfo | None:
        tmdb = media.external_ids.get("tmdb")
        if tmdb is None:
            return None
        data = await self._client.request(
            "GET",
            f"/Users/{self.config.user_id}/Items",
            {"Recursive": "true", "AnyProviderIdEquals": f"tmdb.{tmdb}", "Limit": 1},
        )
        items = _items(data)[0]
        if not items:
            return None
        url = f"{self.config.base_url}/web/index.html#!/details?id={quote(str(items[0]['Id']))}"
        return MediaInfo("available", "On Jellyfin", [MediaLink("Play in Jellyfin", url)])

    async def aclose(self) -> None:
        await self._client.aclose()


def _items(data: Any) -> tuple[list[dict[str, Any]], int | None]:
    if not isinstance(data, dict) or not isinstance(data.get("Items"), list):
        raise IntegrationError("Jellyfin sent an unexpected response")
    total = data.get("TotalRecordCount")
    return data["Items"], total if isinstance(total, int) else None
