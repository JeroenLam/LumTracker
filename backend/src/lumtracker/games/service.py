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
from typing import Any, cast

from sqlalchemy import delete, func, select, update
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from lumtracker.models import Game, Play, Player, PlayGroup, PlayResult, User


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

    Ties are always kept: several winners are allowed. ``rank`` and ``score`` are stored as given,
    except that a score-only play (step 3 with every result scored) gets its ranks derived from
    the scores (see ``_rank_by_score``).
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
    if len(scored) == len(results):
        return _rank_by_score(results, scored)
    if scored:
        best = max(scored)
        return [replace(r, is_winner=r.score == best) for r in results]
    return [replace(r, is_winner=False) for r in results]


def _rank_by_score(results: Sequence[ResultInput], scores: list[float]) -> list[ResultInput]:
    """Derive ``rank`` from ``score`` (higher is better), competition style: ties share a rank.

    Two tied for first and a third give ranks 1, 1, 3. The winners are the players with rank 1.
    ``scores`` holds every result's score, in the same order as ``results``.
    """
    ranked: list[ResultInput] = []
    for r, score in zip(results, scores, strict=True):
        rank = 1 + sum(1 for s in scores if s > score)
        ranked.append(replace(r, rank=rank, is_winner=rank == 1))
    return ranked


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


async def create_group(
    session: AsyncSession, user_id: int, name: str, colour: str | None = None
) -> PlayGroup:
    """Add a play group; names are unique per user ignoring case."""
    name = _group_name(name)
    await _check_group_name(session, user_id, name, None)
    group = PlayGroup(user_id=user_id, name=name, colour=colour, archived=False)
    session.add(group)
    await session.flush()
    return group


def _group_name(name: str) -> str:
    name = name.strip()
    if not name:
        raise GamesError("invalid_name", "a group needs a name")
    return name


async def _check_group_name(
    session: AsyncSession, user_id: int, name: str, group_id: int | None
) -> None:
    stmt = select(PlayGroup.id).where(
        PlayGroup.user_id == user_id, func.lower(PlayGroup.name) == name.lower()
    )
    if group_id is not None:
        stmt = stmt.where(PlayGroup.id != group_id)
    if await session.scalar(stmt) is not None:
        raise GamesError("duplicate_name", f"a group named {name!r} already exists")


async def owned_group(session: AsyncSession, user_id: int, group_id: int) -> PlayGroup:
    """The user's play group, or ``not_found``."""
    group = await session.get(PlayGroup, group_id)
    if group is None or group.user_id != user_id:
        raise GamesError("not_found", "group not found")
    return group


async def update_group(
    session: AsyncSession, user_id: int, group: PlayGroup, changes: dict[str, object]
) -> None:
    """Apply ``changes`` (``name``, ``colour``, ``archived``) to a loaded group."""
    if "name" in changes and changes["name"] is not None:
        name = _group_name(str(changes["name"]))
        await _check_group_name(session, user_id, name, group.id)
        changes = {**changes, "name": name}
    for key, value in changes.items():
        setattr(group, key, value)
    await session.flush()


async def delete_group(session: AsyncSession, user_id: int, group_id: int) -> None:
    """Delete a group. Its plays are kept and become untagged."""
    group = await owned_group(session, user_id, group_id)
    await session.execute(update(Play).where(Play.group_id == group.id).values(group_id=None))
    await session.delete(group)
    await session.flush()


async def check_group_ref(session: AsyncSession, user_id: int, group_id: int | None) -> None:
    """A play may only name one of the user's groups (archived ones included) or none."""
    if group_id is None:
        return
    group = await session.get(PlayGroup, group_id)
    if group is None or group.user_id != user_id:
        raise GamesError("group_not_found", "group not found")


def infer_play_group(players: Iterable[Player]) -> int | None:
    """The group of a play from its players: the one group they all carry, else ``None``.

    Every player must carry the same non-null group tag. An untagged player, mixed tags, or no
    players at all give ``None``. Archived groups count: the tag is an explicit choice.
    """
    groups = {p.group_id for p in players}
    if len(groups) != 1:
        return None
    (only,) = groups
    return only


async def set_player_group(
    session: AsyncSession, user_id: int, player: Player, group_id: int | None
) -> None:
    """Tag ``player`` with one of the user's groups (archived allowed), or clear the tag."""
    await check_group_ref(session, user_id, group_id)
    player.group_id = group_id


async def create_player(
    session: AsyncSession,
    user_id: int,
    name: str,
    colour: str | None = None,
    group_id: int | None = None,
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
    await check_group_ref(session, user_id, group_id)
    player = Player(user_id=user_id, name=name, colour=colour, group_id=group_id)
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
    group_id: int | None = None,
    infer_group: bool = False,
) -> Play:
    """Log a play: validate, resolve winners, check the game, players and group are the user's.

    With ``infer_group`` (the request left ``group_id`` out) the group is inferred from the
    players (``infer_play_group``) and ``group_id`` is ignored.
    """
    resolved = resolve_results(results, cooperative=cooperative)
    game = await session.get(Game, game_id)
    if game is None or game.user_id != user_id:
        raise GamesError("game_not_found", "game not found")
    if not infer_group:
        await check_group_ref(session, user_id, group_id)
    ids = [r.player_id for r in resolved]
    players = list(
        await session.scalars(select(Player).where(Player.user_id == user_id, Player.id.in_(ids)))
    )
    if {p.id for p in players} != set(ids):
        raise GamesError("player_not_found", "player not found")
    if infer_group:
        group_id = infer_play_group(players)
    play = Play(
        user_id=user_id,
        game_id=game_id,
        played_at=played_at,
        cooperative=cooperative,
        duration_minutes=duration_minutes,
        location=location,
        notes=notes,
        group_id=group_id,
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


async def rename_player(session: AsyncSession, user_id: int, player: Player, name: str) -> None:
    """Rename ``player`` (unique per user ignoring case)."""
    name = name.strip()
    if not name:
        raise GamesError("invalid_name", "a player needs a name")
    taken = await session.scalar(
        select(Player.id).where(
            Player.user_id == user_id,
            func.lower(Player.name) == name.lower(),
            Player.id != player.id,
        )
    )
    if taken is not None:
        raise GamesError("duplicate_name", f"a player named {name!r} already exists")
    player.name = name


async def merge_players(
    session: AsyncSession, user_id: int, source_id: int, into_id: int
) -> tuple[Player, int, int]:
    """Move all results of ``source`` to ``into`` and delete ``source``.

    Returns ``(into, moved_results, combined_results)``. When a play holds both players their two
    results are combined into the target's: ``is_winner`` is true if either was, ``rank`` the
    better (lower) one, ``score`` and ``team`` the target's with the source's filling gaps.
    The "me" player may be the target but never the source.
    """
    if source_id == into_id:
        raise GamesError("same_player", "cannot merge a player into itself")
    source = await session.get(Player, source_id)
    into = await session.get(Player, into_id)
    if source is None or source.user_id != user_id or into is None or into.user_id != user_id:
        raise GamesError("not_found", "player not found")
    if source.is_me:
        raise GamesError("me_player", "the 'me' player cannot be merged into another player")
    both = (
        await session.scalars(select(PlayResult.play_id).where(PlayResult.player_id == source_id))
    ).all()
    target_rows = {
        r.play_id: r
        for r in await session.scalars(
            select(PlayResult).where(PlayResult.player_id == into_id, PlayResult.play_id.in_(both))
        )
    }
    combined = 0
    for src in (
        await session.scalars(
            select(PlayResult).where(
                PlayResult.player_id == source_id, PlayResult.play_id.in_(list(target_rows))
            )
        )
    ).all():
        dst = target_rows[src.play_id]
        dst.is_winner = dst.is_winner or src.is_winner
        ranks = [x for x in (dst.rank, src.rank) if x is not None]
        dst.rank = min(ranks) if ranks else None
        if dst.score is None:
            dst.score = src.score
        if dst.team is None:
            dst.team = src.team
        await session.delete(src)
        combined += 1
    await session.flush()
    moved = cast(
        "CursorResult[Any]",
        await session.execute(
            update(PlayResult).where(PlayResult.player_id == source_id).values(player_id=into_id)
        ),
    ).rowcount
    await session.delete(source)
    await session.flush()
    return into, int(moved or 0), combined


def _inputs_of(results: Iterable[PlayResult]) -> list[ResultInput]:
    return [
        ResultInput(r.player_id, score=r.score, rank=r.rank, is_winner=r.is_winner, team=r.team)
        for r in results
    ]


async def load_play(session: AsyncSession, user_id: int, play_id: int) -> Play | None:
    """One of the user's plays with results and their players loaded (fresh from the database)."""
    return (
        await session.scalars(
            select(Play)
            .where(Play.id == play_id, Play.user_id == user_id)
            .options(selectinload(Play.results).selectinload(PlayResult.player))
            .execution_options(populate_existing=True)
        )
    ).first()


async def update_play(
    session: AsyncSession,
    user_id: int,
    play: Play,
    changes: dict[str, object],
    results: Sequence[ResultInput] | None,
) -> None:
    """Apply scalar ``changes`` and, when ``results`` is given, replace the results.

    ``play`` must be loaded with its results (``load_play``). The rules are re-checked whenever
    the results or ``cooperative`` change; without new results the stored ones are re-resolved.
    """
    cooperative = bool(changes.get("cooperative", play.cooperative))
    if "game_id" in changes:
        game = await session.get(Game, changes["game_id"])
        if game is None or game.user_id != user_id:
            raise GamesError("game_not_found", "game not found")
    group_ref = changes.get("group_id")
    if isinstance(group_ref, int):
        await check_group_ref(session, user_id, group_ref)
    if results is None and cooperative != play.cooperative:
        results = _inputs_of(play.results)
    resolved: list[ResultInput] | None = None
    if results is not None:
        resolved = resolve_results(results, cooperative=cooperative)
        ids = [r.player_id for r in resolved]
        owned = set(
            await session.scalars(
                select(Player.id).where(Player.user_id == user_id, Player.id.in_(ids))
            )
        )
        if owned != set(ids):
            raise GamesError("player_not_found", "player not found")
    for key, value in changes.items():
        setattr(play, key, value)
    if resolved is not None:
        await session.execute(delete(PlayResult).where(PlayResult.play_id == play.id))
        session.add_all(
            PlayResult(
                play_id=play.id,
                player_id=r.player_id,
                score=r.score,
                rank=r.rank,
                is_winner=bool(r.is_winner),
                team=r.team,
            )
            for r in resolved
        )
    await session.flush()
