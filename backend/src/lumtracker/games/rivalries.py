"""Who-beats-whom rivalry matrix (``GET /api/games/rivalries``).

Exact definitions and the worked example: ``docs/games-stats.md`` ("Rivalries"). The order of
each play is the placement order (``placement.order_positions``): rank, else score. One query
loads the plays (``stats.load_plays``) and one loads the players; the rest is Python.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.games.placement import order_positions
from lumtracker.games.rivalries_schemas import (
    RivalriesOut,
    RivalryCell,
    RivalryFilters,
    RivalryPair,
    RivalryPlayer,
    RivalryTotals,
)
from lumtracker.games.schemas import GameKind
from lumtracker.games.stats import load_plays
from lumtracker.models import Player

TOP_RIVALRIES = 10


async def rivalries(
    session: AsyncSession,
    user_id: int,
    *,
    year: int | None = None,
    game_id: int | None = None,
    group_id: int | None = None,
    kind: GameKind | None = None,
) -> RivalriesOut:
    """The matrix over the plays the filters select; the caller has checked the game and group."""
    plays = await load_plays(session, user_id, game_id=game_id, kind=kind)
    players = {
        pl.id: pl for pl in await session.scalars(select(Player).where(Player.user_id == user_id))
    }
    # Solo and cooperative plays are left out; so are plays outside the year or group filter.
    counted = [
        p
        for p in plays.values()
        if not p.cooperative
        and len(p.results) >= 2
        and (year is None or p.played_at.astimezone(UTC).year == year)
        and (group_id is None or p.group_id == group_id)
    ]

    play_count: dict[int, int] = defaultdict(int)
    decided_count: dict[int, int] = defaultdict(int)
    # Ordered pairs (a, b): plays with both, plays a placed above b, ties, undecided plays.
    together: dict[tuple[int, int], int] = defaultdict(int)
    above: dict[tuple[int, int], int] = defaultdict(int)
    ties: dict[tuple[int, int], int] = defaultdict(int)
    undecided: dict[tuple[int, int], int] = defaultdict(int)
    totals = RivalryTotals(plays=len(counted), decided_plays=0, undecided_plays=0)

    for p in counted:
        ids = [r.player_id for r in p.results]
        positions = order_positions(p)
        for a in ids:
            play_count[a] += 1
        if positions is None:
            totals.undecided_plays += 1
        else:
            totals.decided_plays += 1
            for a in ids:
                decided_count[a] += 1
        for a in ids:
            for b in ids:
                if a == b:
                    continue
                together[(a, b)] += 1
                if positions is None:
                    undecided[(a, b)] += 1
                elif positions[a] < positions[b]:
                    above[(a, b)] += 1
                elif positions[a] == positions[b]:
                    ties[(a, b)] += 1

    # Rows and columns in the same order: most plays first, then name, then id.
    order = sorted(play_count, key=lambda i: (-play_count[i], players[i].name.lower(), i))
    out_players = [
        RivalryPlayer(
            player_id=i,
            name=players[i].name,
            is_me=players[i].is_me,
            archived=players[i].archived,
            plays=play_count[i],
            decided_plays=decided_count[i],
        )
        for i in order
    ]
    cells = [
        RivalryCell(
            player_id=a,
            opponent_id=b,
            plays=together[(a, b)],
            decided_plays=above[(a, b)] + above[(b, a)] + ties[(a, b)],
            wins=above[(a, b)],
            losses=above[(b, a)],
            ties=ties[(a, b)],
            undecided_plays=undecided[(a, b)],
        )
        for a in order
        for b in order
        if a != b
    ]

    # Unordered pairs (listed in the order of `order`): most plays, then the closest record.
    pairs: list[tuple[tuple[int, int, int], RivalryPair]] = []
    for i, a in enumerate(order):
        for j in range(i + 1, len(order)):
            b = order[j]
            if together[(a, b)] == 0:
                continue
            wins, losses = above[(a, b)], above[(b, a)]
            pair = RivalryPair(
                player_id=a,
                name=players[a].name,
                opponent_id=b,
                opponent_name=players[b].name,
                plays=together[(a, b)],
                decided_plays=wins + losses + ties[(a, b)],
                wins=wins,
                losses=losses,
                ties=ties[(a, b)],
            )
            pairs.append(((-pair.plays, abs(wins - losses), i * len(order) + j), pair))
    pairs.sort(key=lambda kv: kv[0])

    return RivalriesOut(
        filters=RivalryFilters(year=year, game_id=game_id, group_id=group_id, kind=kind),
        totals=totals,
        players=out_players,
        cells=cells,
        top_rivalries=[pair for _, pair in pairs[:TOP_RIVALRIES]],
    )
