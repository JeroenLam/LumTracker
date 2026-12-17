"""Response body of ``GET /api/games/rivalries`` (the who-beats-whom matrix).

Definitions in ``docs/games-stats.md`` (Rivalries).
"""

from __future__ import annotations

from pydantic import BaseModel

from lumtracker.games.schemas import GameKind


class RivalryFilters(BaseModel):
    year: int | None
    game_id: int | None
    group_id: int | None
    kind: GameKind | None


class RivalryTotals(BaseModel):
    #: Competitive plays with at least two participants in the filter (solo and co-op left out).
    plays: int
    #: Of those, the plays with a placement order (their pairs are decided).
    decided_plays: int
    #: Of those, the plays with no placement order (counted as played, never a win, loss or tie).
    undecided_plays: int


class RivalryPlayer(BaseModel):
    """A player who took part in a counted play. The "me" player is included, flagged ``is_me``."""

    player_id: int
    name: str
    is_me: bool
    archived: bool
    #: Counted plays this player took part in.
    plays: int
    #: Of those, the plays with a placement order.
    decided_plays: int


class RivalryCell(BaseModel):
    """Record of ``player_id`` against ``opponent_id`` (rows beat columns); every ordered pair."""

    player_id: int
    opponent_id: int
    #: Counted plays both took part in: ``decided_plays`` + ``undecided_plays``.
    plays: int
    #: Plays with a placement order: ``wins`` + ``losses`` + ``ties``.
    decided_plays: int
    #: Plays where ``player_id`` placed above ``opponent_id``.
    wins: int
    #: Plays where ``opponent_id`` placed above ``player_id``.
    losses: int
    #: Plays where both are tied in the placement order.
    ties: int
    undecided_plays: int


class RivalryPair(BaseModel):
    """An unordered pair of players, with the record of ``player_id`` against ``opponent_id``."""

    player_id: int
    name: str
    opponent_id: int
    opponent_name: str
    plays: int
    decided_plays: int
    wins: int
    losses: int
    ties: int


class RivalriesOut(BaseModel):
    filters: RivalryFilters
    totals: RivalryTotals
    #: Most plays first, then name (the "me" player is in the list like anyone else).
    players: list[RivalryPlayer]
    #: Every ordered pair of listed players (rows ``player_id``, columns ``opponent_id``), in the
    #: order of ``players`` for both. A pair that never met has zero counts.
    cells: list[RivalryCell]
    #: The pairs with the most plays (at most 10), closest record first among equal plays.
    top_rivalries: list[RivalryPair]
