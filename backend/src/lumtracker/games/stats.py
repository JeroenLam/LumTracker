"""Games statistics (``GET /api/games/stats``); exact definitions in ``docs/games-stats.md``.

One query loads the (play, result) rows of the user; everything else is plain Python over that
data (plays are small data), so the number of statements does not depend on the history size.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.games.schemas import GameKind
from lumtracker.games.stats_schemas import (
    Activity,
    ActivityPoint,
    FrequentOpponent,
    GameOpponent,
    GamesStatsOut,
    GameStats,
    HeadToHead,
    HeadToHeadGame,
    MostPlayedGame,
    PlayerStats,
    PlayGroupStats,
    StatsFilters,
    StatsTotals,
)
from lumtracker.models import Game, Play, Player, PlayGroup, PlayResult

TOP_OPPONENTS_PER_GAME = 5
TOP_N = 10

# Outcome of one play for one participant.
WIN, LOSS, DRAW, UNDECIDED, COOP_WON, COOP_LOST = (
    "win",
    "loss",
    "draw",
    "undecided",
    "coop_won",
    "coop_lost",
)


@dataclass
class _R:
    player_id: int
    score: float | None
    rank: int | None
    is_winner: bool


@dataclass
class _Play:
    id: int
    game_id: int
    played_at: datetime
    duration: int | None
    cooperative: bool
    group_id: int | None
    results: list[_R] = field(default_factory=list)

    @property
    def key(self) -> tuple[datetime, int]:
        return (self.played_at, self.id)

    def outcome(self, pid: int) -> str | None:
        """Outcome of player ``pid`` (``None`` if they did not take part)."""
        mine = next((r for r in self.results if r.player_id == pid), None)
        if mine is None:
            return None
        if self.cooperative:
            return COOP_WON if mine.is_winner else COOP_LOST
        if not any(r.is_winner for r in self.results):
            return UNDECIDED
        if mine.is_winner:
            everyone = len(self.results) > 1 and all(r.is_winner for r in self.results)
            return DRAW if everyone else WIN
        return LOSS


def _rate(num: int, den: int) -> float | None:
    return round(num / den, 4) if den else None


def _mean(values: list[float]) -> float | None:
    return round(sum(values) / len(values), 2) if values else None


class _Tally:
    """Counts of outcomes."""

    def __init__(self) -> None:
        self.c: dict[str, int] = defaultdict(int)

    def add(self, outcome: str) -> None:
        self.c[outcome] += 1

    @property
    def decided(self) -> int:
        return self.c[WIN] + self.c[LOSS] + self.c[DRAW]

    @property
    def competitive(self) -> int:
        return self.decided + self.c[UNDECIDED]

    @property
    def coop(self) -> int:
        return self.c[COOP_WON] + self.c[COOP_LOST]

    def win_rate(self) -> float | None:
        return _rate(self.c[WIN], self.decided)


async def load_plays(
    session: AsyncSession,
    user_id: int,
    *,
    game_id: int | None = None,
    kind: GameKind | None = None,
    include_archived: bool = True,
) -> dict[int, _Play]:
    """Every play of the user after the game filters (chronological), with its results.

    One statement. Also used by the placement statistics (``games/placement.py``).
    """
    stmt = (
        select(
            Play.id,
            Play.game_id,
            Play.played_at,
            Play.duration_minutes,
            Play.cooperative,
            Play.group_id,
            PlayResult.player_id,
            PlayResult.score,
            PlayResult.rank,
            PlayResult.is_winner,
        )
        .join(PlayResult, PlayResult.play_id == Play.id)
        .where(Play.user_id == user_id)
        .order_by(Play.played_at, Play.id, PlayResult.id)
    )
    if game_id is not None:
        stmt = stmt.where(Play.game_id == game_id)
    if kind is not None:  # plays of games of that kind; every figure below sees only those
        stmt = stmt.where(Play.game_id.in_(select(Game.id).where(Game.kind == kind)))
    if not include_archived:
        stmt = stmt.where(Play.game_id.in_(select(Game.id).where(Game.archived.is_(False))))
    plays: dict[int, _Play] = {}
    for pid, gid, at, dur, coop, grp, rpid, score, rank, win in await session.execute(stmt):
        p = plays.get(pid)
        if p is None:
            p = plays[pid] = _Play(pid, gid, at, dur, coop, grp)
        p.results.append(_R(rpid, score, rank, win))
    return plays


async def games_stats(
    session: AsyncSession,
    user_id: int,
    *,
    year: int | None = None,
    game_id: int | None = None,
    player_id: int | None = None,
    include_archived: bool = True,
    group_id: int | None = None,
    kind: GameKind | None = None,
) -> GamesStatsOut:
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
    scoped = [p for p in plays.values() if player_id is None or _in(p, player_id)]
    in_group = [p for p in scoped if group_id is None or p.group_id == group_id]
    available_years = sorted({p.played_at.astimezone(UTC).year for p in in_group}, reverse=True)
    by_year = [p for p in scoped if year is None or p.played_at.astimezone(UTC).year == year]
    sel = [p for p in by_year if group_id is None or p.group_id == group_id]

    games = {g.id: g for g in await session.scalars(select(Game).where(Game.user_id == user_id))}
    players = {
        pl.id: pl for pl in await session.scalars(select(Player).where(Player.user_id == user_id))
    }

    def visible(pid: int) -> bool:
        return include_archived or not players[pid].archived

    groups_out = await _group_stats(session, user_id, by_year, me_id)

    # --- totals ----------------------------------------------------------------------------
    mine = _Tally()
    my_plays = 0
    if me_id is not None:
        for p in sel:
            o = p.outcome(me_id)
            if o is not None:
                my_plays += 1
                mine.add(o)
    durations = [p.duration for p in sel if p.duration is not None]
    totals = StatsTotals(
        plays=len(sel),
        games=len({p.game_id for p in sel}),
        players=len({r.player_id for p in sel for r in p.results if visible(r.player_id)}),
        hours_played=round(sum(durations) / 60, 2),
        plays_with_duration=len(durations),
        my_plays=my_plays,
        my_competitive_plays=mine.competitive,
        my_wins=mine.c[WIN],
        my_losses=mine.c[LOSS],
        my_draws=mine.c[DRAW],
        my_undecided=mine.c[UNDECIDED],
        my_win_rate=mine.win_rate(),
        cooperative_plays=mine.coop,
        cooperative_won=mine.c[COOP_WON],
        cooperative_lost=mine.c[COOP_LOST],
    )

    # --- head to head ----------------------------------------------------------------------
    h2h: list[HeadToHead] = []
    if me_id is not None:
        together: dict[int, list[_Play]] = defaultdict(list)
        for p in sel:  # already chronological
            if _in(p, me_id):
                for r in p.results:
                    if r.player_id != me_id and visible(r.player_id):
                        together[r.player_id].append(p)
        for opp, ps in together.items():
            if player_id is not None and player_id != me_id and opp != player_id:
                continue
            h2h.append(_head_to_head(me_id, opp, players[opp], ps, games))
        h2h.sort(key=lambda h: (-h.plays_together, h.name.lower(), h.player_id))

    # --- by game ---------------------------------------------------------------------------
    by_game_plays: dict[int, list[_Play]] = defaultdict(list)
    for p in sel:
        by_game_plays[p.game_id].append(p)
    by_game: list[GameStats] = []
    for gid, ps in by_game_plays.items():
        by_game.append(_game_stats(games[gid], ps, me_id, players, visible))
    by_game.sort(key=lambda g: (-g.plays, g.name.lower(), g.game_id))

    # --- players ---------------------------------------------------------------------------
    pstats: list[PlayerStats] = []
    seen: dict[int, list[_Play]] = defaultdict(list)
    for p in sel:
        for r in p.results:
            seen[r.player_id].append(p)
    for pid, ps in seen.items():
        if not visible(pid):
            continue
        t = _Tally()
        for p in ps:
            o = p.outcome(pid)
            assert o is not None
            t.add(o)
        results = [r for p in ps for r in p.results if r.player_id == pid]
        pl = players[pid]
        pstats.append(
            PlayerStats(
                player_id=pid,
                name=pl.name,
                is_me=pl.is_me,
                archived=pl.archived,
                plays=len(ps),
                competitive_plays=t.competitive,
                wins=t.c[WIN],
                losses=t.c[LOSS],
                draws=t.c[DRAW],
                undecided=t.c[UNDECIDED],
                win_rate=t.win_rate(),
                cooperative_plays=t.coop,
                cooperative_won=t.c[COOP_WON],
                cooperative_lost=t.c[COOP_LOST],
                average_score=_mean([r.score for r in results if r.score is not None]),
                average_rank=_mean([float(r.rank) for r in results if r.rank is not None]),
            )
        )
    pstats.sort(key=lambda s: (-s.plays, s.name.lower(), s.player_id))

    # --- activity --------------------------------------------------------------------------
    counts: dict[str, int] = defaultdict(int)
    for p in sel:
        at = p.played_at.astimezone(UTC)
        counts[f"{at.year:04d}-{at.month:02d}" if year is not None else f"{at.year:04d}"] += 1
    if year is not None:
        periods = [f"{year:04d}-{m:02d}" for m in range(1, 13)]
    elif counts:
        periods = [f"{y:04d}" for y in range(int(min(counts)), int(max(counts)) + 1)]
    else:
        periods = []
    most_played = sorted(by_game, key=lambda g: (-g.plays, g.name.lower(), g.game_id))[:TOP_N]
    activity = Activity(
        granularity="month" if year is not None else "year",
        periods=[ActivityPoint(period=k, plays=counts.get(k, 0)) for k in periods],
        most_played_games=[
            MostPlayedGame(game_id=g.game_id, name=g.name, plays=g.plays) for g in most_played
        ],
        frequent_opponents=[
            FrequentOpponent(player_id=h.player_id, name=h.name, plays=h.plays_together)
            for h in h2h[:TOP_N]
        ],
        available_years=available_years,
    )
    return GamesStatsOut(
        filters=StatsFilters(
            year=year,
            game_id=game_id,
            player_id=player_id,
            include_archived=include_archived,
            group_id=group_id,
            kind=kind,
        ),
        has_me=me_id is not None,
        totals=totals,
        head_to_head=h2h,
        by_game=by_game,
        players=pstats,
        activity=activity,
        groups=groups_out,
    )


async def _group_stats(
    session: AsyncSession, user_id: int, plays: list[_Play], me_id: int | None
) -> list[PlayGroupStats]:
    """Each of the user's play groups over ``plays`` (already filtered, not by group)."""
    groups = (await session.scalars(select(PlayGroup).where(PlayGroup.user_id == user_id))).all()
    rows = []
    for g in groups:
        mine = _Tally()
        in_group = [p for p in plays if p.group_id == g.id]
        if me_id is not None:
            for p in in_group:
                o = p.outcome(me_id)
                if o is not None:
                    mine.add(o)
        rows.append(
            PlayGroupStats(
                group_id=g.id,
                name=g.name,
                archived=g.archived,
                plays=len(in_group),
                my_wins=mine.c[WIN],
                my_losses=mine.c[LOSS],
                my_draws=mine.c[DRAW],
                my_win_rate=mine.win_rate(),
            )
        )
    rows.sort(key=lambda r: (-r.plays, r.name.lower(), r.group_id))
    return rows


def _in(p: _Play, pid: int) -> bool:
    return any(r.player_id == pid for r in p.results)


def _pair_outcome(p: _Play, me: int, opp: int) -> str:
    """How one play split between me and ``opp`` (both took part): a ``counts`` key."""
    if p.cooperative:
        return "coop_won" if p.outcome(me) == COOP_WON else "coop_lost"
    mine, theirs = p.outcome(me), p.outcome(opp)
    if mine == UNDECIDED:
        return "undecided"
    i_won = mine in (WIN, DRAW)
    they_won = theirs in (WIN, DRAW)
    if i_won and they_won:
        return "draws"
    if i_won:
        return "my_wins"
    return "their_wins" if they_won else "neither"


def _head_to_head(
    me: int, opp: int, pl: Player, plays: list[_Play], games: dict[int, Game]
) -> HeadToHead:
    """Head to head over ``plays`` (chronological, all with both players)."""
    counts: dict[str, int] = defaultdict(int)
    streak = best_me = best_them = 0  # streak > 0: I won the last n, < 0: they did
    for p in plays:
        outcome = _pair_outcome(p, me, opp)
        counts[outcome] += 1
        if outcome == "my_wins":
            streak = streak + 1 if streak > 0 else 1
            best_me = max(best_me, streak)
        elif outcome == "their_wins":
            streak = streak - 1 if streak < 0 else -1
            best_them = max(best_them, -streak)
        elif outcome in ("draws", "neither"):
            streak = 0  # undecided and cooperative plays are skipped
    by_game: dict[int, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for p in plays:
        by_game[p.game_id]["plays"] += 1
        by_game[p.game_id][_pair_outcome(p, me, opp)] += 1
    game_rows = []
    for gid, c in by_game.items():
        decided = c["my_wins"] + c["their_wins"] + c["draws"] + c["neither"]
        game_rows.append(
            HeadToHeadGame(
                game_id=gid,
                name=games[gid].name,
                plays_together=c["plays"],
                my_wins=c["my_wins"],
                their_wins=c["their_wins"],
                draws=c["draws"],
                neither=c["neither"],
                undecided=c["undecided"],
                my_win_rate=_rate(c["my_wins"], decided),
                their_win_rate=_rate(c["their_wins"], decided),
                cooperative_won=c["coop_won"],
                cooperative_lost=c["coop_lost"],
            )
        )
    game_rows.sort(key=lambda g: (-g.plays_together, g.name.lower(), g.game_id))
    decided = counts["my_wins"] + counts["their_wins"] + counts["draws"] + counts["neither"]
    competitive = decided + counts["undecided"]
    coop = counts["coop_won"] + counts["coop_lost"]
    return HeadToHead(
        player_id=opp,
        name=pl.name,
        archived=pl.archived,
        plays_together=len(plays),
        competitive_plays=competitive,
        decided_plays=decided,
        my_wins=counts["my_wins"],
        their_wins=counts["their_wins"],
        draws=counts["draws"],
        neither=counts["neither"],
        undecided=counts["undecided"],
        my_win_rate=_rate(counts["my_wins"], decided),
        their_win_rate=_rate(counts["their_wins"], decided),
        cooperative_plays=coop,
        cooperative_won=counts["coop_won"],
        cooperative_lost=counts["coop_lost"],
        current_streak=streak,
        best_streak_me=best_me,
        best_streak_them=best_them,
        last_played_at=max(plays, key=lambda p: p.key).played_at if plays else None,
        games=game_rows,
    )


def _game_stats(
    game: Game,
    plays: list[_Play],
    me: int | None,
    players: dict[int, Player],
    visible: Callable[[int], bool],
) -> GameStats:
    mine = _Tally()
    my_plays = 0
    scores: list[float] = []
    my_scores: list[float] = []
    per_player: dict[int, _Tally] = defaultdict(_Tally)
    for p in plays:
        for r in p.results:
            if r.score is not None:
                scores.append(r.score)
                if r.player_id == me:
                    my_scores.append(r.score)
            o = p.outcome(r.player_id)
            assert o is not None
            per_player[r.player_id].add(o)
    if me is not None and me in per_player:
        mine = per_player[me]
        my_plays = sum(1 for p in plays if _in(p, me))
    opponents = [
        GameOpponent(
            player_id=pid,
            name=players[pid].name,
            plays=sum(1 for p in plays if _in(p, pid)),
            wins=t.c[WIN],
            win_rate=t.win_rate(),
        )
        for pid, t in per_player.items()
        if pid != me and visible(pid)
    ]
    opponents.sort(key=lambda o: (-o.wins, -o.plays, o.name.lower(), o.player_id))
    return GameStats(
        game_id=game.id,
        name=game.name,
        archived=game.archived,
        plays=len(plays),
        my_plays=my_plays,
        my_wins=mine.c[WIN],
        my_losses=mine.c[LOSS],
        my_draws=mine.c[DRAW],
        my_win_rate=mine.win_rate(),
        cooperative_plays=mine.coop,
        cooperative_won=mine.c[COOP_WON],
        cooperative_lost=mine.c[COOP_LOST],
        average_score=_mean(scores),
        my_average_score=_mean(my_scores),
        opponents=opponents[:TOP_OPPONENTS_PER_GAME],
        last_played_at=max(plays, key=lambda p: p.key).played_at,
    )
