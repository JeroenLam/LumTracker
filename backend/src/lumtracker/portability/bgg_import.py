"""Import a BoardGameGeek user's collection and plays into Games.

Fetching (:func:`fetch_bgg_data`) is separate from mapping (:func:`prepare`), which is pure, and
from the database part (:func:`preview_bgg`, :func:`commit_bgg`). Re-importing is idempotent:
games are identified by ``bgg_id``, players by name (ignoring case) and plays by
``(game, day, set of players, location)``; N identical incoming plays create only as many
plays as are missing. See ``docs/import-export.md``.
"""

from __future__ import annotations

import logging
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from lumtracker.games.bgg import BggClient, BggPlay, CollectionItem, GameDetails
from lumtracker.games.service import (
    ResultInput,
    create_play,
    get_or_create_me,
    resolve_results,
    update_play,
)
from lumtracker.models import Game, Play, Player, User
from lumtracker.portability import limits
from lumtracker.portability.bgg_schemas import (
    BggConflictPolicy,
    BggImportRequest,
    BggPreview,
    BggRejectedPlay,
    BggSummary,
)
from lumtracker.portability.schemas import (
    CommitReport,
    Counters,
    ImportSource,
    Outcome,
    ProblemOut,
    RefOut,
)
from lumtracker.providers import ProviderError

logger = logging.getLogger(__name__)

PAGE_SIZE = 100
ME = "\0me"  # key of the "me" player (cannot clash with a name)
_PROBLEM_CAP = 200
_NAME_CAP = 200


# --- fetching --------------------------------------------------------------------------------


@dataclass(slots=True)
class BggData:
    """What was read from BGG for one user."""

    username: str
    collection: list[CollectionItem] = field(default_factory=list)
    plays: list[BggPlay] = field(default_factory=list)
    skipped_plays: int = 0
    truncated: bool = False
    warnings: list[str] = field(default_factory=list)


async def fetch_bgg_data(client: BggClient, request: BggImportRequest) -> BggData:
    """Read the collection and/or plays; page and size limits apply (``limits.BGG_*``)."""
    data = BggData(username=request.username.strip())
    if request.import_collection:
        items = await client.collection(data.username)
        if len(items) > limits.BGG_MAX_COLLECTION:
            items = items[: limits.BGG_MAX_COLLECTION]
            data.truncated = True
            data.warnings.append(f"Only the first {limits.BGG_MAX_COLLECTION} owned games are read")
        data.collection = items
    if request.import_plays:
        seen: set[int] = set()
        page = 1
        while True:
            result = await client.plays(data.username, page)
            data.skipped_plays += result.skipped
            for play in result.plays:
                if play.play_id not in seen:  # pages shift while BGG is being written to
                    seen.add(play.play_id)
                    data.plays.append(play)
            if not result.plays and not result.skipped:
                break
            if page * PAGE_SIZE >= result.total:
                break
            if page >= limits.BGG_MAX_PLAY_PAGES or len(data.plays) >= limits.BGG_MAX_PLAYS:
                data.truncated = True
                data.warnings.append(
                    f"BoardGameGeek lists {result.total} plays; only the first "
                    f"{min(len(data.plays), limits.BGG_MAX_PLAYS)} were read "
                    f"(limit {limits.BGG_MAX_PLAY_PAGES} pages / {limits.BGG_MAX_PLAYS} plays)"
                )
                break
            page += 1
        if len(data.plays) > limits.BGG_MAX_PLAYS:
            del data.plays[limits.BGG_MAX_PLAYS :]
    if data.skipped_plays:
        data.warnings.append(f"{data.skipped_plays} BGG plays are not board games and were skipped")
    return data


# --- mapping (pure) --------------------------------------------------------------------------


@dataclass(slots=True)
class Line:
    """One player's result in a prepared play. ``key`` is ``ME`` or the lowercase name."""

    key: str
    name: str
    score: float | None
    is_winner: bool | None


@dataclass(slots=True)
class PreparedPlay:
    """A BGG play mapped to LumTracker's vocabulary."""

    play_id: int
    game_bgg_id: int
    played_at: datetime
    duration: int | None
    location: str | None
    notes: str | None
    lines: list[Line]

    @property
    def key_names(self) -> frozenset[str]:
        return frozenset(line.key for line in self.lines)


@dataclass(slots=True)
class Prepared:
    """The mapped import, before it meets the database."""

    plays: list[PreparedPlay] = field(default_factory=list)
    rejected: list[BggRejectedPlay] = field(default_factory=list)
    games: dict[int, CollectionItem] = field(default_factory=dict)
    #: Lowercase key -> display name of every non-me player that appears.
    players: dict[str, str] = field(default_factory=dict)
    me_matches: set[str] = field(default_factory=set)
    warnings: list[str] = field(default_factory=list)


def me_names(request: BggImportRequest) -> set[str]:
    """Lowercase names that mean "me": ``me_names`` or, when empty, the BGG username."""
    names = [n for n in request.me_names if n.strip()] or [request.username]
    return {n.strip().lower() for n in names}


def _notes(play: BggPlay) -> str | None:
    parts = [play.comments] if play.comments else []
    if play.quantity > 1:
        parts.append(
            f"Logged on BoardGameGeek with quantity {play.quantity}; imported as one play."
        )
    if play.incomplete:
        parts.append("Marked as incomplete on BoardGameGeek.")
    return "\n\n".join(parts) or None


def _played_at(day: date) -> datetime:
    # Noon UTC keeps the calendar day stable in every timezone the UI may show it in.
    return datetime.combine(day, time(12, 0), tzinfo=UTC)


def _lines(play: BggPlay, mine: set[str], prepared: Prepared) -> list[Line]:
    scored = any(p.score is not None and p.score != 0 for p in play.players)
    any_win = any(p.win for p in play.players)
    no_winner = play.no_win_stats or play.incomplete
    lines: dict[str, Line] = {}
    for p in play.players:
        name = (p.name or p.username or "").strip()
        if not name:
            prepared.warnings.append(f"Play {play.play_id}: a player without a name was skipped")
            continue
        names = {n.lower() for n in (p.name, p.username) if n}
        is_me = bool(names & mine)
        if is_me:
            prepared.me_matches |= names & mine
            key, label = ME, name
        else:
            key, label = name.lower(), name[:128]
            prepared.players.setdefault(key, label)
        if key in lines:
            prepared.warnings.append(f"Play {play.play_id}: {name!r} appears twice; merged")
            continue
        score = p.score if (scored or p.score not in (None, 0)) else None
        winner: bool | None = False if no_winner else (p.win if any_win else None)
        lines[key] = Line(key, label, score, winner)
    if not lines:  # logged without players: the importer is the only known player
        lines[ME] = Line(ME, "me", None, False if no_winner else None)
    return list(lines.values())


def prepare(data: BggData, request: BggImportRequest) -> Prepared:
    """Map BGG data to games, players and plays (no database access)."""
    mine = me_names(request)
    out = Prepared(warnings=list(data.warnings))
    for item in data.collection:
        out.games[item.bgg_id] = item
    for play in data.plays:
        if play.played_on is None:
            out.rejected.append(BggRejectedPlay(play_id=play.play_id, reason="no valid date"))
            continue
        out.games.setdefault(
            play.game_id,
            CollectionItem(
                bgg_id=play.game_id, name=play.game_name, is_expansion=play.is_expansion
            ),
        )
        out.plays.append(
            PreparedPlay(
                play_id=play.play_id,
                game_bgg_id=play.game_id,
                played_at=_played_at(play.played_on),
                duration=play.length,
                location=play.location[:256] if play.location else None,
                notes=_notes(play),
                lines=_lines(play, mine, out),
            )
        )
    return out


# --- database --------------------------------------------------------------------------------

PlayKey = tuple[int, date, frozenset[int], str]


def _play_key(
    game_id: int, played_at: datetime, players: frozenset[int], location: str | None
) -> PlayKey:
    return (game_id, played_at.date(), players, (location or "").strip().lower())


@dataclass(slots=True)
class _Context:
    games: dict[int, Game]  # bgg_id -> existing game
    players: dict[str, int]  # lowercase name -> id
    me_id: int | None
    existing_plays: dict[PlayKey, list[Play]]


async def _load(session: AsyncSession, user_id: int, prepared: Prepared) -> _Context:
    games = {
        g.bgg_id: g
        for g in await session.scalars(
            select(Game).where(Game.user_id == user_id, Game.bgg_id.in_(list(prepared.games)))
        )
        if g.bgg_id is not None
    }
    players: dict[str, int] = {}
    me_id: int | None = None
    for p in await session.scalars(select(Player).where(Player.user_id == user_id)):
        players[p.name.lower()] = p.id
        if p.is_me:
            me_id = p.id
    existing: dict[PlayKey, list[Play]] = defaultdict(list)
    if games and prepared.plays:
        by_id = {g.id: g for g in games.values()}
        stored = await session.scalars(
            select(Play)
            .where(Play.user_id == user_id, Play.game_id.in_(list(by_id)))
            .options(selectinload(Play.results))
            .order_by(Play.id)
        )
        for play in stored:
            ids = frozenset(r.player_id for r in play.results)
            existing[_play_key(play.game_id, play.played_at, ids, play.location)].append(play)
    return _Context(games, players, me_id, existing)


def _player_id(line: Line, ctx: _Context) -> int | None:
    if line.key == ME:
        return ctx.me_id
    return ctx.players.get(line.key)


def _resolve_key(play: PreparedPlay, ctx: _Context) -> PlayKey | None:
    """The identity of a prepared play, or ``None`` when a game or player is new."""
    game = ctx.games.get(play.game_bgg_id)
    ids = [_player_id(line, ctx) for line in play.lines]
    if game is None or any(i is None for i in ids):
        return None
    return _play_key(
        game.id, play.played_at, frozenset(i for i in ids if i is not None), play.location
    )


def _capped(names: list[str]) -> list[str]:
    return sorted(names, key=str.lower)[:_NAME_CAP]


async def preview_bgg(
    session: AsyncSession, user_id: int, data: BggData, request: BggImportRequest
) -> BggPreview:
    """The dry run: counts and unmatched names, nothing is written."""
    prepared = prepare(data, request)
    ctx = await _load(session, user_id, prepared)
    seen: Counter[PlayKey] = Counter()
    existing = 0
    for play in prepared.plays:
        key = _resolve_key(play, ctx)
        if key is None:
            continue
        seen[key] += 1
        if seen[key] <= len(ctx.existing_plays.get(key, ())):
            existing += 1
    new_players = [n for k, n in prepared.players.items() if k not in ctx.players]
    mine = me_names(request)
    return BggPreview(
        username=data.username,
        collection_items=len(data.collection),
        plays_found=len(data.plays),
        truncated=data.truncated,
        games_to_create=sum(1 for b in prepared.games if b not in ctx.games),
        games_existing=sum(1 for b in prepared.games if b in ctx.games),
        players_to_create=_capped(new_players),
        players_existing=len(prepared.players) - len(new_players),
        me_matches=_capped(list(prepared.me_matches)),
        unknown_me_names=_capped(list(mine - prepared.me_matches)),
        plays_to_create=len(prepared.plays) - existing,
        plays_existing=existing,
        rejected=prepared.rejected[:_PROBLEM_CAP],
        warnings=prepared.warnings[:_PROBLEM_CAP],
    )


def _game_values(item: CollectionItem, details: GameDetails | None) -> dict[str, Any]:
    values: dict[str, Any] = {
        "name": item.name[:256],
        "year": item.year,
        "image_url": item.image_url or item.thumbnail_url,
        "min_players": item.min_players,
        "max_players": item.max_players,
        "playing_time_minutes": item.playing_time,
    }
    if details is not None:
        values |= {
            "name": details.name[:256],
            "year": details.year,
            "image_url": details.image_url or values["image_url"],
            "min_players": details.min_players,
            "max_players": details.max_players,
            "playing_time_minutes": details.playing_time,
            "weight": details.weight,
            "designers": list(details.designers),
            "categories": list(details.categories),
        }
    return {k: v for k, v in values.items() if v is not None}


class _Run:
    """State of one commit."""

    def __init__(self, counters: Counters) -> None:
        self.counters = counters
        self.summary = BggSummary(username="")
        self.counts: Counter[str] = Counter()
        self.problems: list[ProblemOut] = []
        self.index = 0

    def done(self, outcome: Outcome, kind: str, ref: str, title: str, reason: str = "") -> None:
        self.counts[outcome] += 1
        self.counters.record(outcome)
        if outcome in ("failed", "skipped") and reason and len(self.problems) < _PROBLEM_CAP:
            self.problems.append(
                ProblemOut(
                    index=self.index,
                    title=title,
                    media_type=None,
                    refs=[RefOut(provider=f"bgg-{kind}", external_id=ref)],
                    outcome=outcome,
                    reason=reason,
                )
            )
        self.index += 1


async def commit_bgg(
    factory: async_sessionmaker[AsyncSession],
    client: BggClient,
    user_id: int,
    data: BggData,
    request: BggImportRequest,
    counters: Counters,
) -> CommitReport:
    """Write the import. A failing play never aborts the rest (each runs in a savepoint)."""
    prepared = prepare(data, request)
    policy = request.on_conflict
    run = _Run(counters)
    run.summary.username = data.username
    run.summary.truncated = data.truncated
    counters.total = len(prepared.games) + len(prepared.plays) + len(prepared.rejected)
    warnings = list(prepared.warnings)
    async with factory() as session:
        user = await session.get(User, user_id)
        if user is None:  # pragma: no cover  (the job runs for an authenticated user)
            raise ProviderError("user not found")
        ctx = await _load(session, user_id, prepared)
        await _commit_games(session, client, user_id, prepared, ctx, request, run, warnings)
        await session.commit()
        await _commit_players(session, user, prepared, ctx, run)
        await session.commit()
        await _commit_plays(session, user_id, prepared, ctx, policy, run)
        await session.commit()
    for rej in prepared.rejected:
        run.summary.plays_failed += 1
        run.done("failed", "play", str(rej.play_id), f"BGG play {rej.play_id}", rej.reason)
    return CommitReport(
        source=ImportSource.BGG,
        total=run.index,
        created=run.counts["created"],
        updated=run.counts["updated"],
        skipped=run.counts["skipped"],
        unmatched=0,
        failed=run.counts["failed"],
        problems=run.problems,
        warnings=warnings[:_PROBLEM_CAP],
        bgg=run.summary,
    )


async def _commit_games(
    session: AsyncSession,
    client: BggClient,
    user_id: int,
    prepared: Prepared,
    ctx: _Context,
    request: BggImportRequest,
    run: _Run,
    warnings: list[str],
) -> None:
    fetched = 0
    for bgg_id, item in prepared.games.items():
        existing = ctx.games.get(bgg_id)
        details: GameDetails | None = None
        if existing is None and request.fetch_details:
            if fetched < limits.BGG_MAX_DETAIL_FETCHES:
                fetched += 1
                details = await _details(client, bgg_id, item.name, warnings)
            elif fetched == limits.BGG_MAX_DETAIL_FETCHES:
                fetched += 1
                warnings.append(
                    f"Details were fetched for the first {limits.BGG_MAX_DETAIL_FETCHES} "
                    "new games only; refresh the others from the game page"
                )
        try:
            async with session.begin_nested():
                outcome = await _save_game(session, user_id, item, existing, details, request, ctx)
        except Exception as exc:  # noqa: BLE001  (one bad game never aborts the import)
            logger.warning("BGG import: game %s failed: %s", bgg_id, exc.__class__.__name__)
            run.done("failed", "game", str(bgg_id), item.name, "could not be saved")
            continue
        if outcome == "created":
            run.summary.games_created += 1
        elif outcome == "updated":
            run.summary.games_updated += 1
        else:
            run.summary.games_skipped += 1
        run.done(outcome, "game", str(bgg_id), item.name)


async def _save_game(
    session: AsyncSession,
    user_id: int,
    item: CollectionItem,
    existing: Game | None,
    details: GameDetails | None,
    request: BggImportRequest,
    ctx: _Context,
) -> Outcome:
    if existing is None:
        game = Game(
            user_id=user_id, bgg_id=item.bgg_id, source="bgg", **_game_values(item, details)
        )
        session.add(game)
        await session.flush()
        ctx.games[item.bgg_id] = game
        return "created"
    if request.on_conflict is BggConflictPolicy.SKIP:
        return "skipped"
    changed = False
    for name, value in _game_values(item, None).items():
        current = getattr(existing, name)
        fill = request.on_conflict is BggConflictPolicy.OVERWRITE or current in (None, "", [])
        if fill and current != value:
            setattr(existing, name, value)
            changed = True
    await session.flush()
    return "updated" if changed else "skipped"


async def _details(
    client: BggClient, bgg_id: int, name: str, warnings: list[str]
) -> GameDetails | None:
    try:
        return await client.get(bgg_id)
    except ProviderError as exc:
        warnings.append(f"Details of {name!r} could not be fetched ({exc.__class__.__name__})")
        return None


async def _commit_players(
    session: AsyncSession, user: User, prepared: Prepared, ctx: _Context, run: _Run
) -> None:
    needs_me = any(line.key == ME for p in prepared.plays for line in p.lines)
    if needs_me:
        me = await get_or_create_me(session, user)
        ctx.me_id = me.id
        ctx.players.setdefault(me.name.lower(), me.id)
    for key, name in prepared.players.items():
        if key in ctx.players:
            continue
        player = Player(user_id=user.id, name=name)
        session.add(player)
        await session.flush()
        ctx.players[key] = player.id
        run.summary.players_created += 1


def _inputs(play: PreparedPlay, ctx: _Context) -> list[ResultInput]:
    """Results of ``play``; two lines that resolve to one player (a BGG name equal to the name
    of your own "me" player) collapse into the first."""
    out: dict[int, ResultInput] = {}
    for line in play.lines:
        pid = _player_id(line, ctx)
        if pid is not None and pid not in out:
            out[pid] = ResultInput(player_id=pid, score=line.score, is_winner=line.is_winner)
    return list(out.values())


async def _commit_plays(
    session: AsyncSession,
    user_id: int,
    prepared: Prepared,
    ctx: _Context,
    policy: BggConflictPolicy,
    run: _Run,
) -> None:
    consumed: Counter[PlayKey] = Counter()
    for n, play in enumerate(prepared.plays, 1):
        title = f"BGG play {play.play_id}"
        game = ctx.games.get(play.game_bgg_id)
        if game is None:
            run.summary.plays_failed += 1
            run.done("failed", "play", str(play.play_id), title, "its game could not be saved")
            continue
        try:
            async with session.begin_nested():
                key = _resolve_key(play, ctx)
                matches = ctx.existing_plays.get(key, []) if key is not None else []
                if key is not None and consumed[key] < len(matches):
                    stored = matches[consumed[key]]
                    consumed[key] += 1
                    outcome = await _apply_existing(session, user_id, stored, play, ctx, policy)
                    if outcome == "updated":
                        run.summary.plays_updated += 1
                    else:
                        run.summary.plays_skipped += 1
                    run.done(outcome, "play", str(play.play_id), title)
                else:
                    created = await create_play(
                        session,
                        user_id,
                        game.id,
                        play.played_at,
                        _inputs(play, ctx),
                        duration_minutes=play.duration,
                        location=play.location,
                        notes=play.notes,
                    )
                    if key is not None:
                        consumed[key] += 1
                        ctx.existing_plays[key].append(created)
                    run.summary.plays_created += 1
                    run.done("created", "play", str(play.play_id), title)
        except Exception as exc:  # noqa: BLE001  (one bad play never aborts the import)
            logger.warning("BGG import: play %s failed: %s", play.play_id, exc.__class__.__name__)
            run.summary.plays_failed += 1
            run.done(
                "failed", "play", str(play.play_id), title, str(exc)[:200] or "could not be saved"
            )
        if n % 100 == 0:
            await session.commit()


async def _apply_existing(
    session: AsyncSession,
    user_id: int,
    stored: Play,
    play: PreparedPlay,
    ctx: _Context,
    policy: BggConflictPolicy,
) -> Outcome:
    """Apply the conflict policy to a play that is already in LumTracker."""
    if policy is BggConflictPolicy.SKIP:
        return "skipped"
    changes: dict[str, object] = {}
    results: list[ResultInput] | None = None
    incoming = _inputs(play, ctx)
    if policy is BggConflictPolicy.OVERWRITE:
        for name, value in (
            ("duration_minutes", play.duration),
            ("notes", play.notes),
            ("location", play.location),
        ):
            if value != getattr(stored, name):
                changes[name] = value
        current = {r.player_id: (r.score, r.is_winner) for r in stored.results}
        resolved = resolve_results(incoming, cooperative=False)
        if {i.player_id: (i.score, bool(i.is_winner)) for i in resolved} != current:
            results = incoming
    else:  # merge: only fill what is missing
        for name, value in (
            ("duration_minutes", play.duration),
            ("notes", play.notes),
            ("location", play.location),
        ):
            if value is not None and getattr(stored, name) is None:
                changes[name] = value
        scores = {i.player_id: i.score for i in incoming}
        if any(r.score is None and scores.get(r.player_id) is not None for r in stored.results):
            results = [
                ResultInput(
                    r.player_id,
                    score=r.score if r.score is not None else scores.get(r.player_id),
                    rank=r.rank,
                    is_winner=r.is_winner,
                    team=r.team,
                )
                for r in stored.results
            ]
    if not changes and results is None:
        return "skipped"
    loaded = (
        await session.scalars(
            select(Play)
            .where(Play.id == stored.id)
            .options(selectinload(Play.results))
            .execution_options(populate_existing=True)
        )
    ).one()
    await update_play(session, user_id, loaded, changes, results)
    return "updated"
