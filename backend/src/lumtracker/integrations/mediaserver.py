"""Shared building blocks of the Jellyfin and Plex connectors (and any future media server).

A *media server* connector only has to list the works on the server (with provider ids),
list the watch state of one work's episodes, and mark one item played or unplayed. Everything
else lives here so the two connectors behave identically:

* :func:`validate_http_url` and :class:`MediaServerClient`: an ``httpx`` client with redirects
  disabled, timeouts, and error mapping that never echoes URLs or credentials.
* :class:`LibraryIndex`: matches a remote work to the user's library through ``ExternalId``
  rows (``tvdb``/``tmdb``/``imdb``), then through normalised title + year, and **never guesses**
  when more than one entry fits.
* :func:`run_sync` / :func:`sync_work`: per-unit watch-state reconciliation under the
  instance's conflict policy, writing ``UnitProgress`` rows through the library service.
* Scrobbling (live watch tracking from playback webhooks): :func:`scrobble_enabled_field` /
  :func:`scrobble_threshold_field` (the per-instance settings), :func:`playback_ratio` and
  :func:`scrobble_single`, which marks exactly one unit played through the same reconciliation
  (so direction and conflict policy are respected) and ignores repeated events.

These services live on private networks by design, so the SSRF protections used for the image
cache are deliberately *not* applied here; only administrators can configure an instance.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from urllib.parse import urlsplit

import httpx
from pydantic import Field
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.integrations.base import SyncContext, SyncResult
from lumtracker.integrations.conflict import ItemState, Winner
from lumtracker.integrations.errors import IntegrationError
from lumtracker.library.service import mark_units
from lumtracker.models import (
    LibraryEntry,
    Media,
    MediaType,
    MediaUnit,
    ProgressSource,
    UnitKind,
    UnitProgress,
)

#: Provider ids (as ``ExternalId.provider``) used to match media servers to the library.
ID_PROVIDERS = ("tvdb", "tmdb", "imdb")
#: Upper bound of items read from one listing; beyond it the run reports a warning and stops.
MAX_ITEMS = 50_000

# -- URLs and HTTP ---------------------------------------------------------------------------


def validate_http_url(value: str) -> str:
    """A normalised http(s) URL without credentials (``ValueError`` otherwise)."""
    text = value.strip()
    parts = urlsplit(text)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValueError("must be an http:// or https:// URL")
    if parts.username is not None or parts.password is not None:
        raise ValueError("must not contain a user name or password")
    if parts.query or parts.fragment:
        raise ValueError("must not contain a query string or fragment")
    return text.rstrip("/")


def optional_url(value: str | None) -> str | None:
    """Like :func:`validate_http_url` but a blank value means "not set"."""
    if value is None or not value.strip():
        return None
    return validate_http_url(value)


def split_ids(text: str | None) -> list[str]:
    """``"a, b ,c"`` -> ``["a", "b", "c"]`` (blank entries dropped, order kept, no duplicates)."""
    out: list[str] = []
    for part in (text or "").split(","):
        part = part.strip()
        if part and part not in out:
            out.append(part)
    return out


class NotFound(IntegrationError):
    """The server answered 404 for a request."""


class MediaServerClient:
    """A small JSON-over-HTTP client: no redirects, bounded time, safe error messages.

    Credentials go in ``headers`` only. Error messages never contain the URL (query strings
    may carry item ids and search terms) or any header value.
    """

    def __init__(
        self,
        base_url: str,
        headers: Mapping[str, str],
        *,
        timeout_seconds: float,
        service: str,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._service = service
        self._http = httpx.AsyncClient(
            base_url=base_url.rstrip("/") + "/",
            headers=dict(headers),
            timeout=httpx.Timeout(timeout_seconds, connect=min(timeout_seconds, 10.0)),
            follow_redirects=False,
            transport=transport,
        )

    async def request(
        self,
        method: str,
        path: str,
        params: Mapping[str, Any] | None = None,
    ) -> Any:
        """Send a request; returns decoded JSON, or ``None`` for an empty body."""
        try:
            response = await self._http.request(
                method, path, params=dict(params) if params else None
            )
        except httpx.TimeoutException:
            raise IntegrationError(f"{self._service} did not answer in time") from None
        except httpx.HTTPError as exc:
            raise IntegrationError(f"cannot reach {self._service} ({type(exc).__name__})") from None
        status = response.status_code
        if status in (401, 403):
            raise IntegrationError(f"{self._service} rejected the credentials (HTTP {status})")
        if status == 404:
            raise NotFound(f"{self._service} does not know that item (HTTP 404)")
        if 300 <= status < 400:
            raise IntegrationError(
                f"{self._service} answered with a redirect (HTTP {status}); redirects are not "
                "followed, use the final address as the URL"
            )
        if status >= 400:
            raise IntegrationError(f"{self._service} answered HTTP {status}")
        if not response.content.strip():
            return None
        try:
            return response.json()
        except ValueError:
            raise IntegrationError(f"{self._service} sent a response that is not JSON") from None

    async def aclose(self) -> None:
        await self._http.aclose()


async def paginate(
    fetch: Callable[[int, int], Awaitable[tuple[list[dict[str, Any]], int | None]]],
    *,
    page_size: int,
    label: str,
    result: SyncResult,
    max_items: int = MAX_ITEMS,
) -> AsyncIterator[dict[str, Any]]:
    """Yield every item of a paged listing. ``fetch(start, size)`` returns ``(items, total)``.

    Stops after ``max_items`` and records a warning (a partial run) instead of reading a
    server of unbounded size.
    """
    start = 0
    while True:
        items, total = await fetch(start, page_size)
        for item in items:
            if start >= max_items:
                result.add_error(label, f"stopped after {max_items} items (limit reached)")
                return
            yield item
            start += 1
        if not items or len(items) < page_size or (total is not None and start >= total):
            return


# -- time ------------------------------------------------------------------------------------


def parse_datetime(value: object) -> datetime | None:
    """An ISO-8601 string or epoch seconds as an aware UTC datetime (``None`` if unusable)."""
    if isinstance(value, bool) or value is None:
        return None
    try:
        if isinstance(value, int | float):
            return datetime.fromtimestamp(float(value), tz=UTC)
        parsed = datetime.fromisoformat(str(value).strip().replace("Z", "+00:00"))
    except (ValueError, OverflowError, OSError):
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


# -- remote model ----------------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class RemoteUnit:
    """One episode (or the film itself) on the server, with the watch state of our user."""

    remote_id: str
    season: int
    number: float
    played: bool
    played_at: datetime | None = None

    @property
    def key(self) -> tuple[int, float]:
        return (self.season, float(self.number))


@dataclass(slots=True)
class RemoteWork:
    """A movie or series on the server."""

    kind: str  # "movie" | "series"
    remote_id: str
    title: str
    year: int | None = None
    #: ``tvdb``/``tmdb``/``imdb`` -> id, lowercase provider names.
    ids: dict[str, str] = field(default_factory=dict)
    #: ``None`` means "fetch lazily with :meth:`MediaServer.units`" (series).
    units: list[RemoteUnit] | None = None


class MediaServer(Protocol):
    """What a connector provides to :func:`run_sync`."""

    source: ProgressSource

    def works(self, result: SyncResult) -> AsyncIterator[RemoteWork]: ...

    async def units(self, work: RemoteWork) -> list[RemoteUnit]: ...

    async def push(self, unit: RemoteUnit, played: bool) -> None: ...


# -- title normalisation and matching --------------------------------------------------------

_YEAR_SUFFIX = re.compile(r"\s*[(\[](\d{4})[)\]]\s*$")
_NON_WORD = re.compile(r"[^\w]+", re.UNICODE)


def split_title_year(title: str) -> tuple[str, int | None]:
    """``"Dune (2021)"`` -> ``("Dune", 2021)``."""
    m = _YEAR_SUFFIX.search(title)
    if m:
        return title[: m.start()], int(m.group(1))
    return title, None


def normalise_title(title: str) -> str:
    """Lowercase, accent-free, punctuation-free form used for the title fallback."""
    text = unicodedata.normalize("NFKD", title.replace("&", " and "))
    text = "".join(c for c in text if not unicodedata.combining(c))
    return _NON_WORD.sub(" ", text.casefold()).strip()


@dataclass(frozen=True, slots=True)
class Match:
    """Outcome of matching one remote work."""

    entry_id: int | None
    #: ``id`` | ``title`` | ``unmatched`` | ``ambiguous``
    how: str
    detail: str = ""


@dataclass(slots=True)
class _Candidate:
    entry_id: int
    kind: str
    year: int | None
    ids: dict[str, str]


class LibraryIndex:
    """The user's movie/series entries, indexed for matching. Built once per run."""

    def __init__(self) -> None:
        self._by_id: dict[tuple[str, str, str], set[int]] = defaultdict(set)
        self._by_title: dict[tuple[str, str], set[int]] = defaultdict(set)
        self._candidates: dict[int, _Candidate] = {}

    @property
    def entry_ids(self) -> set[int]:
        return set(self._candidates)

    @classmethod
    async def load(cls, session: AsyncSession, user_id: int) -> LibraryIndex:
        index = cls()
        entries = await session.scalars(
            select(LibraryEntry).where(
                LibraryEntry.user_id == user_id,
                LibraryEntry.media.has(Media.media_type.in_([MediaType.MOVIE, MediaType.SERIES])),
            )
        )
        for entry in entries:
            media = entry.media
            if media.media_type not in (MediaType.MOVIE, MediaType.SERIES):
                continue
            kind = media.media_type.value
            year = media.start_date.year if media.start_date else media.season_year
            ids = {
                x.provider: x.external_id for x in media.external_ids if x.provider in ID_PROVIDERS
            }
            index._candidates[entry.id] = _Candidate(entry.id, kind, year, ids)
            for provider, external in ids.items():
                index._by_id[(kind, provider, external.lower())].add(entry.id)
            titles = {media.title, *(t.title for t in media.titles)}
            for title in titles:
                norm = normalise_title(split_title_year(title)[0])
                if norm:
                    index._by_title[(kind, norm)].add(entry.id)
        return index

    def match(self, work: RemoteWork) -> Match:
        """Find the one library entry for ``work``, or say why there is none."""
        by_id: set[int] = set()
        for provider, value in work.ids.items():
            if provider in ID_PROVIDERS and value:
                by_id |= self._by_id.get((work.kind, provider, value.lower()), set())
        if len(by_id) == 1:
            return Match(next(iter(by_id)), "id")
        if len(by_id) > 1:
            return Match(None, "ambiguous", f"its ids match {len(by_id)} different library entries")

        base, suffix_year = split_title_year(work.title)
        year = work.year or suffix_year
        norm = normalise_title(base)
        found = self._by_title.get((work.kind, norm), set()) if norm else set()
        candidates = [self._candidates[i] for i in sorted(found)]
        # A candidate that has a different id for a provider the server also reports is a
        # different work with the same name (a remake), not a match.
        candidates = [
            c
            for c in candidates
            if not any(c.ids[p] != work.ids[p] for p in c.ids.keys() & work.ids.keys())
        ]
        if year is not None:
            exact = [c for c in candidates if c.year == year]
            candidates = exact or [c for c in candidates if c.year is None]
        if len(candidates) == 1:
            return Match(candidates[0].entry_id, "title")
        if len(candidates) > 1:
            return Match(None, "ambiguous", f"{len(candidates)} library entries share that title")
        return Match(None, "unmatched")


# -- the sync report -------------------------------------------------------------------------


@dataclass
class Report:
    """What matching did in one run (stored in ``ctx.state['report']``, no secrets)."""

    works: int = 0
    matched_by_id: int = 0
    matched_by_title: int = 0
    unmatched: int = 0
    ambiguous: int = 0
    duplicates: int = 0
    unmapped_units: int = 0
    unmatched_titles: list[str] = field(default_factory=list)
    ambiguous_titles: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        return {
            "works": self.works,
            "matched_by_id": self.matched_by_id,
            "matched_by_title": self.matched_by_title,
            "unmatched": self.unmatched,
            "ambiguous": self.ambiguous,
            "duplicates": self.duplicates,
            "unmapped_units": self.unmapped_units,
            "unmatched_titles": self.unmatched_titles[:20],
            "ambiguous_titles": self.ambiguous_titles[:20],
        }


# -- reconciliation --------------------------------------------------------------------------


def _label(unit: RemoteUnit, title: str) -> str:
    if unit.season or unit.number != 1.0:
        return f"{title} S{unit.season:02d}E{unit.number:g}"
    return title


@dataclass
class _Plan:
    unit: MediaUnit
    group: list[RemoteUnit]
    remote_played: bool
    local_final: bool
    conflict: bool
    pushes: list[tuple[RemoteUnit, bool]] = field(default_factory=list)


def _group_by_key(units: list[RemoteUnit]) -> dict[tuple[int, float], list[RemoteUnit]]:
    grouped: dict[tuple[int, float], list[RemoteUnit]] = defaultdict(list)
    for unit in units:
        grouped[unit.key].append(unit)
    return grouped


def _state(watched: bool, when: datetime | None) -> ItemState:
    return ItemState(None, 1 if watched else 0, None, when)


async def _reconcile_local(
    ctx: SyncContext,
    entry_id: int,
    units: list[RemoteUnit],
    snapshot: set[int],
    *,
    do_in: bool,
    do_out: bool,
    source: ProgressSource,
) -> tuple[list[_Plan], int, int, int]:
    """The database half: decide per unit, apply local changes. Returns plans and counters."""
    plans: list[_Plan] = []
    conflicts = changed = unmapped = 0
    async with ctx.session() as session:
        entry = await session.get(LibraryEntry, entry_id)
        if entry is None:  # deleted while the run was going
            return plans, conflicts, changed, unmapped
        media_units = (
            await session.scalars(
                select(MediaUnit).where(
                    MediaUnit.media_id == entry.media_id,
                    MediaUnit.kind.in_([UnitKind.EPISODE, UnitKind.MOVIE]),
                )
            )
        ).all()
        by_key = {(u.season_number, float(u.number)): u for u in media_units}
        rows = {
            r.unit_id: r
            for r in await session.scalars(
                select(UnitProgress).where(UnitProgress.entry_id == entry.id)
            )
        }
        mark: list[tuple[int, datetime | None]] = []
        unmark: list[int] = []
        for key, group in _group_by_key(units).items():
            unit = by_key.get(key)
            if unit is None:
                unmapped += len(group)
                continue
            row = rows.get(unit.id)
            remote_played = any(g.played for g in group)
            played_at = max((g.played_at for g in group if g.played_at), default=None)
            known = unit.id in snapshot
            local = (
                _state(True, row.completed_at)
                if row
                else (_state(False, entry.updated_at) if known else None)
            )
            remote = (
                _state(True, played_at)
                if remote_played
                else (_state(False, None) if known else None)
            )
            res = ctx.resolve(local, remote)
            plan = _Plan(unit, group, remote_played, row is not None, res.conflict)
            plans.append(plan)
            if res.state is None:
                continue
            watched = res.state.progress == 1
            if res.winner is Winner.REMOTE and do_in:
                conflicts += int(res.conflict)
                if watched and row is None:
                    mark.append((unit.id, played_at))
                    plan.local_final = True
                elif not watched and row is not None:
                    unmark.append(unit.id)
                    plan.local_final = False
            elif res.winner is Winner.LOCAL and do_out:
                conflicts += int(res.conflict)
                plan.pushes = [(g, watched) for g in group if g.played != watched]
        if mark:
            await mark_units(
                session,
                entry,
                unit_ids=[uid for uid, _ in mark],
                through_number=None,
                kind=None,
                completed=True,
                source=source,
            )
            for uid, when in mark:
                if when is not None:
                    await session.execute(
                        update(UnitProgress)
                        .where(UnitProgress.entry_id == entry.id, UnitProgress.unit_id == uid)
                        .values(completed_at=when)
                    )
        if unmark:
            await mark_units(
                session,
                entry,
                unit_ids=unmark,
                through_number=None,
                kind=None,
                completed=False,
                source=source,
            )
        changed = len(mark) + len(unmark)
    return plans, conflicts, changed, unmapped


async def sync_work(
    server: MediaServer,
    ctx: SyncContext,
    result: SyncResult,
    work: RemoteWork,
    entry_id: int,
    snapshots: dict[str, list[int]],
    report: Report,
    *,
    do_in: bool,
    do_out: bool,
) -> None:
    """Reconcile the watch state of one matched work and update ``snapshots`` and ``result``."""
    units = work.units if work.units is not None else await server.units(work)
    snapshot = set(snapshots.get(str(entry_id), []))
    plans, conflicts, changed, unmapped = await _reconcile_local(
        ctx, entry_id, units, snapshot, do_in=do_in, do_out=do_out, source=server.source
    )
    report.unmapped_units += unmapped
    result.conflicts += conflicts
    attempted: set[str] = set()
    for plan in plans:
        remote_final = plan.remote_played
        for remote_unit, desired in plan.pushes:
            if remote_unit.remote_id in attempted:
                continue
            attempted.add(remote_unit.remote_id)
            with result.guard(_label(remote_unit, work.title)):
                await server.push(remote_unit, desired)
                changed += 1
                remote_final = desired  # only reached when the push succeeded
        keep = (plan.local_final and remote_final) or (
            plan.conflict and plan.local_final != remote_final
        )
        snapshot.discard(plan.unit.id)
        if keep:
            snapshot.add(plan.unit.id)
    if snapshot:
        snapshots[str(entry_id)] = sorted(snapshot)
    else:
        snapshots.pop(str(entry_id), None)
    if changed:
        result.updated += 1
    else:
        result.skipped += 1


async def match_and_sync(
    server: MediaServer,
    ctx: SyncContext,
    result: SyncResult,
    index: LibraryIndex,
    work: RemoteWork,
    snapshots: dict[str, list[int]],
    report: Report,
    seen: set[int],
    *,
    do_in: bool,
    do_out: bool,
) -> None:
    """Match ``work`` against the library and reconcile it (never guessing)."""
    report.works += 1
    match = index.match(work)
    if match.entry_id is None:
        if match.how == "ambiguous":
            report.ambiguous += 1
            report.ambiguous_titles.append(work.title)
            result.add_error(work.title, f"ambiguous, not synced: {match.detail}")
        else:
            report.unmatched += 1
            report.unmatched_titles.append(work.title)
            result.skipped += 1
        return
    if match.entry_id in seen:
        report.duplicates += 1
        result.skipped += 1
        return
    seen.add(match.entry_id)
    if match.how == "id":
        report.matched_by_id += 1
    else:
        report.matched_by_title += 1
    await sync_work(
        server, ctx, result, work, match.entry_id, snapshots, report, do_in=do_in, do_out=do_out
    )


def _load_snapshots(ctx: SyncContext) -> dict[str, list[int]]:
    raw = ctx.state.get("snapshot")
    if not isinstance(raw, dict):
        return {}
    return {str(k): [int(i) for i in v] for k, v in raw.items() if isinstance(v, list)}


async def run_sync(
    server: MediaServer, ctx: SyncContext, *, do_in: bool, do_out: bool
) -> SyncResult:
    """Walk the server's works and reconcile each tracked one with the library."""
    result = SyncResult()
    report = Report()
    snapshots = _load_snapshots(ctx)
    async with ctx.session() as session:
        index = await LibraryIndex.load(session, ctx.user_id)
    seen: set[int] = set()
    async for work in server.works(result):
        with result.guard(work.title):
            await match_and_sync(
                server, ctx, result, index, work, snapshots, report, seen,
                do_in=do_in, do_out=do_out,
            )  # fmt: skip
    live = index.entry_ids
    ctx.state["snapshot"] = {k: v for k, v in snapshots.items() if int(k) in live}
    ctx.state["last_sync_in" if do_in else "last_sync_out"] = ctx.now().isoformat()
    ctx.state["report"] = report.as_dict()
    ctx.log.info(
        "%s sync: %d works, %d matched by id, %d by title, %d unmatched, %d ambiguous",
        server.source.value,
        report.works,
        report.matched_by_id,
        report.matched_by_title,
        report.unmatched,
        report.ambiguous,
    )
    return result


async def sync_single(server: MediaServer, ctx: SyncContext, work: RemoteWork) -> SyncResult:
    """Apply one work (a webhook event): remote -> LumTracker only."""
    result = SyncResult()
    report = Report()
    snapshots = _load_snapshots(ctx)
    async with ctx.session() as session:
        index = await LibraryIndex.load(session, ctx.user_id)
    with result.guard(work.title):
        await match_and_sync(
            server, ctx, result, index, work, snapshots, report, set(), do_in=True, do_out=False
        )
    ctx.state["snapshot"] = {k: v for k, v in snapshots.items() if int(k) in index.entry_ids}
    ctx.state["last_webhook"] = ctx.now().isoformat()
    return result


# -- scrobbling ------------------------------------------------------------------------------

#: Default percentage of the runtime at which a play counts as watched.
DEFAULT_SCROBBLE_THRESHOLD = 90
#: A second event for the same server item inside this window is ignored (servers send
#: progress events every few seconds, so one play produces many events past the threshold).
SCROBBLE_DEDUPE = timedelta(minutes=10)
_MAX_DEDUPE_KEYS = 100


def scrobble_enabled_field() -> Any:
    """The shared ``scrobble`` setting (a pydantic ``Field``) of the media server configs."""
    return Field(
        default=True,
        title="Scrobble playback",
        description="Mark an episode/movie watched while it is played (from the media server's "
        "playback webhook events), not only on the next sync",
    )


def scrobble_threshold_field() -> Any:
    """The shared ``scrobble_threshold`` setting: percent of the runtime that counts as watched."""
    return Field(
        default=DEFAULT_SCROBBLE_THRESHOLD,
        ge=1,
        le=100,
        title="Watched threshold (%)",
        description="A play counts as watched once this percentage of the runtime was reached "
        "(or the server reports it as played). Default 90.",
    )


def _number(value: object) -> float | None:
    """An int/float, or a numeric string (templates often quote everything), else ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        try:
            return float(value.strip())
        except ValueError:
            return None
    return None


def playback_ratio(position: object, duration: object) -> float | None:
    """``position / duration`` as a fraction, or ``None`` if either is missing or unusable.

    Both must be in the same unit (Jellyfin ticks, Plex milliseconds); numeric strings are
    accepted. Values above the runtime are clamped to 1.0; a non-positive duration yields ``None``.
    """
    pos, dur = _number(position), _number(duration)
    if pos is None or dur is None or dur <= 0 or pos < 0:
        return None
    return min(1.0, pos / dur)


def mark_units_played(work: RemoteWork, when: datetime) -> None:
    """Flag every unit of ``work`` as played at ``when`` (the scrobble's own claim)."""
    if work.units is not None:
        work.units = [replace(u, played=True, played_at=when) for u in work.units]


def scrobble_seen(ctx: SyncContext, dedupe_key: str) -> bool:
    """Was ``dedupe_key`` scrobbled within :data:`SCROBBLE_DEDUPE`? (Checked before any I/O.)"""
    recent = ctx.state.get("scrobbled")
    seen = parse_datetime(recent.get(dedupe_key)) if isinstance(recent, dict) else None
    return seen is not None and timedelta(0) <= ctx.now() - seen < SCROBBLE_DEDUPE


async def scrobble_single(
    server: MediaServer, ctx: SyncContext, work: RemoteWork, *, dedupe_key: str
) -> SyncResult:
    """Apply one finished play (``work.units`` flagged played) as a progress write.

    It goes through :func:`sync_single`, so the instance's conflict policy decides when
    LumTracker disagrees, an already watched unit is left untouched and only the units in
    ``work`` are ever written. On success ``dedupe_key`` is remembered (see
    :func:`scrobble_seen`; only ids and times, newest 100 kept).
    """
    result = await sync_single(server, ctx, work)
    if not result.failed:
        recent = ctx.state.get("scrobbled")
        recent = dict(recent) if isinstance(recent, dict) else {}
        recent[dedupe_key] = ctx.now().isoformat()
        newest = sorted(recent.items(), key=lambda kv: str(kv[1]), reverse=True)
        ctx.state["scrobbled"] = dict(newest[:_MAX_DEDUPE_KEYS])
    return result
