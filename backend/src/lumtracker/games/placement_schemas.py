"""Response body of ``GET /api/games/players/{player_id}/placements``.

Definitions in ``docs/games-stats.md`` (Placement).
"""

from __future__ import annotations

from pydantic import BaseModel

from lumtracker.games.schemas import GameKind


class PlacementBin(BaseModel):
    """One bin of normalised placement: ``[low, high)``, the last bin also includes ``high`` (1)."""

    low: float
    high: float
    plays: int


class PlacementSkipped(BaseModel):
    """Plays the player took part in that have no placement, by reason (one reason per play)."""

    no_order: int
    cooperative: int
    solo: int


class PlacementFilters(BaseModel):
    year: int | None
    game_id: int | None
    group_id: int | None
    kind: GameKind | None


class PlayerCountBucket(BaseModel):
    """Placement over the plays with a number of participants in ``[min_players, max_players]``."""

    min_players: int
    #: ``null`` for the open-ended ``6+`` bucket.
    max_players: int | None
    plays: int
    average_normalised: float | None
    average_raw: float | None
    win_rate: float | None
    histogram: list[PlacementBin]


class GamePlacement(BaseModel):
    game_id: int
    name: str
    #: Plays with a placement (used plays).
    plays: int
    average_normalised: float | None
    win_rate: float | None


class PlacementOut(BaseModel):
    player_id: int
    name: str
    filters: PlacementFilters
    #: Plays with a placement.
    plays: int
    skipped: PlacementSkipped
    histogram: list[PlacementBin]
    average_normalised: float | None
    average_raw: float | None
    #: Average number of participants per used play (context for ``average_raw``).
    players_average_raw: float | None
    win_rate: float | None
    by_player_count: list[PlayerCountBucket]
    by_game: list[GamePlacement]
