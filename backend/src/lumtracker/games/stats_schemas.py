"""Response bodies of ``GET /api/games/stats`` (definitions in ``docs/games-stats.md``)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel

from lumtracker.games.schemas import GameKind


class Record(BaseModel):
    """Outcomes of one player over some plays (competitive and cooperative kept apart)."""

    plays: int
    competitive_plays: int
    wins: int
    losses: int
    draws: int
    undecided: int
    win_rate: float | None
    cooperative_plays: int
    cooperative_won: int
    cooperative_lost: int


class StatsTotals(BaseModel):
    plays: int
    games: int
    players: int
    hours_played: float
    plays_with_duration: int
    my_plays: int
    my_competitive_plays: int
    my_wins: int
    my_losses: int
    my_draws: int
    my_undecided: int
    my_win_rate: float | None
    cooperative_plays: int
    cooperative_won: int
    cooperative_lost: int


class HeadToHeadGame(BaseModel):
    """Head to head in one game: the plays together split like :class:`HeadToHead`."""

    game_id: int
    name: str
    plays_together: int
    my_wins: int
    their_wins: int
    draws: int
    neither: int
    undecided: int
    my_win_rate: float | None
    their_win_rate: float | None
    cooperative_won: int
    cooperative_lost: int


class HeadToHead(BaseModel):
    player_id: int
    name: str
    archived: bool
    plays_together: int
    competitive_plays: int
    decided_plays: int
    my_wins: int
    their_wins: int
    draws: int
    neither: int
    undecided: int
    my_win_rate: float | None
    their_win_rate: float | None
    cooperative_plays: int
    cooperative_won: int
    cooperative_lost: int
    current_streak: int
    best_streak_me: int
    best_streak_them: int
    last_played_at: datetime | None
    games: list[HeadToHeadGame]


class GameOpponent(BaseModel):
    player_id: int
    name: str
    plays: int
    wins: int
    win_rate: float | None


class GameStats(BaseModel):
    game_id: int
    name: str
    archived: bool
    plays: int
    my_plays: int
    my_wins: int
    my_losses: int
    my_draws: int
    my_win_rate: float | None
    cooperative_plays: int
    cooperative_won: int
    cooperative_lost: int
    average_score: float | None
    my_average_score: float | None
    opponents: list[GameOpponent]
    last_played_at: datetime | None


class PlayerStats(Record):
    player_id: int
    name: str
    is_me: bool
    archived: bool
    average_score: float | None
    average_rank: float | None


class ActivityPoint(BaseModel):
    period: str
    plays: int


class MostPlayedGame(BaseModel):
    game_id: int
    name: str
    plays: int


class FrequentOpponent(BaseModel):
    player_id: int
    name: str
    plays: int


class Activity(BaseModel):
    granularity: Literal["month", "year"]
    periods: list[ActivityPoint]
    most_played_games: list[MostPlayedGame]
    frequent_opponents: list[FrequentOpponent]
    available_years: list[int]


class StatsFilters(BaseModel):
    year: int | None
    game_id: int | None
    player_id: int | None
    include_archived: bool
    #: The play group the figures cover, or ``null`` for all plays.
    group_id: int | None = None
    #: The game kind the figures cover (``board``, ``video``, ``web``, ``other``), or ``null``.
    kind: GameKind | None = None


class PlayGroupStats(BaseModel):
    """One play group side by side with the others (same filters, not the group filter)."""

    group_id: int
    name: str
    archived: bool
    #: Every play tagged with the group (cooperative and undecided ones included).
    plays: int
    my_wins: int
    my_losses: int
    my_draws: int
    my_win_rate: float | None


class GamesStatsOut(BaseModel):
    filters: StatsFilters
    has_me: bool
    totals: StatsTotals
    head_to_head: list[HeadToHead]
    by_game: list[GameStats]
    players: list[PlayerStats]
    activity: Activity
    #: Every play group of the user (archived too) with the other filters applied, most plays first.
    #: Untagged plays are not listed. Ignores ``filters.group_id`` so the groups sit side by side.
    groups: list[PlayGroupStats]


class FavouriteGame(BaseModel):
    """The game a player has played most in the filter (ties: name, then game id)."""

    game_id: int
    name: str
    plays: int


class OverallPlayerStats(BaseModel):
    """One player's figures over every play they took part in (``GET /api/games/stats/overall``)."""

    player_id: int
    name: str
    is_me: bool
    archived: bool
    plays: int
    wins: int
    losses: int
    draws: int
    #: Wins over decided plays (wins + losses + draws); ``null`` when there are none.
    win_rate: float | None
    #: Mean position on an 8-player scale (1.0 first, 8.0 last) over the plays with an order.
    average_position_8: float | None
    favourite_game: FavouriteGame | None


class OverallStatsOut(BaseModel):
    filters: StatsFilters
    has_me: bool
    #: Players with at least one play in the filter, most plays first.
    players: list[OverallPlayerStats]
