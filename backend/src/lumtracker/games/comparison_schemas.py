"""Response models of ``GET /api/games/players/{id}/comparisons``."""

from __future__ import annotations

from pydantic import BaseModel

from lumtracker.games.placement_schemas import PlacementFilters


class PlayerComparison(BaseModel):
    """How often another player finished above or below the player, over their shared plays."""

    player_id: int
    name: str
    archived: bool
    #: Shared plays where both have a position (the rate denominator).
    plays_compared: int
    #: Plays where the other player finished higher (better) than the player.
    higher: int
    #: Plays where the other player finished lower (worse) than the player.
    lower: int
    #: Plays where they finished level.
    equal: int
    higher_rate: float | None
    lower_rate: float | None


class ComparisonSkipped(BaseModel):
    """Shared plays left out of the comparison, by reason (one reason per play)."""

    cooperative: int
    solo: int
    no_order: int


class ComparisonsOut(BaseModel):
    player_id: int
    name: str
    filters: PlacementFilters
    skipped: ComparisonSkipped
    comparisons: list[PlayerComparison]
