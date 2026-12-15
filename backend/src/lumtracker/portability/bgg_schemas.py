"""API shapes of the BoardGameGeek import (see ``docs/import-export.md``)."""

from __future__ import annotations

from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints

#: BGG user names: letters, digits, spaces, ``_ - .``.
USERNAME_PATTERN = r"^[\w .\-]+$"


class BggConflictPolicy(StrEnum):
    """What to do with a game or play that already exists."""

    SKIP = "skip"
    MERGE = "merge"
    OVERWRITE = "overwrite"


class BggImportRequest(BaseModel):
    """Body of ``POST /api/import/bgg/preview`` and ``/commit``."""

    username: str = Field(min_length=1, max_length=64, pattern=USERNAME_PATTERN)
    #: Names (BGG player names or usernames, case-insensitive) that mean "me". Empty: the
    #: BGG username.
    me_names: list[Annotated[str, StringConstraints(max_length=128)]] = Field(
        default_factory=list, max_length=10
    )
    import_collection: bool = True
    import_plays: bool = True
    #: Fetch image, year and player counts of new games from BGG (one request per game, 1/s).
    fetch_details: bool = False
    on_conflict: BggConflictPolicy = BggConflictPolicy.SKIP


class BggStatus(BaseModel):
    """Whether the server can reach BGG at all."""

    configured: bool
    message: str | None = None


class BggRejectedPlay(BaseModel):
    """A BGG play that cannot be imported."""

    play_id: int | None
    reason: str


class BggPreview(BaseModel):
    """The dry run of a BGG import (nothing is written)."""

    username: str
    collection_items: int
    plays_found: int
    #: Plays/pages beyond the limits were left out.
    truncated: bool
    games_to_create: int
    games_existing: int
    players_to_create: list[str]
    players_existing: int
    #: Names of the BGG play lines that map to your "me" player.
    me_matches: list[str]
    #: ``me_names`` entries that appear in none of the plays.
    unknown_me_names: list[str]
    plays_to_create: int
    #: Plays already in LumTracker (same game, day, players and location).
    plays_existing: int
    rejected: list[BggRejectedPlay]
    warnings: list[str]


class BggSummary(BaseModel):
    """Details of a finished BGG import (``CommitReport.bgg``)."""

    username: str
    games_created: int = 0
    games_updated: int = 0
    games_skipped: int = 0
    players_created: int = 0
    plays_created: int = 0
    plays_updated: int = 0
    plays_skipped: int = 0
    plays_failed: int = 0
    truncated: bool = False
