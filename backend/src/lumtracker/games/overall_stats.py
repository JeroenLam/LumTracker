"""All-players statistics (``GET /api/games/stats/overall``); see ``docs/games-stats.md``.

Same plays and outcomes as ``GET /api/games/stats`` (``games/stats.py``) and the same placement
rule as ``games/placement.py``. One play load and two small lookups, so the number of statements
does not depend on the number of players.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC
from fractions import Fraction

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.games.placement import _normalised, order_positions, skip_reason
from lumtracker.games.schemas import GameKind
from lumtracker.games.stats import DRAW, LOSS, WIN, _Play, _Tally, load_plays
from lumtracker.games.stats_schemas import (
    FavouriteGame,
    OverallPlayerStats,
    OverallStatsOut,
    StatsFilters,
)
from lumtracker.models import Game, Player

#: Positions of an 8-player scale: 1 (first) to 8 (last).
SCALE_PLAYERS = 8


def _position_8(p: _Play, pid: int) -> Fraction | None:
    """The player's position on the 8-player scale in ``p``; ``None`` when placement skips it."""
    if skip_reason(p) is not None:
        return None
    positions = order_positions(p)
    if positions is None:
        return None
    n = len(p.results)
    return 1 + (SCALE_PLAYERS - 1) * _normalised(positions[pid], n)


async def overall_stats(
    session: AsyncSession,
    user_id: int,
    *,
    year: int | None = None,
    game_id: int | None = None,
    include_archived: bool = True,
    group_id: int | None = None,
    kind: GameKind | None = None,
) -> OverallStatsOut:
    me_id = await session.scalar(
        select(Player.id).where(Player.user_id == user_id, Player.is_me.is_(True))
    )
    plays = await load_plays(
        session,
        user_id,
        game_id=game_id,
        kind=kind,
        include_archived=include_archived,
    )
    sel = [
        p
        for p in plays.values()
        if (year is None or p.played_at.astimezone(UTC).year == year)
        and (group_id is None or p.group_id == group_id)
    ]
    games = {g.id: g for g in await session.scalars(select(Game).where(Game.user_id == user_id))}
    players = {
        pl.id: pl for pl in await session.scalars(select(Player).where(Player.user_id == user_id))
    }

    seen: dict[int, list[_Play]] = defaultdict(list)
    for p in sel:  # chronological
        for r in p.results:
            seen[r.player_id].append(p)

    rows: list[OverallPlayerStats] = []
    for pid, ps in seen.items():
        pl = players[pid]
        if not include_archived and pl.archived:
            continue
        tally = _Tally()
        per_game: dict[int, int] = defaultdict(int)
        used: list[Fraction] = []
        for p in ps:
            outcome = p.outcome(pid)
            assert outcome is not None  # the play was listed under this player
            tally.add(outcome)
            per_game[p.game_id] += 1
            position = _position_8(p, pid)
            if position is not None:
                used.append(position)

        average = round(float(sum(used, Fraction(0)) / len(used)), 2) if used else None
        favourite = None
        if per_game:
            best_gid = min(
                per_game,
                key=lambda gid: (-per_game[gid], games[gid].name.lower(), gid),
            )
            favourite = FavouriteGame(
                game_id=best_gid,
                name=games[best_gid].name,
                plays=per_game[best_gid],
            )
        rows.append(
            OverallPlayerStats(
                player_id=pid,
                name=pl.name,
                is_me=pl.is_me,
                archived=pl.archived,
                plays=len(ps),
                wins=tally.c[WIN],
                losses=tally.c[LOSS],
                draws=tally.c[DRAW],
                win_rate=tally.win_rate(),
                average_position_8=average,
                favourite_game=favourite,
            )
        )
    rows.sort(key=lambda r: (-r.plays, r.name.lower(), r.player_id))

    return OverallStatsOut(
        filters=StatsFilters(
            year=year,
            game_id=game_id,
            player_id=None,
            include_archived=include_archived,
            group_id=group_id,
            kind=kind,
        ),
        has_me=me_id is not None,
        players=rows,
    )
