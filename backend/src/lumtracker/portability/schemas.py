"""Data shapes shared by the parsers, the matcher, the service and the HTTP layer.

Two families live here: plain dataclasses for the parsed (in-memory) import, and pydantic
models for everything that crosses the API boundary (reports, jobs, the backup document).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from lumtracker.games.schemas import GameKind
from lumtracker.models import LibraryStatus, MediaType, ProgressSource, UnitKind
from lumtracker.portability.bgg_schemas import BggSummary

BACKUP_FORMAT = "lumtracker-backup"
#: Version 2 added the ``games`` section, version 3 its play groups (``games.groups`` and
#: ``games.plays[].group_key``), version 4 the game kind (``games.games[].kind``), version 5 the
#: Steam app id (``games.games[].steam_app_id``). Versions 1 to 4 are still read; a game without a
#: kind restores as a board game, one without a Steam id has none.
BACKUP_VERSION = 5


class ImportSource(StrEnum):
    """Where an import comes from."""

    MAL = "mal"
    ANILIST = "anilist"
    BACKUP = "backup"
    #: BoardGameGeek user data into Games (own endpoints under ``/api/import/bgg``).
    BGG = "bgg"
    #: Goodreads library export (CSV); the header is checked against the claimed source.
    GOODREADS = "goodreads"
    #: StoryGraph library export (CSV).
    STORYGRAPH = "storygraph"


class ConflictPolicy(StrEnum):
    """What to do when the item is already in the library."""

    SKIP = "skip"
    OVERWRITE = "overwrite"
    MERGE_NEWER_PROGRESS = "merge-newer-progress"


# --- parsed import (in memory) ---------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class ExternalRef:
    """An id at an external provider. ``provider`` is the *namespace* (``mal``, ``anilist``)."""

    provider: str
    external_id: str


@dataclass(frozen=True, slots=True)
class UnitMark:
    """A consumed unit, identified independently of local row ids."""

    kind: UnitKind
    season_number: int
    number: float
    source: ProgressSource = ProgressSource.IMPORT
    completed_at: datetime | None = None


@dataclass(slots=True)
class ImportItem:
    """One list entry from an import file, normalised to LumTracker's vocabulary."""

    index: int
    media_type: MediaType
    title: str
    refs: tuple[ExternalRef, ...]
    status: LibraryStatus = LibraryStatus.PLANNING
    score: int | None = None  # 0-100
    progress: int = 0
    progress_volumes: int | None = None
    repeat_count: int = 0
    started_on: date | None = None
    completed_on: date | None = None
    notes: str | None = None
    #: Consumed units (backups only); other sources only carry counters.
    completed_units: tuple[UnitMark, ...] | None = None
    #: A faithful restore: ``None`` values clear existing data (backups). Other sources never
    #: erase data they simply do not have.
    exact: bool = False
    #: Per-season scores as ``(season_number, score)`` (backups only); ``None`` = not carried.
    season_scores: tuple[tuple[int, int], ...] | None = None
    #: Book CSVs: the authors as written in the file (used to check title matches).
    authors: tuple[str, ...] = ()
    #: A book added by hand (backups): the ``ManualBookIn`` fields to create it from when no
    #: local match or provider id is found. ``None`` for everything else.
    manual_book: dict[str, Any] | None = None
    #: Book CSVs: no local match yet; the provider lookup (ISBN, then title and author) runs
    #: once before matching and appends a provider reference to ``refs``.
    needs_lookup: bool = False
    #: Why the provider lookup found nothing (or was not run); becomes the "unmatched" reason.
    lookup_reason: str | None = None
    warnings: list[str] = field(default_factory=list)


@dataclass(frozen=True, slots=True)
class RejectedItem:
    """An entry that could not even be understood (no usable id, bad shape, ...)."""

    index: int
    title: str
    media_type: MediaType | None
    reason: str


@dataclass(frozen=True, slots=True)
class ParsedGroup:
    """A group of a backup: members are :attr:`ImportItem.index` values, in group order."""

    name: str
    members: tuple[tuple[int, str | None], ...]
    #: Item index of the member whose media is the cover.
    cover_index: int | None = None


@dataclass(slots=True)
class ParsedImport:
    """The result of parsing an upload or a fetched list."""

    source: ImportSource
    items: list[ImportItem] = field(default_factory=list)
    rejected: list[RejectedItem] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    #: Library groups (backups only).
    groups: list[ParsedGroup] = field(default_factory=list)
    #: Games, players and plays (backups of version 2 and later only).
    games: BackupGames | None = None

    @property
    def total(self) -> int:
        """Items plus rejected entries."""
        return len(self.items) + len(self.rejected)


# --- backup document -------------------------------------------------------------------------


class BackupExternalId(BaseModel):
    """An external id of the media (``provider`` is the id namespace)."""

    provider: str = Field(min_length=1, max_length=32)
    media_type: MediaType
    external_id: str = Field(min_length=1, max_length=128)


class BackupBook(BaseModel):
    """The facts of a book added by hand (issue #88); its ISBNs are the external ids."""

    subtitle: str | None = None
    authors: list[str] = Field(default_factory=list)
    publisher: str | None = None
    year: int | None = None
    language: str | None = None
    edition: str | None = None
    page_count: int | None = None
    description: str | None = None


class BackupMedia(BaseModel):
    """Enough of the media to find (or re-fetch) it on another installation."""

    media_type: MediaType
    title: str
    format: str | None = None
    external_ids: list[BackupExternalId] = Field(default_factory=list)
    #: ``manual`` for a book added by hand; restored from ``book`` when nothing matches.
    source: str | None = None
    book: BackupBook | None = None


class BackupUnit(BaseModel):
    """A consumed unit, by natural key."""

    kind: UnitKind
    season_number: int = Field(default=0, ge=0)
    number: float = Field(ge=0)
    source: ProgressSource = ProgressSource.MANUAL
    completed_at: datetime | None = None


class BackupSeasonScore(BaseModel):
    """The user's score of one season (0 = specials)."""

    season_number: int = Field(ge=0)
    score: int = Field(ge=0, le=100)


class BackupEntry(BaseModel):
    """One library entry."""

    media: BackupMedia
    status: LibraryStatus
    score: int | None = Field(default=None, ge=0, le=100)
    progress: int = Field(default=0, ge=0)
    progress_volumes: int | None = Field(default=None, ge=0)
    repeat_count: int = Field(default=0, ge=0)
    started_on: date | None = None
    completed_on: date | None = None
    notes: str | None = None
    completed_units: list[BackupUnit] = Field(default_factory=list)
    #: Absent in backups made before per-season scores existed.
    season_scores: list[BackupSeasonScore] = Field(default_factory=list)


class BackupGroupMember(BaseModel):
    """A group member, by its place in ``entries``."""

    entry_index: int = Field(ge=0)
    label: str | None = Field(default=None, max_length=100)


class BackupGroup(BaseModel):
    """A user-defined library group (see ``docs/groups.md``); members are in group order."""

    name: str = Field(min_length=1, max_length=200)
    #: Place in ``entries`` of the member whose cover represents the group.
    cover_entry_index: int | None = Field(default=None, ge=0)
    members: list[BackupGroupMember] = Field(default_factory=list)


_KEY = Field(min_length=1, max_length=64)


class BackupGame(BaseModel):
    """A game (board, video, web or other). ``key`` is local to the document (no database id)."""

    key: str = _KEY
    name: str = Field(min_length=1, max_length=256)
    #: Version 4. ``None`` in older documents: a new game restores as ``board``, an existing one
    #: keeps its kind.
    kind: GameKind | None = None
    bgg_id: int | None = Field(default=None, ge=1)
    #: Version 5: Steam app id of a game added from the Steam store (``None`` before).
    steam_app_id: int | None = Field(default=None, ge=1)
    year: int | None = Field(default=None, ge=1, le=3000)
    image_url: str | None = Field(default=None, max_length=1024)
    min_players: int | None = Field(default=None, ge=1, le=1000)
    max_players: int | None = Field(default=None, ge=1, le=1000)
    playing_time_minutes: int | None = Field(default=None, ge=1, le=100_000)
    weight: float | None = Field(default=None, ge=1, le=5)
    designers: list[str] = Field(default_factory=list, max_length=100)
    categories: list[str] = Field(default_factory=list, max_length=100)
    source: str = Field(default="manual", max_length=16)
    notes: str | None = Field(default=None, max_length=10_000)
    archived: bool = False


class BackupPlayer(BaseModel):
    """A player. The ``is_me`` player maps to the importing user's own player."""

    key: str = _KEY
    name: str = Field(min_length=1, max_length=128)
    colour: str | None = Field(default=None, max_length=32)
    archived: bool = False
    is_me: bool = False


class BackupPlayResult(BaseModel):
    """One player's outcome; ``is_winner`` is the stored value (also for co-op plays)."""

    player_key: str = _KEY
    score: float | None = None
    rank: int | None = Field(default=None, ge=1)
    is_winner: bool = False
    team: str | None = Field(default=None, max_length=64)


class BackupPlayGroup(BaseModel):
    """A play group (version 3). Absent in older backups, where every play is untagged."""

    key: str = _KEY
    name: str = Field(min_length=1, max_length=64)
    colour: str | None = Field(default=None, max_length=32)
    archived: bool = False


class BackupPlay(BaseModel):
    """A logged play of a game, with its results."""

    game_key: str = _KEY
    played_at: datetime
    duration_minutes: int | None = Field(default=None, ge=0)
    location: str | None = Field(default=None, max_length=256)
    notes: str | None = Field(default=None, max_length=10_000)
    cooperative: bool = False
    #: The play's group (a key of ``games.groups``); absent or ``null`` when untagged.
    group_key: str | None = None
    results: list[BackupPlayResult] = Field(default_factory=list, max_length=200)


class BackupGames(BaseModel):
    """The Games module's data (see ``docs/games.md``); absent in backups before version 2."""

    games: list[BackupGame] = Field(default_factory=list)
    players: list[BackupPlayer] = Field(default_factory=list)
    #: Play groups (version 3); absent before, so restoring such a backup creates none.
    groups: list[BackupPlayGroup] = Field(default_factory=list)
    plays: list[BackupPlay] = Field(default_factory=list)


class BackupDocument(BaseModel):
    """The native, versioned backup document."""

    format: Literal["lumtracker-backup"] = "lumtracker-backup"
    version: int = Field(default=BACKUP_VERSION, ge=1)
    exported_at: datetime
    entries: list[BackupEntry]
    #: Absent in backups made before groups existed.
    groups: list[BackupGroup] = Field(default_factory=list)
    #: Absent in backups made before version 2 (and when the module has no data to carry).
    games: BackupGames | None = None


# --- preview report --------------------------------------------------------------------------


class RefOut(BaseModel):
    """An external id."""

    provider: str
    external_id: str


class ItemOut(BaseModel):
    """Identification of one import entry in a report."""

    index: int
    title: str
    media_type: MediaType | None
    refs: list[RefOut]


class MatchedOut(ItemOut):
    """Found in the local database."""

    media_id: int
    media_title: str
    library_entry_id: int | None


class ToFetchOut(ItemOut):
    """Not known locally; will be fetched from a provider on commit."""

    provider: str
    external_id: str


class ToCreateOut(ItemOut):
    """A book added by hand that is not on this installation: created from the backup on commit."""


class UnmatchedOut(ItemOut):
    """Cannot be imported, with the reason."""

    reason: str


class FieldChange(BaseModel):
    """One field that differs between the library entry and the incoming data."""

    field: str
    current: str | int | None
    incoming: str | int | None


class ConflictOut(ItemOut):
    """Already in the library with different values."""

    media_id: int
    media_title: str
    library_entry_id: int
    changes: list[FieldChange]


class GamesPreview(BaseModel):
    """What restoring the Games section would do, per kind; ``existing`` rows are matched."""

    games_to_create: int = 0
    games_existing: int = 0
    groups_to_create: int = 0
    groups_existing: int = 0
    players_to_create: int = 0
    players_existing: int = 0
    plays_to_create: int = 0
    plays_existing: int = 0
    #: Plays that refer to something missing or break the play rules; they are skipped.
    plays_invalid: int = 0


class GamesRestored(BaseModel):
    """The outcome of restoring the Games section."""

    games_created: int = 0
    games_updated: int = 0
    games_skipped: int = 0
    groups_created: int = 0
    groups_updated: int = 0
    groups_skipped: int = 0
    players_created: int = 0
    players_updated: int = 0
    players_skipped: int = 0
    plays_created: int = 0
    plays_updated: int = 0
    plays_skipped: int = 0
    plays_invalid: int = 0


class ImportReport(BaseModel):
    """What an import would do (the dry run)."""

    source: ImportSource
    total: int
    matched: list[MatchedOut]
    to_fetch: list[ToFetchOut]
    #: Books added by hand that the backup restores as new books (no provider to look up).
    to_create: list[ToCreateOut] = Field(default_factory=list)
    unmatched: list[UnmatchedOut]
    conflicts: list[ConflictOut]
    #: Matched entries already identical to the incoming data.
    unchanged: int
    warnings: list[str]
    #: Present for backups that carry Games data.
    games: GamesPreview | None = None


# --- commit ----------------------------------------------------------------------------------


class ImportOptions(BaseModel):
    """Options of a commit."""

    on_conflict: ConflictPolicy = ConflictPolicy.SKIP
    #: When false, a plan that still contains unmatched entries is refused.
    skip_unmatched: bool = True


Outcome = Literal["created", "updated", "skipped", "unmatched", "failed"]


class ProblemOut(ItemOut):
    """An entry that was not imported, and why."""

    outcome: Outcome
    reason: str


class CommitReport(BaseModel):
    """The final result of a commit."""

    source: ImportSource
    total: int
    created: int
    updated: int
    skipped: int
    unmatched: int
    failed: int
    problems: list[ProblemOut]
    warnings: list[str]
    #: Groups of a backup that were created or received members.
    groups_restored: int = 0
    #: Present for backups that carry Games data.
    games: GamesRestored | None = None
    #: Details of a BoardGameGeek import (``source = bgg``); ``None`` for other sources.
    bgg: BggSummary | None = None


class Counters(BaseModel):
    """Live progress counters of an import."""

    total: int = 0
    processed: int = 0
    imported: int = 0
    skipped: int = 0
    unmatched: int = 0
    failed: int = 0

    def record(self, outcome: Outcome) -> None:
        """Count one finished entry."""
        self.processed += 1
        if outcome in ("created", "updated"):
            self.imported += 1
        else:
            setattr(self, outcome, getattr(self, outcome) + 1)
