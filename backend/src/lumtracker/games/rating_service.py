"""Skill ratings (``GET /api/games/ratings``): selects the plays and builds the response.

The Elo maths is in ``games/rating.py`` (pure). Definitions: ``docs/games-stats.md`` ("Rating").
One statement loads the plays (``load_plays``), one the games and one the players; the replay is
plain Python, so the statement count does not grow with the history.
"""

from __future__ import annotations

from collections import defaultdict
from datetime import UTC

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.games.placement import COOPERATIVE, NO_ORDER, SOLO, order_positions, skip_reason
from lumtracker.games.rating import (
    HISTORY_MAX_POINTS,
    K_FACTOR,
    START_RATING,
    RatedPlay,
    Replay,
    downsample,
    replay,
)
from lumtracker.games.rating_schemas import (
    GameRating,
    PlayerRating,
    RatingConstants,
    RatingFilters,
    RatingRow,
    RatingSkipped,
    RatingsOut,
    RatingStep,
)
from lumtracker.games.schemas import GameKind
from lumtracker.games.stats import load_plays
from lumtracker.models import Game, Player


def _rating_row(pid: int, name: str, rep: Replay) -> RatingRow:
    n = rep.rated_plays.get(pid, 0)
    if n == 0:
        return RatingRow(player_id=pid, name=name, rating=None, rated_plays=0, rating_change=None)
    rating = rep.ratings[pid]
    return RatingRow(
        player_id=pid,
        name=name,
        rating=round(rating, 1),
        rated_plays=n,
        rating_change=round(rating - START_RATING, 1),
    )


def _sort_key(row: RatingRow) -> tuple[bool, float, str, int]:
    # Rated players first, highest rating first; then by name, id for a stable order.
    return (row.rating is None, -(row.rating or 0.0), row.name.lower(), row.player_id)


async def skill_ratings(
    session: AsyncSession,
    user_id: int,
    *,
    year: int | None = None,
    game_id: int | None = None,
    group_id: int | None = None,
    kind: GameKind | None = None,
    player_id: int | None = None,
) -> RatingsOut:
    """Ratings over the plays that pass ``year``, ``game_id``, ``group_id`` and ``kind``.

    The filters choose the plays that are replayed (every rating starts at the starting rating
    within that scope). ``player_id`` only narrows the output: the ratings still come from all
    the scoped plays, since a player's rating depends on their opponents.
    """
    all_plays = await load_plays(session, user_id, game_id=game_id, kind=kind)
    games = {
        g.id: g.name for g in await session.scalars(select(Game).where(Game.user_id == user_id))
    }
    names = {
        pl.id: pl.name
        for pl in await session.scalars(select(Player).where(Player.user_id == user_id))
    }
    scoped = sorted(
        (
            p
            for p in all_plays.values()
            if (year is None or p.played_at.astimezone(UTC).year == year)
            and (group_id is None or p.group_id == group_id)
        ),
        key=lambda p: p.key,
    )

    skipped = {COOPERATIVE: 0, SOLO: 0, NO_ORDER: 0}
    participants: set[int] = set()
    rated: list[RatedPlay] = []
    by_game_plays: dict[int, list[RatedPlay]] = defaultdict(list)
    for p in scoped:
        participants.update(r.player_id for r in p.results)
        reason = skip_reason(p)
        if reason is not None:
            skipped[reason] += 1
            continue
        positions = order_positions(p)
        if positions is None:
            skipped[NO_ORDER] += 1
            continue
        play = RatedPlay(p.id, p.game_id, p.played_at, positions)
        rated.append(play)
        by_game_plays[p.game_id].append(play)
    if player_id is not None:
        participants.add(player_id)

    overall = replay(rated)
    players: list[PlayerRating] = []
    for pid in participants:
        if player_id is not None and pid != player_id:
            continue
        steps: list[RatingStep] = [
            RatingStep(
                play_id=s.play_id,
                game_id=s.game_id,
                played_at=s.played_at,
                rating=round(s.rating, 1),
                change=round(s.change, 1),
            )
            for s in overall.history.get(pid, [])
        ]
        shown, sampled = downsample(steps, HISTORY_MAX_POINTS)
        row = _rating_row(pid, names[pid], overall)
        players.append(
            PlayerRating(
                **row.model_dump(),
                history=shown,
                history_total=len(steps),
                history_sampled=sampled,
            )
        )
    players.sort(key=_sort_key)

    by_game: list[GameRating] = []
    for gid, plays in by_game_plays.items():
        rep = replay(plays)
        rows = [
            _rating_row(pid, names[pid], rep)
            for pid in rep.rated_plays
            if player_id is None or pid == player_id
        ]
        if not rows:
            continue
        rows.sort(key=_sort_key)
        by_game.append(
            GameRating(game_id=gid, name=games[gid], plays_used=len(plays), players=rows)
        )
    by_game.sort(key=lambda g: (-g.plays_used, g.name.lower(), g.game_id))

    return RatingsOut(
        constants=RatingConstants(
            start_rating=START_RATING,
            k_factor=K_FACTOR,
            history_max_points=HISTORY_MAX_POINTS,
        ),
        filters=RatingFilters(
            year=year, game_id=game_id, group_id=group_id, kind=kind, player_id=player_id
        ),
        plays_used=len(rated),
        skipped=RatingSkipped(**skipped),
        players=players,
        by_game=by_game,
    )
