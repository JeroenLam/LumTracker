"""Skill rating (Elo) of players: pure functions, no database.

The database-facing part (which plays, in which order, with which positions) is in
``games/rating_service.py``. Definitions and a worked example: ``docs/games-stats.md`` ("Rating").

Model, in short: every player starts at ``START_RATING``. Plays are replayed in order
(``played_at``, then ``play_id``). In a play with an order, each pair of participants is scored
from their positions (1 = first, ties share a position): 1 if the first placed higher, 0.5 for a
tie, 0 otherwise. Each participant moves by ``K_FACTOR`` times the mean over their opponents of
(score - expected score), where the expected score uses the ratings from before the play. For a
two-player play this is the usual Elo update. All changes of one play use the ratings from
before it.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from fractions import Fraction

#: Rating every player starts with, in every replay (all time, a year, a game, a group...).
START_RATING = 1500.0
#: Size of a rating change: two equal players, one winning, move by K/2 = 16 each.
K_FACTOR = 32.0
#: Most rating points returned per player; longer histories are downsampled.
HISTORY_MAX_POINTS = 200


@dataclass(frozen=True)
class RatedPlay:
    """A play that can be rated: its participants' positions (1 = first, lower is better).

    ``positions`` has one entry per participant; tied participants share the same position.
    Plays without an order, cooperative plays and solo plays are not passed in at all.
    """

    play_id: int
    game_id: int
    played_at: datetime
    positions: Mapping[int, Fraction]


@dataclass(frozen=True)
class RatingStep:
    """One point of a player's history: the rating after a play they took part in."""

    play_id: int
    game_id: int
    played_at: datetime
    rating: float
    change: float


@dataclass
class Replay:
    """Result of replaying a list of plays: final ratings and each player's history."""

    ratings: dict[int, float] = field(default_factory=dict)
    rated_plays: dict[int, int] = field(default_factory=dict)
    history: dict[int, list[RatingStep]] = field(default_factory=lambda: defaultdict(list))


def expected_score(rating: float, opponent: float) -> float:
    """Elo expected score of a player rated ``rating`` against ``opponent`` (between 0 and 1)."""
    return float(1.0 / (1.0 + 10.0 ** ((opponent - rating) / 400.0)))


def pair_score(mine: Fraction, theirs: Fraction) -> float:
    """Score of one participant against one opponent: 1 if placed higher, 0.5 tie, 0 lower."""
    if mine < theirs:
        return 1.0
    if mine == theirs:
        return 0.5
    return 0.0


def play_changes(
    ratings: Mapping[int, float],
    positions: Mapping[int, Fraction],
    k: float = K_FACTOR,
) -> dict[int, float]:
    """Rating change of every participant of one play, from the ratings before the play.

    Each participant's change is ``k`` times the mean over the other participants of
    ``pair_score - expected_score``, so a play moves the same total amount however many
    players it has. Participants are visited in id order (the result does not depend on it).
    """
    ids = sorted(positions)
    n = len(ids)
    changes: dict[int, float] = {}
    for i in ids:
        total = 0.0
        for j in ids:
            if j == i:
                continue
            total += pair_score(positions[i], positions[j]) - expected_score(ratings[i], ratings[j])
        changes[i] = k * total / (n - 1)
    return changes


def replay(
    plays: Iterable[RatedPlay],
    *,
    start: float = START_RATING,
    k: float = K_FACTOR,
) -> Replay:
    """Replay ``plays`` in order (``played_at``, then ``play_id``) from ``start`` ratings."""
    ordered = sorted(plays, key=lambda p: (p.played_at, p.play_id))
    out = Replay()
    for play in ordered:
        if len(play.positions) < 2:
            continue  # a solo play has no opponent to rate against
        for pid in play.positions:
            out.ratings.setdefault(pid, start)
        # Computed completely before any rating moves: all changes use the pre-play ratings.
        changes = play_changes(out.ratings, play.positions, k)
        for pid in sorted(changes):
            change = changes[pid]
            out.ratings[pid] += change
            out.rated_plays[pid] = out.rated_plays.get(pid, 0) + 1
            out.history[pid].append(
                RatingStep(
                    play_id=play.play_id,
                    game_id=play.game_id,
                    played_at=play.played_at,
                    rating=out.ratings[pid],
                    change=change,
                )
            )
    return out


def downsample[T](items: Sequence[T], max_points: int = HISTORY_MAX_POINTS) -> tuple[list[T], bool]:
    """At most ``max_points`` items, evenly spaced, always keeping the first and the last.

    Returns the items and whether any were dropped. Lists that fit are returned unchanged.
    """
    if max_points < 2:
        raise ValueError("max_points must be at least 2")
    n = len(items)
    if n <= max_points:
        return list(items), False
    idx = [round(i * (n - 1) / (max_points - 1)) for i in range(max_points)]
    return [items[i] for i in idx], True
