"""Shared code of the Sonarr and Radarr connectors (Servarr API v3).

Not a connector itself (nothing is registered here; the leading underscore keeps it out of
the way, and the auto-loader simply imports it). Contains:

* :class:`ArrConfig`: the settings both connectors share, with a strict base-URL validator;
* :class:`ArrClient`: the HTTP client (``X-Api-Key`` header only, redirects disabled, timeouts,
  polite handling of ``429``, error mapping that never contains the key);
* ID mapping helpers (:func:`find_media`, :func:`monitor_resolution`);
* :class:`ArrIntegration`: connection test, import (``sync_in``), add/monitor (``sync_out``)
  and ``media_info`` templates, completed by small per-service hooks.

**No SSRF protection on purpose.** Sonarr and Radarr live on private networks (LAN addresses,
docker hostnames), which is exactly what the image cache's SSRF guard forbids. The base URL is
therefore only validated for shape (http/https, a host, no credentials) and can only be set by
an administrator. Do not reuse this client for URLs that unprivileged users can influence.
"""

from __future__ import annotations

import asyncio
import contextlib
from abc import abstractmethod
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, ClassVar
from urllib.parse import urlsplit

import httpx
from pydantic import Field, SecretStr, field_validator
from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.aggregation.matching import normalize_title
from lumtracker.integrations.base import (
    ConnectionStatus,
    Integration,
    MediaInfo,
    MediaRef,
    SyncContext,
    SyncResult,
    UnitRef,
)
from lumtracker.integrations.conflict import ItemState, Resolution, Winner
from lumtracker.integrations.errors import IntegrationError
from lumtracker.integrations.schema import IntegrationConfig
from lumtracker.library.service import add_entry, apply_changes
from lumtracker.models import (
    ExternalId,
    LibraryEntry,
    LibraryStatus,
    Media,
    MediaTitle,
    MediaType,
)

#: ``429`` is retried this many times (after ``Retry-After``, capped), then reported.
MAX_ATTEMPTS = 3
MAX_RETRY_DELAY = 30.0
#: Longest remote error text kept in a message.
MAX_REMOTE_TEXT = 200
QUEUE_PAGE_SIZE = 100
QUEUE_MAX_PAGES = 50

Sleep = Callable[[float], Awaitable[None]]


class ArrError(IntegrationError):
    """The Sonarr/Radarr API could not be used (message is safe to show an administrator)."""


class ArrAuthError(ArrError):
    """The API key was rejected (HTTP 401/403)."""


class ArrNotFound(ArrError):
    """HTTP 404 (an unknown path, e.g. a feature this version of the service lacks)."""


# -- configuration ---------------------------------------------------------------------


def normalize_base_url(value: str) -> str:
    """Validate and normalise a base URL: http(s) only, a host, no credentials; no trailing slash.

    A path is allowed (reverse proxies and Servarr's own "URL base", e.g. ``/sonarr``).
    """
    text = value.strip()
    try:
        parts = urlsplit(text)
        parts.port  # noqa: B018 - raises ValueError for an invalid port
    except ValueError:
        raise ValueError("not a valid URL") from None
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("must start with http:// or https://")
    if not parts.hostname:
        raise ValueError("must include a host name")
    if parts.username is not None or parts.password is not None or "@" in parts.netloc:
        raise ValueError("must not contain a user name or password (use the API key field)")
    if parts.query or parts.fragment:
        raise ValueError("must not contain a query string or fragment")
    return text.rstrip("/")


def parse_tag_ids(text: str) -> list[int]:
    """``"1, 4"`` -> ``[1, 4]``; blank -> ``[]``. Raises ``ValueError`` for anything else."""
    ids: list[int] = []
    for part in text.replace(";", ",").split(","):
        part = part.strip()
        if not part:
            continue
        if not part.isascii() or not part.isdigit():
            raise ValueError("must be a comma-separated list of tag ids, e.g. 1,4")
        value = int(part)
        if value not in ids:
            ids.append(value)
    return ids


class ArrConfig(IntegrationConfig):
    """Settings both connectors share. Choice fields are stored as the service's own ids."""

    base_url: str = Field(
        title="Server URL",
        description="Where the service lives, e.g. http://nas:8989 (include the URL base, if any)",
    )
    api_key: SecretStr = Field(
        title="API key", description="Settings > General > Security > API key in the service"
    )
    timeout_seconds: int = Field(
        default=20, ge=1, le=120, title="Timeout (seconds)", description="Per request"
    )
    root_folder_path: str | None = Field(
        default=None,
        title="Root folder",
        description="Path new items are added to, exactly as listed by 'Test connection'. "
        "Required to add items from LumTracker.",
    )
    quality_profile_id: int | None = Field(
        default=None,
        ge=1,
        title="Quality profile ID",
        description="Numeric id as listed by 'Test connection'. Required to add items.",
    )
    tags: str = Field(
        default="",
        title="Tag IDs",
        description="Comma-separated tag ids to put on added items, e.g. 1,4 (optional)",
    )
    search_on_add: bool = Field(
        default=True,
        title="Search on add",
        description="Start searching for downloads as soon as an item is added",
    )

    @field_validator("base_url")
    @classmethod
    def _check_base_url(cls, value: str) -> str:
        return normalize_base_url(value)

    @field_validator("root_folder_path")
    @classmethod
    def _blank_is_unset(cls, value: str | None) -> str | None:
        return value or None

    @field_validator("tags")
    @classmethod
    def _check_tags(cls, value: str) -> str:
        return ",".join(str(i) for i in parse_tag_ids(value))

    @property
    def tag_ids(self) -> list[int]:
        """The configured tag ids."""
        return parse_tag_ids(self.tags)


# -- HTTP client -----------------------------------------------------------------------


def _int(value: object) -> int | None:
    """A positive integer, or ``None`` (the services use ``0`` for "unknown")."""
    if isinstance(value, bool) or not isinstance(value, int | float | str):
        return None
    try:
        number = int(value)
    except (ValueError, OverflowError):
        return None
    return number if number > 0 else None


class ArrClient:
    """Servarr API v3 over HTTP. The key travels in the ``X-Api-Key`` header only."""

    def __init__(
        self,
        config: ArrConfig,
        *,
        service: str,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        self._service = service
        self._key = config.api_key.get_secret_value()
        self._sleep = sleep
        self._http = httpx.AsyncClient(
            base_url=config.base_url,
            headers={
                "X-Api-Key": self._key,
                "Accept": "application/json",
                "User-Agent": "LumTracker",
            },
            timeout=httpx.Timeout(float(config.timeout_seconds)),
            follow_redirects=False,  # the key must never be forwarded to another host
            transport=transport,
        )

    def _scrub(self, text: str) -> str:
        return text.replace(self._key, "***") if self._key else text

    @staticmethod
    def _retry_delay(response: httpx.Response, attempt: int) -> float:
        try:
            wanted = float(response.headers.get("Retry-After", ""))
        except ValueError:
            wanted = float(2**attempt)
        return min(max(wanted, 0.0), MAX_RETRY_DELAY)

    def _remote_message(self, response: httpx.Response) -> str:
        """The service's own explanation of a 4xx (Servarr returns ``[{errorMessage}]``)."""
        try:
            body = response.json()
        except ValueError:
            return ""
        texts: list[str] = []
        for entry in body if isinstance(body, list) else [body]:
            if isinstance(entry, dict):
                for name in ("errorMessage", "message", "error"):
                    if isinstance(entry.get(name), str):
                        texts.append(entry[name])
                        break
        return self._scrub("; ".join(texts))[:MAX_REMOTE_TEXT]

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: Mapping[str, Any] | None = None,
        json_body: Any = None,
    ) -> Any:
        """Send a request and return the decoded JSON (``None`` for an empty body)."""
        name = self._service
        response: httpx.Response | None = None
        for attempt in range(MAX_ATTEMPTS):
            try:
                response = await self._http.request(method, path, params=params, json=json_body)
            except httpx.TimeoutException:
                raise ArrError(f"{name} did not answer in time (timeout)") from None
            except httpx.HTTPError as exc:
                raise ArrError(f"cannot reach {name} ({type(exc).__name__})") from None
            if response.status_code == 429 and attempt < MAX_ATTEMPTS - 1:
                await self._sleep(self._retry_delay(response, attempt))
                continue
            break
        assert response is not None
        status = response.status_code
        if status in (401, 403):
            raise ArrAuthError(f"{name} rejected the API key (HTTP {status})")
        if status == 404:
            raise ArrNotFound(f"{name} has no {path} (HTTP 404); check the URL base and version")
        if status == 429:
            raise ArrError(f"{name} is rate limiting requests (HTTP 429); try again later")
        if 300 <= status < 400:
            raise ArrError(
                f"{name} redirected the request (HTTP {status}); redirects are not followed, "
                "so correct the server URL (http/https, URL base)"
            )
        if status >= 500:
            raise ArrError(f"{name} reported a server error (HTTP {status})")
        if status >= 400:
            detail = self._remote_message(response)
            raise ArrError(
                f"{name} rejected the request (HTTP {status})" + (f": {detail}" if detail else "")
            )
        if not response.content:
            return None
        try:
            return response.json()
        except ValueError:
            raise ArrError(
                f"{name} returned something that is not JSON; is the URL right?"
            ) from None

    async def get(self, path: str, **params: Any) -> Any:
        """GET ``path`` with query parameters."""
        return await self.request("GET", path, params=params or None)

    async def get_list(self, path: str, **params: Any) -> list[dict[str, Any]]:
        """GET a path that returns a JSON array of objects."""
        data = await self.get(path, **params)
        if not isinstance(data, list):
            raise ArrError(f"{self._service} returned an unexpected answer for {path}")
        return [row for row in data if isinstance(row, dict)]

    async def command(self, name: str, **body: Any) -> dict[str, Any]:
        """Queue a Servarr command (``EpisodeSearch``, ``MoviesSearch``); returns its record."""
        answer = await self.request("POST", "/api/v3/command", json_body={"name": name, **body})
        return answer if isinstance(answer, dict) else {}

    async def queue(self) -> list[dict[str, Any]]:
        """Every record of the download queue (paginated)."""
        records: list[dict[str, Any]] = []
        for page in range(1, QUEUE_MAX_PAGES + 1):
            data = await self.get("/api/v3/queue", page=page, pageSize=QUEUE_PAGE_SIZE)
            if not isinstance(data, dict):
                raise ArrError(f"{self._service} returned an unexpected queue answer")
            rows = [r for r in data.get("records") or [] if isinstance(r, dict)]
            records.extend(rows)
            total = _int(data.get("totalRecords")) or 0
            if not rows or len(records) >= total:
                break
        return records

    async def aclose(self) -> None:
        """Close the connection pool (idempotent)."""
        await self._http.aclose()


# -- choices shown to the administrator --------------------------------------------------


@dataclass
class ArrChoices:
    """What the remote offers for the settings that are stored as ids/paths."""

    root_folders: list[str] = field(default_factory=list)
    quality_profiles: dict[int, str] = field(default_factory=dict)
    language_profiles: dict[int, str] = field(default_factory=dict)
    tags: dict[int, str] = field(default_factory=dict)

    def describe(self) -> dict[str, str]:
        """Compact text per list, for ``ConnectionStatus.details`` (shown after a test)."""

        def named(values: Mapping[int, str]) -> str:
            return ", ".join(f"{i} = {n}" for i, n in values.items())

        out = {
            "root_folders": ", ".join(self.root_folders),
            "quality_profiles": named(self.quality_profiles),
            "tags": named(self.tags),
        }
        if self.language_profiles:
            out["language_profiles"] = named(self.language_profiles)
        return {k: v for k, v in out.items() if v}

    def problems(self, config: ArrConfig, language_profile_id: int | None = None) -> list[str]:
        """Configured values the remote does not know (they would make adding items fail)."""
        out: list[str] = []
        if config.root_folder_path and config.root_folder_path.rstrip("/\\") not in [
            r.rstrip("/\\") for r in self.root_folders
        ]:
            out.append(f"root folder {config.root_folder_path!r} does not exist")
        if config.quality_profile_id and config.quality_profile_id not in self.quality_profiles:
            out.append(f"quality profile {config.quality_profile_id} does not exist")
        if (
            language_profile_id
            and self.language_profiles
            and language_profile_id not in self.language_profiles
        ):
            out.append(f"language profile {language_profile_id} does not exist")
        out.extend(f"tag {t} does not exist" for t in config.tag_ids if t not in self.tags)
        return out


def _named(rows: Iterable[dict[str, Any]], label: str = "name") -> dict[int, str]:
    out: dict[int, str] = {}
    for row in rows:
        ident = _int(row.get("id"))
        if ident is not None:
            out[ident] = str(row.get(label) or ident)
    return out


# -- ID mapping ------------------------------------------------------------------------


async def find_media(
    session: AsyncSession, media_type: MediaType, ids: Mapping[str, str]
) -> Media | None:
    """The local item that already owns any of ``ids`` (``provider -> id``), oldest first."""
    conditions = [
        and_(ExternalId.provider == provider, ExternalId.external_id == value)
        for provider, value in ids.items()
    ]
    if not conditions:
        return None
    return await session.scalar(
        select(Media)
        .join(ExternalId, ExternalId.media_id == Media.id)
        .where(Media.media_type == media_type, or_(*conditions))
        .order_by(Media.id)
        .limit(1)
    )


def monitor_resolution(
    ctx: SyncContext, status: LibraryStatus, updated_at: datetime | None, monitored: bool
) -> Resolution | None:
    """Conflict between "I track this" (LumTracker) and "it is monitored" (the remote).

    Only entries that are ``planning`` or ``current`` want the item monitored; any other
    status expresses no wish, so there is nothing to decide (``None``). The remote has no
    change timestamp, so ``newest_wins`` resolves to LumTracker.
    """
    if status not in (LibraryStatus.PLANNING, LibraryStatus.CURRENT):
        return None
    local = ItemState(LibraryStatus.CURRENT, None, None, updated_at)
    remote = ItemState(
        LibraryStatus.CURRENT if monitored else LibraryStatus.PAUSED, None, None, None
    )
    return ctx.resolve(local, remote)


def _titles_match(wanted: str, candidates: Iterable[str]) -> bool:
    key = normalize_title(wanted)
    return bool(key) and any(normalize_title(c) == key for c in candidates)


@dataclass(frozen=True, slots=True)
class Tracked:
    """A library entry LumTracker wants on the remote (a snapshot, safe after the session)."""

    status: LibraryStatus
    updated_at: datetime | None
    title: str
    media_type: MediaType
    ids: dict[str, str]


# -- the shared connector --------------------------------------------------------------


class ArrIntegration[C: ArrConfig](Integration[C]):
    """Template of the two connectors. Subclasses fill in the hooks below."""

    #: ``Sonarr`` / ``Radarr``: matched against the remote's ``appName``.
    app_name: ClassVar[str]
    #: Library listing path, e.g. ``/api/v3/series``.
    list_path: ClassVar[str]
    #: Lookup path, e.g. ``/api/v3/series/lookup``.
    lookup_path: ClassVar[str]
    #: LumTracker media types this connector writes to the remote.
    local_types: ClassVar[tuple[MediaType, ...]]
    #: Provider whose id the remote needs to add an item (``tvdb`` / ``tmdb``).
    key_provider: ClassVar[str]
    #: The remote field holding that id (``tvdbId`` / ``tmdbId``).
    key_field: ClassVar[str]
    #: Whether the remote has language profiles (Sonarr v3 only).
    has_language_profiles: ClassVar[bool] = False

    def __init__(
        self,
        config: C,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep = asyncio.sleep,
    ) -> None:
        super().__init__(config)
        self.client = ArrClient(config, service=self.app_name, transport=transport, sleep=sleep)

    # -- hooks ------------------------------------------------------------------------

    @abstractmethod
    def _item_type(self, item: Mapping[str, Any]) -> MediaType:
        """LumTracker media type of a remote item."""

    @abstractmethod
    def _item_ids(self, item: Mapping[str, Any]) -> dict[str, str]:
        """``provider -> id`` of a remote item (only the ids that are known)."""

    @abstractmethod
    def _add_payload(self, lookup: dict[str, Any], media_type: MediaType) -> dict[str, Any]:
        """The POST body that adds a looked-up item."""

    async def _resolve_local(
        self, ctx: SyncContext, session: AsyncSession, item: Mapping[str, Any]
    ) -> Media | None:
        """Find or create the LumTracker item for a remote one; ``None`` when impossible."""
        media_type = self._item_type(item)
        ids = self._item_ids(item)
        media = await find_media(session, media_type, ids)
        if media is not None:
            return media
        tmdb = ids.get("tmdb")
        if tmdb is None or ctx.aggregation is None:
            return None
        result = await ctx.aggregation.materialize(session, "tmdb", tmdb, media_type)
        return result.media

    def _language_profile_id(self) -> int | None:
        return None

    def _item_title(self, item: Mapping[str, Any]) -> str:
        return str(item.get("title") or item.get("id") or "?")

    def _unmatched_text(self, item: Mapping[str, Any]) -> str:
        ids = ", ".join(f"{p}:{v}" for p, v in self._item_ids(item).items()) or "no ids"
        return (
            f"unmatched: no LumTracker item for this {self.app_name} entry ({ids}). Add it in "
            "LumTracker first, or make sure it has a TMDB id"
        )

    # -- connection -------------------------------------------------------------------

    async def choices(self) -> ArrChoices:
        """Root folders, profiles and tags the remote offers (the values the form needs)."""
        folders = await self.client.get_list("/api/v3/rootfolder")
        profiles = await self.client.get_list("/api/v3/qualityprofile")
        tags = await self.client.get_list("/api/v3/tag")
        languages: dict[int, str] = {}
        if self.has_language_profiles:
            with contextlib.suppress(ArrNotFound):  # removed in Sonarr v4
                languages = _named(await self.client.get_list("/api/v3/languageprofile"))
        return ArrChoices(
            root_folders=[str(f["path"]) for f in folders if f.get("path")],
            quality_profiles=_named(profiles),
            language_profiles=languages,
            tags=_named(tags, "label"),
        )

    async def test_connection(self) -> ConnectionStatus:
        try:
            status = await self.client.get("/api/v3/system/status")
            if not isinstance(status, dict):
                return ConnectionStatus(False, f"That does not look like {self.app_name}")
            app = str(status.get("appName") or "")
            if app and app.lower() != self.app_name.lower():
                return ConnectionStatus(
                    False, f"This server is {app}, not {self.app_name}; check the URL"
                )
            choices = await self.choices()
        except ArrError as exc:
            return ConnectionStatus(False, str(exc))
        details = {"version": str(status.get("version") or "unknown"), **choices.describe()}
        problems = choices.problems(self.config, self._language_profile_id())
        if problems:
            return ConnectionStatus(
                False,
                f"Connected, but {'; '.join(problems)}. Pick values from the details.",
                details,
            )
        return ConnectionStatus(True, f"Connected to {self.app_name} {details['version']}", details)

    # -- remote -> LumTracker ---------------------------------------------------------

    async def sync_in(self, ctx: SyncContext) -> SyncResult:
        if ctx.aggregation is None:
            raise IntegrationError("metadata aggregation is not available; cannot import")
        result = SyncResult()
        items = await self.client.get_list(self.list_path)
        await self._prepare_import(ctx)
        for item in items:
            with result.guard(self._item_title(item)):
                await self._import_item(ctx, result, item)
        return result

    async def _prepare_import(self, ctx: SyncContext) -> None:
        """Hook: load anything a whole import needs once."""

    async def _import_item(
        self, ctx: SyncContext, result: SyncResult, item: Mapping[str, Any]
    ) -> None:
        monitored = bool(item.get("monitored"))
        async with ctx.session() as session:
            media = await self._resolve_local(ctx, session, item)
            if media is None:
                result.add_error(self._item_title(item), self._unmatched_text(item))
                return
            entry = await session.scalar(
                select(LibraryEntry).where(
                    LibraryEntry.user_id == ctx.user_id, LibraryEntry.media_id == media.id
                )
            )
            if entry is None:
                status = LibraryStatus.PLANNING if monitored else LibraryStatus.PAUSED
                await add_entry(session, ctx.user_id, media.id, {"status": status})
                result.created += 1
                return
            res = monitor_resolution(ctx, entry.status, entry.updated_at, monitored)
            if res is None or res.winner is not Winner.REMOTE:
                result.skipped += 1
                if res is not None and res.conflict:
                    result.conflicts += 1
                return
            result.conflicts += int(res.conflict)
            apply_changes(entry, entry.media, {"status": LibraryStatus.PAUSED})
            result.updated += 1

    # -- LumTracker -> remote ---------------------------------------------------------

    def _require_add_settings(self) -> None:
        missing = []
        if not self.config.root_folder_path:
            missing.append("root folder")
        if not self.config.quality_profile_id:
            missing.append("quality profile")
        if missing:
            raise IntegrationError(
                f"set the {' and '.join(missing)} in the {self.app_name} settings "
                "(use 'Test connection' to see the choices) before adding items"
            )

    def _common_add_fields(self) -> dict[str, Any]:
        return {
            "rootFolderPath": self.config.root_folder_path,
            "qualityProfileId": self.config.quality_profile_id,
            "tags": self.config.tag_ids,
        }

    async def _tracked_entries(self, ctx: SyncContext) -> list[Tracked]:
        """Planning/current entries of our types, as plain snapshots."""
        async with ctx.session() as session:
            rows = (
                await session.execute(
                    select(LibraryEntry, Media)
                    .join(Media, Media.id == LibraryEntry.media_id)
                    .where(
                        LibraryEntry.user_id == ctx.user_id,
                        LibraryEntry.status.in_((LibraryStatus.PLANNING, LibraryStatus.CURRENT)),
                        Media.media_type.in_(self.local_types),
                    )
                    .order_by(Media.id)
                )
            ).all()
            return [
                Tracked(
                    entry.status,
                    entry.updated_at,
                    media.title,
                    media.media_type,
                    {e.provider: e.external_id for e in media.external_ids},
                )
                for entry, media in rows
            ]

    async def sync_out(self, ctx: SyncContext) -> SyncResult:
        self._require_add_settings()
        result = SyncResult()
        entries = await self._tracked_entries(ctx)
        existing = {
            key: item
            for item in await self.client.get_list(self.list_path)
            if (key := _int(item.get(self.key_field))) is not None
        }
        no_id: list[str] = []
        for tracked in entries:
            with result.guard(tracked.title):
                key = _int(tracked.ids.get(self.key_provider))
                if key is None:
                    no_id.append(tracked.title)
                    result.skipped += 1
                    continue
                item = existing.get(key)
                if item is None:
                    existing[key] = await self._add(key, tracked.media_type)
                    result.created += 1
                    continue
                res = monitor_resolution(
                    ctx, tracked.status, tracked.updated_at, bool(item.get("monitored"))
                )
                if res is not None and res.conflict:
                    result.conflicts += 1
                if res is None or res.winner is not Winner.LOCAL or not res.conflict:
                    result.skipped += 1
                    continue
                await self.client.request(
                    "PUT", f"{self.list_path}/{item['id']}", json_body={**item, "monitored": True}
                )
                result.updated += 1
        ctx.state["skipped_without_id"] = no_id[:50]
        if no_id:
            ctx.log.info(
                "%s: %d item(s) have no %s id and were not sent: %s",
                self.app_name,
                len(no_id),
                self.key_provider.upper(),
                ", ".join(no_id[:10]),
            )
        return result

    async def _add(self, key: int, media_type: MediaType) -> dict[str, Any]:
        found = [
            row
            for row in await self.client.get_list(
                self.lookup_path, term=f"{self.key_provider}:{key}"
            )
            if _int(row.get(self.key_field)) == key
        ]
        if not found:
            raise ArrError(f"{self.app_name} does not know {self.key_provider.upper()} id {key}")
        created = await self.client.request(
            "POST", self.list_path, json_body=self._add_payload(found[0], media_type)
        )
        return created if isinstance(created, dict) else {}

    # -- media page -------------------------------------------------------------------

    async def _safe_queue(self) -> list[dict[str, Any]]:
        """The download queue; a failure only costs the "downloading" detail."""
        try:
            return await self.client.queue()
        except ArrError:
            return []

    @abstractmethod
    async def _find_remote(self, media: MediaRef) -> dict[str, Any] | None:
        """The remote item for ``media`` (``None`` when it is not there or not ours)."""

    @abstractmethod
    async def _describe(self, item: dict[str, Any], media: MediaRef) -> MediaInfo:
        """Availability and links of a found item."""

    async def media_info(self, media: MediaRef) -> MediaInfo | None:
        item = await self._find_remote(media)
        return None if item is None else await self._describe(item, media)

    @staticmethod
    def _title_match(items: list[dict[str, Any]], title: str) -> dict[str, Any] | None:
        """The only item whose title equals ``title`` after normalisation, else ``None``."""
        hits = [
            i for i in items if _titles_match(title, [str(i.get("title") or ""), *_alt_titles(i)])
        ]
        return hits[0] if len(hits) == 1 else None

    # -- search -----------------------------------------------------------------------

    @abstractmethod
    async def _search(self, item: dict[str, Any], units: Sequence[UnitRef]) -> int:
        """Queue the search command for the remote ``item``; returns the commands queued."""

    async def search_units(self, media: MediaRef, units: Sequence[UnitRef]) -> int:
        if media.media_type not in {t.value for t in self.local_types}:
            return 0
        item = await self._find_remote(media)
        if item is None:
            raise ArrError(f"{self.app_name} does not have {media.title!r}; nothing to search")
        return await self._search(item, units)

    async def aclose(self) -> None:
        await self.client.aclose()


def _alt_titles(item: Mapping[str, Any]) -> list[str]:
    alts = item.get("alternateTitles")
    if not isinstance(alts, list):
        return []
    return [str(a["title"]) for a in alts if isinstance(a, dict) and a.get("title")]


async def title_index(session: AsyncSession, media_type: MediaType) -> dict[str, set[int]]:
    """``normalised title -> media ids`` for every item of ``media_type`` (all known titles)."""
    index: dict[str, set[int]] = {}
    rows = await session.execute(
        select(Media.id, Media.title).where(Media.media_type == media_type)
    )
    for media_id, title in rows:
        index.setdefault(normalize_title(title), set()).add(media_id)
    rows = await session.execute(
        select(MediaTitle.media_id, MediaTitle.title)
        .join(Media, Media.id == MediaTitle.media_id)
        .where(Media.media_type == media_type)
    )
    for media_id, title in rows:
        index.setdefault(normalize_title(title), set()).add(media_id)
    index.pop("", None)
    return index
