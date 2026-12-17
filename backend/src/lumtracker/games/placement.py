"""Placement statistics of one player (``GET /api/games/players/{id}/placements``).

Exact definitions and a worked example: ``docs/games-stats.md`` ("Placement"). Positions and
normalised placements are exact fractions; they are rounded only when the response is built.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import UTC
from fractions import Fraction

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.games.placement_schemas import (
    GamePlacement,
    PlacementBin,
    PlacementFilters,
    PlacementOut,
    PlacementSkipped,
    PlayerCountBucket,
)
from lumtracker.games.schemas import GameKind
from lumtracker.games.stats import _in, _Play, _Tally, load_plays
from lumtracker.models import Game

NO_ORDER, COOPERATIVE, SOLO = "no_order", "cooperative", "solo"
#: Histogram bins over the whole history, and per player-count bucket.
BINS = 10
BUCKET_BINS = 5
#: Participant-count buckets: exact 2, 3, 4, 5 and the open-ended 6+ (``max`` None).
BUCKETS: list[tuple[int, int | None]] = [(2, 2), (3, 3), (4, 4), (5, 5), (6, None)]


@dataclass(frozen=True)
class _Used:
    """A play with a placement: the player's raw position and normalised placement."""

    play: _Play
    n: int
    raw: Fraction
    normalised: Fraction


def skip_reason(play: _Play) -> str | None:
    """Why a play has no placement before the order is looked at (``None`` when it may have one)."""
    if play.cooperative:
        return COOPERATIVE
    if len(play.results) < 2:
        return SOLO
    return None


def order_positions(play: _Play) -> dict[int, Fraction] | None:
    """Position of every participant, 1 = first, or ``None`` when the play has no order.

    The order is by rank (lower is better) when every participant has a rank, else by score
    (higher is better) when every participant has a score, else there is none. Participants
    that tie share the average of the positions they cover (two tied for first: 1.5 each).
    """
    results = play.results
    ranked = [(Fraction(r.rank), r.player_id) for r in results if r.rank is not None]
    if len(ranked) == len(results):
        keyed = ranked
    else:
        scored = [(-Fraction(r.score), r.player_id) for r in results if r.score is not None]
        if len(scored) != len(results):
            return None
        keyed = scored
    keyed.sort()
    positions: dict[int, Fraction] = {}
    i = 0
    while i < len(keyed):
        j = i
        while j + 1 < len(keyed) and keyed[j + 1][0] == keyed[i][0]:
            j += 1
        # The tied participants cover positions i+1 .. j+1.
        shared = Fraction(i + 1 + j + 1, 2)
        for _, pid in keyed[i : j + 1]:
            positions[pid] = shared
        i = j + 1
    return positions


def _normalised(raw: Fraction, n: int) -> Fraction:
    return (raw - 1) / (n - 1)


def _bin_index(x: Fraction, bins: int) -> int:
    return min(int(x * bins), bins - 1)


def _histogram(values: list[Fraction], bins: int) -> list[PlacementBin]:
    counts = [0] * bins
    for x in values:
        counts[_bin_index(x, bins)] += 1
    return [PlacementBin(low=i / bins, high=(i + 1) / bins, plays=counts[i]) for i in range(bins)]


def _mean(values: list[Fraction], digits: int) -> float | None:
    if not values:
        return None
    return round(float(sum(values, Fraction(0)) / len(values)), digits)


def _bucket_of(n: int) -> tuple[int, int | None] | None:
    for lo, hi in BUCKETS:
        if n >= lo and (hi is None or n <= hi):
            return (lo, hi)
    return None


async def placements(
    session: AsyncSession,
    user_id: int,
    player_id: int,
    name: str,
    *,
    year: int | None = None,
    game_id: int | None = None,
    group_id: int | None = None,
    kind: GameKind | None = None,
) -> PlacementOut:
    """Placement statistics of ``player_id`` (the caller has checked that the player is theirs)."""
    all_plays = await load_plays(session, user_id, game_id=game_id, kind=kind)
    games = {g.id: g for g in await session.scalars(select(Game).where(Game.user_id == user_id))}
    scoped = [
        p
        for p in all_plays.values()
        if _in(p, player_id)
        and (year is None or p.played_at.astimezone(UTC).year == year)
        and (group_id is None or p.group_id == group_id)
    ]

    # Win rates use every play of the scope (the stats page definition: cooperative plays and
    # undecided ones are left out of the rate by the outcome tally, solo plays are not).
    whole = _Tally()
    by_bucket: dict[tuple[int, int | None], _Tally] = defaultdict(_Tally)
    by_game_tally: dict[int, _Tally] = defaultdict(_Tally)
    skipped = {NO_ORDER: 0, COOPERATIVE: 0, SOLO: 0}
    used: list[_Used] = []
    for p in scoped:
        n = len(p.results)
        outcome = p.outcome(player_id)
        assert outcome is not None  # _in() above
        whole.add(outcome)
        by_game_tally[p.game_id].add(outcome)
        bucket = _bucket_of(n)
        if bucket is not None:
            by_bucket[bucket].add(outcome)
        reason = skip_reason(p)
        if reason is not None:
            skipped[reason] += 1
            continue
        positions = order_positions(p)
        if positions is None:
            skipped[NO_ORDER] += 1
            continue
        raw = positions[player_id]
        used.append(_Used(play=p, n=n, raw=raw, normalised=_normalised(raw, n)))

    buckets = []
    for lo, hi in BUCKETS:
        rows = [u for u in used if u.n >= lo and (hi is None or u.n <= hi)]
        buckets.append(
            PlayerCountBucket(
                min_players=lo,
                max_players=hi,
                plays=len(rows),
                average_normalised=_mean([u.normalised for u in rows], 4),
                average_raw=_mean([u.raw for u in rows], 2),
                win_rate=by_bucket[(lo, hi)].win_rate(),
                histogram=_histogram([u.normalised for u in rows], BUCKET_BINS),
            )
        )

    game_ids = {p.game_id for p in scoped}
    by_game = []
    for gid in game_ids:
        rows = [u for u in used if u.play.game_id == gid]
        by_game.append(
            GamePlacement(
                game_id=gid,
                name=games[gid].name,
                plays=len(rows),
                average_normalised=_mean([u.normalised for u in rows], 4),
                win_rate=by_game_tally[gid].win_rate(),
            )
        )
    by_game.sort(key=lambda g: (-g.plays, g.name.lower(), g.game_id))

    return PlacementOut(
        player_id=player_id,
        name=name,
        filters=PlacementFilters(year=year, game_id=game_id, group_id=group_id, kind=kind),
        plays=len(used),
        skipped=PlacementSkipped(**skipped),
        histogram=_histogram([u.normalised for u in used], BINS),
        average_normalised=_mean([u.normalised for u in used], 4),
        average_raw=_mean([u.raw for u in used], 2),
        players_average_raw=_mean([Fraction(u.n) for u in used], 2),
        win_rate=whole.win_rate(),
        by_player_count=buckets,
        by_game=by_game,
    )
