"""Finishing comparisons of one player with each other player.

Served by ``GET /api/games/players/{id}/comparisons``. For every play the player took part in,
a play counts for another player when both have a position in it (see
``placement.order_positions``), once per other player. ``higher``, ``lower`` and ``equal`` add
up to ``plays_compared``; the rates are over those plays. Cooperative and solo plays, and plays
without an order, are left out.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.games.comparison_schemas import (
    ComparisonSkipped,
    ComparisonsOut,
    PlayerComparison,
)
from lumtracker.games.placement import COOPERATIVE, NO_ORDER, SOLO, order_positions, skip_reason
from lumtracker.games.placement_schemas import PlacementFilters
from lumtracker.games.schemas import GameKind
from lumtracker.games.stats import _in, load_plays
from lumtracker.models import Player


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


async def comparisons(
    session: AsyncSession,
    user_id: int,
    player_id: int,
    name: str,
    *,
    year: int | None = None,
    game_id: int | None = None,
    group_id: int | None = None,
    kind: GameKind | None = None,
) -> ComparisonsOut:
    """Comparisons of ``player_id`` with the other players (the caller checked the player)."""
    all_plays = await load_plays(session, user_id, game_id=game_id, kind=kind)
    scoped = [
        p
        for p in all_plays.values()
        if _in(p, player_id)
        and (year is None or p.played_at.astimezone(UTC).year == year)
        and (group_id is None or p.group_id == group_id)
    ]
    players = {
        pl.id: pl for pl in await session.scalars(select(Player).where(Player.user_id == user_id))
    }

    skipped = {COOPERATIVE: 0, SOLO: 0, NO_ORDER: 0}
    counts: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for p in scoped:
        reason = skip_reason(p)
        if reason is not None:
            skipped[reason] += 1
            continue
        positions = order_positions(p)
        if positions is None:
            skipped[NO_ORDER] += 1
            continue
        mine = positions[player_id]
        for other, theirs in positions.items():
            if other == player_id:
                continue
            c = counts[other]
            c["compared"] += 1
            if theirs < mine:
                c["higher"] += 1
            elif theirs > mine:
                c["lower"] += 1
            else:
                c["equal"] += 1

    rows = []
    for other, c in counts.items():
        pl = players.get(other)
        if pl is None:  # the player was deleted or merged since the play
            continue
        rows.append(
            PlayerComparison(
                player_id=other,
                name=pl.name,
                archived=pl.archived,
                plays_compared=c["compared"],
                higher=c["higher"],
                lower=c["lower"],
                equal=c["equal"],
                higher_rate=_rate(c["higher"], c["compared"]),
                lower_rate=_rate(c["lower"], c["compared"]),
            )
        )
    rows.sort(key=lambda r: (-r.plays_compared, r.name.lower(), r.player_id))

    return ComparisonsOut(
        player_id=player_id,
        name=name,
        filters=PlacementFilters(year=year, game_id=game_id, group_id=group_id, kind=kind),
        skipped=ComparisonSkipped(**skipped),
        comparisons=rows,
    )
