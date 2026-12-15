"""Data shapes shared by the parsers, the matcher, the service and the HTTP layer.

Two families live here: plain dataclasses for the parsed (in-memory) import, and pydantic
models for everything that crosses the API boundary (reports, jobs, the backup document).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Literal

from pydantic import BaseModel, Field

from lumtracker.models import LibraryStatus, MediaType, ProgressSource, UnitKind
from lumtracker.portability.bgg_schemas import BggSummary

BACKUP_FORMAT = "lumtracker-backup"
BACKUP_VERSION = 1


class ImportSource(StrEnum):
    """Where an import comes from."""

    MAL = "mal"
    ANILIST = "anilist"
    BACKUP = "backup"
    #: BoardGameGeek user data into Games (own endpoints under ``/api/import/bgg``).
    BGG = "bgg"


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


class BackupMedia(BaseModel):
    """Enough of the media to find (or re-fetch) it on another installation."""

    media_type: MediaType
    title: str
    format: str | None = None
    external_ids: list[BackupExternalId] = Field(default_factory=list)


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


class BackupDocument(BaseModel):
    """The native, versioned backup document."""

    format: Literal["lumtracker-backup"] = "lumtracker-backup"
    version: int = Field(default=BACKUP_VERSION, ge=1)
    exported_at: datetime
    entries: list[BackupEntry]
    #: Absent in backups made before groups existed.
    groups: list[BackupGroup] = Field(default_factory=list)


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


class ImportReport(BaseModel):
    """What an import would do (the dry run)."""

    source: ImportSource
    total: int
    matched: list[MatchedOut]
    to_fetch: list[ToFetchOut]
    unmatched: list[UnmatchedOut]
    conflicts: list[ConflictOut]
    #: Matched entries already identical to the incoming data.
    unchanged: int
    warnings: list[str]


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
