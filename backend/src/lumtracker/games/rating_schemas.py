"""Response body of ``GET /api/games/ratings``.

Definitions in ``docs/games-stats.md`` (Rating).
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from lumtracker.games.schemas import GameKind


class RatingConstants(BaseModel):
    """The constants of the model (``lumtracker/games/rating.py``)."""

    start_rating: float
    k_factor: float
    history_max_points: int


class RatingFilters(BaseModel):
    year: int | None
    game_id: int | None
    group_id: int | None
    kind: GameKind | None
    player_id: int | None


class RatingSkipped(BaseModel):
    """Plays that are not rated, by reason (one reason per play)."""

    cooperative: int
    solo: int
    no_order: int


class RatingStep(BaseModel):
    """One point of a player's history: the rating after a play they took part in."""

    play_id: int
    game_id: int
    played_at: datetime
    rating: float
    change: float


class RatingRow(BaseModel):
    """A player's rating over the filtered plays (``null`` when they have no rated play)."""

    player_id: int
    name: str
    rating: float | None
    #: Rated plays the player took part in (the ones that moved the rating).
    rated_plays: int
    #: Rating minus the starting rating (``null`` when unrated).
    rating_change: float | None


class PlayerRating(RatingRow):
    #: One point per rated play, oldest first; downsampled when there are more than the maximum.
    history: list[RatingStep]
    #: Rated plays in total (``len(history)`` unless ``history_sampled``).
    history_total: int
    history_sampled: bool


class GameRating(BaseModel):
    """The ratings of one game, from that game's plays only."""

    game_id: int
    name: str
    plays_used: int
    players: list[RatingRow]


class RatingsOut(BaseModel):
    constants: RatingConstants
    filters: RatingFilters
    #: Rated plays (competitive, with an order, at least two participants).
    plays_used: int
    skipped: RatingSkipped
    #: Every player in the filtered plays (plus ``player_id``), rated first by rating desc.
    players: list[PlayerRating]
    #: One entry per game with rated plays, most plays first then by name.
    by_game: list[GameRating]
