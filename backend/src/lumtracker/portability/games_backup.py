"""Games data in the JSON backup: export and restore (see ``docs/import-export.md``).

Rows carry local keys (``g1``, ``p1``) instead of database ids; plays refer to them. A restore
matches games by BGG id (else name, case-insensitive), players by name (case-insensitive; the
``is_me`` player is the importing user's own player) and plays by (game, time, set of players),
so restoring the same backup twice never duplicates anything. Nothing here commits.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from lumtracker.games.service import GamesError, ResultInput, get_or_create_me, validate_play
from lumtracker.models import Game, Play, Player, PlayGroup, PlayResult, User
from lumtracker.portability.schemas import (
    BackupGame,
    BackupGames,
    BackupPlay,
    BackupPlayer,
    BackupPlayGroup,
    BackupPlayResult,
    ConflictPolicy,
    GamesPreview,
    GamesRestored,
)

_GAME_FIELDS = (
    "name",
    "kind",
    "bgg_id",
    "steam_app_id",
    "year",
    "image_url",
    "min_players",
    "max_players",
    "playing_time_minutes",
    "weight",
    "designers",
    "categories",
    "source",
    "notes",
    "archived",
)
_PLAY_FIELDS = ("duration_minutes", "location", "notes", "cooperative")
_RESULT_FIELDS = ("score", "rank", "is_winner", "team")


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def _other_id(a: int | None, b: int | None) -> bool:
    """Both ids are known and differ."""
    return a is not None and b is not None and a != b


def _blank(value: Any) -> bool:
    return value is None or value == []


# --- export ----------------------------------------------------------------------------------


async def export_games(session: AsyncSession, user_id: int) -> BackupGames | None:
    """The user's games, players and plays, or ``None`` when there is nothing to carry."""
    games = list(
        await session.scalars(select(Game).where(Game.user_id == user_id).order_by(Game.id))
    )
    players = list(
        await session.scalars(select(Player).where(Player.user_id == user_id).order_by(Player.id))
    )
    plays = list(
        (
            await session.scalars(
                select(Play)
                .where(Play.user_id == user_id)
                .options(selectinload(Play.results))
                .order_by(Play.played_at, Play.id)
            )
        ).unique()
    )
    groups = list(
        await session.scalars(
            select(PlayGroup).where(PlayGroup.user_id == user_id).order_by(PlayGroup.id)
        )
    )
    if not games and not players and not plays and not groups:
        return None
    game_key = {g.id: f"g{i}" for i, g in enumerate(games, 1)}
    player_key = {p.id: f"p{i}" for i, p in enumerate(players, 1)}
    group_key = {g.id: f"pg{i}" for i, g in enumerate(groups, 1)}
    return BackupGames(
        games=[
            BackupGame(key=game_key[g.id], **{f: getattr(g, f) for f in _GAME_FIELDS})
            for g in games
        ],
        groups=[
            BackupPlayGroup(key=group_key[g.id], name=g.name, colour=g.colour, archived=g.archived)
            for g in groups
        ],
        players=[
            BackupPlayer(
                key=player_key[p.id],
                name=p.name,
                colour=p.colour,
                archived=p.archived,
                is_me=p.is_me,
            )
            for p in players
        ],
        plays=[
            BackupPlay(
                game_key=game_key[p.game_id],
                played_at=p.played_at,
                duration_minutes=p.duration_minutes,
                location=p.location,
                notes=p.notes,
                cooperative=p.cooperative,
                group_key=group_key[p.group_id] if p.group_id is not None else None,
                results=[
                    BackupPlayResult(
                        player_key=player_key[r.player_id],
                        score=r.score,
                        rank=r.rank,
                        is_winner=r.is_winner,
                        team=r.team,
                    )
                    for r in sorted(p.results, key=lambda r: r.player_id)
                ],
            )
            for p in plays
        ],
    )


# --- restore ---------------------------------------------------------------------------------


def _group_changes(
    current: PlayGroup, incoming: BackupPlayGroup, policy: ConflictPolicy
) -> dict[str, Any]:
    """Colour and archive flag of an existing group under ``policy`` (the name is the match)."""
    if policy is ConflictPolicy.SKIP:
        return {}
    if policy is ConflictPolicy.OVERWRITE:
        changes: dict[str, Any] = {"colour": incoming.colour, "archived": incoming.archived}
    elif policy is ConflictPolicy.MERGE_NEWER_PROGRESS and current.colour is None:
        changes = {"colour": incoming.colour}
    else:
        changes = {}
    return {k: v for k, v in changes.items() if getattr(current, k) != v}


def _game_changes(current: Game, incoming: BackupGame, policy: ConflictPolicy) -> dict[str, Any]:
    """Fields to set on an existing game under ``policy`` (``skip`` changes nothing)."""
    if policy is ConflictPolicy.SKIP:
        return {}
    changes: dict[str, Any] = {}
    for name in _GAME_FIELDS:
        new = getattr(incoming, name)
        old = getattr(current, name)
        if name == "kind" and new is None:
            continue  # a backup from before version 4 says nothing about the kind
        if policy is ConflictPolicy.MERGE_NEWER_PROGRESS:
            # Fill blanks only; the archive flag and the identity stay as they are.
            if name in ("archived", "name", "source") or not _blank(old) or _blank(new):
                continue
        elif name in ("bgg_id", "steam_app_id") and new is None:
            continue  # never drop an id the local game has
        if new != old:
            changes[name] = list(new) if isinstance(new, list) else new
    return changes


class _Games:
    """Lookup of the user's games by BGG id, Steam app id and name, extended as the backup is
    applied."""

    def __init__(self, rows: Iterable[Game]) -> None:
        self.by_bgg: dict[int, Game] = {}
        self.by_steam: dict[int, Game] = {}
        self.by_name: dict[str, list[Game]] = {}
        for game in rows:
            self.add(game)

    def add(self, game: Game) -> None:
        if game.bgg_id is not None:
            self.by_bgg.setdefault(game.bgg_id, game)
        if game.steam_app_id is not None:
            self.by_steam.setdefault(game.steam_app_id, game)
        self.by_name.setdefault(game.name.lower(), []).append(game)

    def find(self, incoming: BackupGame) -> Game | None:
        if incoming.steam_app_id is not None and incoming.steam_app_id in self.by_steam:
            return self.by_steam[incoming.steam_app_id]
        if incoming.bgg_id is not None and incoming.bgg_id in self.by_bgg:
            return self.by_bgg[incoming.bgg_id]
        for game in self.by_name.get(incoming.name.lower(), []):
            # A game with another BGG or Steam id is a different game that shares the name.
            if _other_id(incoming.bgg_id, game.bgg_id) or _other_id(
                incoming.steam_app_id, game.steam_app_id
            ):
                continue
            return game
        return None


async def _local_me(session: AsyncSession, user: User, apply: bool, rows: list[Player]) -> Player:
    """The importing user's "me" player (created, or an equal-named player promoted)."""
    me = next((p for p in rows if p.is_me), None)
    if me is not None:
        return me
    named = next((p for p in rows if p.name.lower() == user.username.lower()), None)
    if named is not None:
        if apply:
            named.is_me = True
            named.archived = False
        return named
    if apply:
        return await get_or_create_me(session, user)
    return Player(user_id=user.id, name=user.username, is_me=True)


def _check_results(play: BackupPlay, players: dict[str, Player]) -> str | None:
    """Why the play cannot be restored, or ``None``."""
    seen: set[int] = set()
    inputs: list[ResultInput] = []
    for result in play.results:
        player = players.get(result.player_key)
        if player is None:
            return f"unknown player {result.player_key!r}"
        if id(player) in seen:
            return "a player appears twice"
        seen.add(id(player))
        inputs.append(
            ResultInput(len(inputs), result.score, result.rank, result.is_winner, result.team)
        )
    try:
        validate_play(inputs, cooperative=play.cooperative)
    except GamesError as exc:
        return str(exc)
    return None


async def restore_games(
    session: AsyncSession,
    user: User,
    games: BackupGames,
    policy: ConflictPolicy,
    warnings: list[str],
    *,
    apply: bool = True,
) -> GamesRestored:
    """Create or merge the backup's games, players and plays for ``user``.

    With ``apply=False`` nothing is written (a dry run for the preview): the counts are what
    ``apply=True`` would produce. Problems (dangling keys, invalid plays) are added to
    ``warnings`` and counted, never raised.
    """
    out = GamesRestored()
    synthetic = 0

    def fake_id() -> int:
        nonlocal synthetic
        synthetic -= 1
        return synthetic

    # -- games
    local = _Games(await session.scalars(select(Game).where(Game.user_id == user.id)))
    game_of: dict[str, Game] = {}
    for incoming in games.games:
        found = local.find(incoming)
        if found is None:
            fields = {f: getattr(incoming, f) for f in _GAME_FIELDS}
            fields["kind"] = incoming.kind or "board"  # before version 4: board games
            found = Game(user_id=user.id, **fields)
            if apply:
                session.add(found)
                await session.flush()
            else:
                found.id = fake_id()
            local.add(found)
            out.games_created += 1
        else:
            changes = _game_changes(found, incoming, policy)
            if changes and apply:
                for name, value in changes.items():
                    setattr(found, name, value)
                if "bgg_id" in changes or "steam_app_id" in changes:
                    local.add(found)
            out.games_updated += bool(changes)
            out.games_skipped += not changes
        game_of[incoming.key] = found

    # -- play groups (matched by name, ignoring case, like players)
    local_groups = list(
        await session.scalars(select(PlayGroup).where(PlayGroup.user_id == user.id))
    )
    group_by_name = {g.name.lower(): g for g in local_groups}
    group_of: dict[str, PlayGroup] = {}
    for incoming_group in games.groups:
        found_group = group_by_name.get(incoming_group.name.lower())
        if found_group is None:
            found_group = PlayGroup(
                user_id=user.id,
                name=incoming_group.name,
                colour=incoming_group.colour,
                archived=incoming_group.archived,
            )
            if apply:
                session.add(found_group)
                await session.flush()
            else:
                found_group.id = fake_id()
            group_by_name[incoming_group.name.lower()] = found_group
            out.groups_created += 1
        else:
            group_changes = _group_changes(found_group, incoming_group, policy)
            if group_changes and apply:
                for name, value in group_changes.items():
                    setattr(found_group, name, value)
            out.groups_updated += bool(group_changes)
            out.groups_skipped += not group_changes
        group_of[incoming_group.key] = found_group

    # -- players
    rows = list(await session.scalars(select(Player).where(Player.user_id == user.id)))
    by_name = {p.name.lower(): p for p in rows}
    player_of: dict[str, Player] = {}
    me_seen = False
    for incoming_player in games.players:
        if incoming_player.is_me and not me_seen:
            me_seen = True
            mine = await _local_me(session, user, apply, rows)
            by_name.setdefault(mine.name.lower(), mine)
            player_of[incoming_player.key] = mine
            out.players_skipped += 1
            continue
        found_player = by_name.get(incoming_player.name.lower())
        if found_player is None:
            found_player = Player(
                user_id=user.id,
                name=incoming_player.name,
                colour=incoming_player.colour,
                archived=incoming_player.archived,
            )
            if apply:
                session.add(found_player)
                await session.flush()
            else:
                found_player.id = fake_id()
            by_name[incoming_player.name.lower()] = found_player
            out.players_created += 1
        else:
            changes = {}
            if policy is ConflictPolicy.OVERWRITE and not found_player.is_me:
                changes = {"colour": incoming_player.colour, "archived": incoming_player.archived}
            elif policy is ConflictPolicy.MERGE_NEWER_PROGRESS and found_player.colour is None:
                changes = {"colour": incoming_player.colour}
            changes = {k: v for k, v in changes.items() if getattr(found_player, k) != v}
            if changes and apply:
                for name, value in changes.items():
                    setattr(found_player, name, value)
            out.players_updated += bool(changes)
            out.players_skipped += not changes
        player_of[incoming_player.key] = found_player

    # -- plays
    real = {g.id for g in game_of.values() if g.id > 0}
    known: dict[tuple[int, datetime, frozenset[int]], Play | None] = {}
    if real:
        existing = await session.scalars(
            select(Play)
            .where(Play.user_id == user.id, Play.game_id.in_(real))
            .options(selectinload(Play.results))
        )
        for play in existing.unique():
            who = frozenset(r.player_id for r in play.results)
            known.setdefault((play.game_id, _utc(play.played_at), who), play)
    for number, incoming_play in enumerate(games.plays, 1):
        label = f"play {number} ({incoming_play.played_at:%Y-%m-%d})"
        game = game_of.get(incoming_play.game_key)
        problem = (
            f"unknown game {incoming_play.game_key!r}"
            if game is None
            else _check_results(incoming_play, player_of)
        )
        if problem is not None or game is None:
            warnings.append(f"games: {label} was skipped: {problem}")
            out.plays_invalid += 1
            continue
        group_id = _group_id_of(incoming_play, group_of, warnings, label)
        who = frozenset(player_of[r.player_key].id for r in incoming_play.results)
        ident = (game.id, _utc(incoming_play.played_at), who)
        if ident in known:
            _merge_play(known[ident], incoming_play, player_of, policy, apply, out, group_id)
            continue
        if apply:
            play = Play(
                user_id=user.id,
                game_id=game.id,
                group_id=group_id,
                played_at=_utc(incoming_play.played_at),
                results=[
                    PlayResult(
                        player_id=player_of[r.player_key].id,
                        **{f: getattr(r, f) for f in _RESULT_FIELDS},
                    )
                    for r in incoming_play.results
                ],
                **{f: getattr(incoming_play, f) for f in _PLAY_FIELDS},
            )
            session.add(play)
            known[ident] = play
        else:
            known[ident] = None
        out.plays_created += 1
    if apply:
        await session.flush()
    return out


def _group_id_of(
    play: BackupPlay, group_of: dict[str, PlayGroup], warnings: list[str], label: str
) -> int | None:
    """The restored group's id for a play; an unknown key leaves the play untagged (a warning)."""
    if play.group_key is None:
        return None
    group = group_of.get(play.group_key)
    if group is None:
        warnings.append(
            f"games: {label} is in an unknown group {play.group_key!r}; restored untagged"
        )
        return None
    return group.id


def _merge_play(
    current: Play | None,
    incoming: BackupPlay,
    player_of: dict[str, Player],
    policy: ConflictPolicy,
    apply: bool,
    out: GamesRestored,
    group_id: int | None = None,
) -> None:
    """An already known play: change it according to the policy and count the outcome."""
    if current is None or policy is ConflictPolicy.SKIP:
        out.plays_skipped += 1
        return
    overwrite = policy is ConflictPolicy.OVERWRITE
    changes: list[tuple[Any, str, Any]] = []
    for name in _PLAY_FIELDS:
        old, new = getattr(current, name), getattr(incoming, name)
        if new != old and (overwrite or (_blank(old) and not _blank(new))):
            changes.append((current, name, new))
    # The group follows the overwrite policy like the other fields; a merge only fills a blank.
    if (
        overwrite
        and current.group_id != group_id
        or not overwrite
        and current.group_id is None
        and group_id is not None
    ):
        changes.append((current, "group_id", group_id))
    by_player = {r.player_id: r for r in current.results}
    for result in incoming.results:
        row = by_player[player_of[result.player_key].id]
        for name in _RESULT_FIELDS:
            old, new = getattr(row, name), getattr(result, name)
            # Winner flags are only taken over on overwrite: a merge never flips an outcome.
            fill = name != "is_winner" and _blank(old) and not _blank(new)
            if new != old and (overwrite or fill):
                changes.append((row, name, new))
    if apply:
        for target, name, value in changes:
            setattr(target, name, value)
    out.plays_updated += bool(changes)
    out.plays_skipped += not changes


def to_preview(restored: GamesRestored) -> GamesPreview:
    """The dry-run counts: what would be created and what already exists."""
    return GamesPreview(
        games_to_create=restored.games_created,
        games_existing=restored.games_updated + restored.games_skipped,
        groups_to_create=restored.groups_created,
        groups_existing=restored.groups_updated + restored.groups_skipped,
        players_to_create=restored.players_created,
        players_existing=restored.players_updated + restored.players_skipped,
        plays_to_create=restored.plays_created,
        plays_existing=restored.plays_updated + restored.plays_skipped,
        plays_invalid=restored.plays_invalid,
    )
