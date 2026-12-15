"""Games business logic (framework-free; callers commit).

Holds the play rules documented in ``docs/games.md``: ``validate_play`` checks a set of results,
``resolve_results`` fills in who won, ``winners_of`` reads the winners back. Every function that
touches the database takes the owner's ``user_id`` (or user) and refuses rows of other users.
"""

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import Game, Play, Player, PlayResult, User


class GamesError(Exception):
    """A rule violation; ``code`` lets the HTTP layer pick a status."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class ResultInput:
    """One player's outcome as submitted. ``is_winner=None`` means "not stated"."""

    player_id: int
    score: float | None = None
    rank: int | None = None
    is_winner: bool | None = None
    team: str | None = None


def validate_play(results: Sequence[ResultInput], *, cooperative: bool) -> None:
    """Raise ``GamesError`` when ``results`` cannot form a valid play.

    Codes: ``no_results``, ``duplicate_player``, ``invalid_rank``, ``invalid_score``,
    ``outcome_required`` / ``mixed_outcome`` / ``rank_not_allowed`` (cooperative only).
    """
    if not results:
        raise GamesError("no_results", "a play needs at least one result")
    seen: set[int] = set()
    for r in results:
        if r.player_id in seen:
            raise GamesError("duplicate_player", f"player {r.player_id} appears twice")
        seen.add(r.player_id)
        if r.rank is not None and r.rank < 1:
            raise GamesError("invalid_rank", "rank must be 1 or higher")
        if r.score is not None and not math.isfinite(r.score):
            raise GamesError("invalid_score", "score must be a finite number")
    if cooperative:
        if any(r.rank is not None for r in results):
            raise GamesError("rank_not_allowed", "cooperative plays have no ranks")
        stated = {r.is_winner for r in results if r.is_winner is not None}
        if not stated:
            raise GamesError("outcome_required", "state whether the group won or lost")
        if len(stated) > 1:
            raise GamesError("mixed_outcome", "all players of a cooperative play share one outcome")


def resolve_results(results: Sequence[ResultInput], *, cooperative: bool) -> list[ResultInput]:
    """Validate and return the results with ``is_winner`` set to a concrete bool everywhere.

    Cooperative: the one stated outcome is applied to every player.
    Competitive, first rule that applies:

    1. any explicit ``is_winner``: exactly the players marked True win (None counts as False);
    2. any ``rank``: everyone with the best (lowest) rank wins;
    3. any ``score``: everyone with the highest score wins;
    4. otherwise nobody is recorded as a winner.

    Ties are always kept: several winners are allowed. ``rank`` and ``score`` are stored as given.
    """
    validate_play(results, cooperative=cooperative)
    if cooperative:
        outcome = next(r.is_winner for r in results if r.is_winner is not None)
        return [replace(r, is_winner=outcome) for r in results]
    if any(r.is_winner is not None for r in results):
        return [replace(r, is_winner=bool(r.is_winner)) for r in results]
    ranked = [r.rank for r in results if r.rank is not None]
    if ranked:
        best_rank = min(ranked)
        return [replace(r, is_winner=r.rank == best_rank) for r in results]
    scored = [r.score for r in results if r.score is not None]
    if scored:
        best = max(scored)
        return [replace(r, is_winner=r.score == best) for r in results]
    return [replace(r, is_winner=False) for r in results]


def winners_of(results: Iterable[ResultInput | PlayResult]) -> list[int]:
    """Player ids of the winners among already-resolved results (``is_winner`` True)."""
    return [r.player_id for r in results if r.is_winner]


async def get_or_create_me(session: AsyncSession, user: User) -> Player:
    """The user's own "me" player, created on first use and named after their username."""
    me = (
        await session.scalars(
            select(Player).where(Player.user_id == user.id, Player.is_me.is_(True))
        )
    ).first()
    if me is not None:
        return me
    me = Player(user_id=user.id, name=user.username, is_me=True)
    session.add(me)
    await session.flush()
    return me


async def create_player(
    session: AsyncSession, user_id: int, name: str, colour: str | None = None
) -> Player:
    """Add a player; names are unique per user ignoring case."""
    name = name.strip()
    if not name:
        raise GamesError("invalid_name", "a player needs a name")
    taken = await session.scalar(
        select(Player.id).where(Player.user_id == user_id, func.lower(Player.name) == name.lower())
    )
    if taken is not None:
        raise GamesError("duplicate_name", f"a player named {name!r} already exists")
    player = Player(user_id=user_id, name=name, colour=colour)
    session.add(player)
    await session.flush()
    return player


async def delete_player(session: AsyncSession, user_id: int, player_id: int) -> None:
    """Delete a player. The "me" player and players with results cannot be deleted (archive)."""
    player = await session.get(Player, player_id)
    if player is None or player.user_id != user_id:
        raise GamesError("not_found", "player not found")
    if player.is_me:
        raise GamesError("me_player", "the 'me' player cannot be deleted")
    used = await session.scalar(
        select(func.count()).select_from(PlayResult).where(PlayResult.player_id == player_id)
    )
    if used:
        raise GamesError("player_in_use", "the player has results; archive it instead")
    await session.delete(player)
    await session.flush()


async def create_play(
    session: AsyncSession,
    user_id: int,
    game_id: int,
    played_at: datetime,
    results: Sequence[ResultInput],
    *,
    cooperative: bool = False,
    duration_minutes: int | None = None,
    location: str | None = None,
    notes: str | None = None,
) -> Play:
    """Log a play: validate, resolve winners, check the game and players are the user's."""
    resolved = resolve_results(results, cooperative=cooperative)
    game = await session.get(Game, game_id)
    if game is None or game.user_id != user_id:
        raise GamesError("game_not_found", "game not found")
    ids = [r.player_id for r in resolved]
    owned = set(
        await session.scalars(
            select(Player.id).where(Player.user_id == user_id, Player.id.in_(ids))
        )
    )
    if owned != set(ids):
        raise GamesError("player_not_found", "player not found")
    play = Play(
        user_id=user_id,
        game_id=game_id,
        played_at=played_at,
        cooperative=cooperative,
        duration_minutes=duration_minutes,
        location=location,
        notes=notes,
    )
    play.results = [
        PlayResult(
            player_id=r.player_id,
            score=r.score,
            rank=r.rank,
            is_winner=bool(r.is_winner),
            team=r.team,
        )
        for r in resolved
    ]
    session.add(play)
    await session.flush()
    return play
