"""HTTP API of the Games module (``/api/games``); rules and data model in ``docs/games.md``.

Route order matters: the fixed paths (``/players``, ``/plays``, ``/search-bgg``, ``/from-bgg``)
are declared before ``/{game_id}``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import JSONResponse
from sqlalchemy import ColumnElement, case, desc, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.errors import error_response
from lumtracker.games import service
from lumtracker.games.bgg import BggClient, GameDetails, get_bgg_client
from lumtracker.games.comparison import comparisons
from lumtracker.games.comparison_schemas import ComparisonsOut
from lumtracker.games.overall_stats import overall_stats
from lumtracker.games.placement import placements
from lumtracker.games.placement_schemas import PlacementOut
from lumtracker.games.rating_schemas import RatingsOut
from lumtracker.games.rating_service import skill_ratings
from lumtracker.games.rivalries import rivalries
from lumtracker.games.rivalries_schemas import RivalriesOut
from lumtracker.games.schemas import (
    ArchivedFilter,
    BggAdd,
    BggSearchHit,
    BggSearchOut,
    GameCreate,
    GameKind,
    GameOut,
    GamePage,
    GameSort,
    GameUpdate,
    PlayCreate,
    PlayerCreate,
    PlayerList,
    PlayerMerge,
    PlayerMergeOut,
    PlayerOut,
    PlayerUpdate,
    PlayGroupCreate,
    PlayGroupList,
    PlayGroupOut,
    PlayGroupUpdate,
    PlayOut,
    PlayPage,
    PlayResultIn,
    PlayResultOut,
    PlayUpdate,
    PlayWinnerOut,
    SteamAdd,
    SteamSearchHit,
    SteamSearchOut,
)
from lumtracker.games.service import GamesError, ResultInput
from lumtracker.games.stats import games_stats
from lumtracker.games.stats_schemas import GamesStatsOut, OverallStatsOut
from lumtracker.models import ActivityCategory, Game, Play, Player, PlayGroup, PlayResult, User
from lumtracker.providers import (
    NotFound,
    ProviderConfigError,
    ProviderError,
    ProviderUnavailable,
    RateLimited,
)
from lumtracker.providers.client import bypass_caches
from lumtracker.providers.sources.steam import STEAM_PROVIDER, SteamAppDetails, SteamProvider
from lumtracker.sources.service import disabled_providers
from lumtracker.wrapped import service as activity

router = APIRouter(prefix="/api/games", tags=["games"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


def bgg_client(request: Request) -> BggClient:
    """The BoardGameGeek client for the app's settings (tests override this dependency)."""
    return get_bgg_client(request.app.state.settings)


Bgg = Annotated[BggClient, Depends(bgg_client)]

_STATUS = {
    "not_found": 404,
    "game_not_found": 422,  # a play body naming a game that is not the user's
    "player_not_found": 422,
    "duplicate_name": 409,
    "player_in_use": 409,
    "me_player": 409,
    "same_player": 422,
    "group_not_found": 422,  # a play body naming a group that is not the user's
}


def _http(exc: GamesError) -> HTTPException:
    return HTTPException(_STATUS.get(exc.code, 422), exc.args[0])


def _provider_http(exc: ProviderError) -> HTTPException:
    """BGG failures: 404 unknown id, 503 not configured, 429 rate limit, 502 anything else."""
    if isinstance(exc, NotFound):
        return HTTPException(404, "Not found at BoardGameGeek")
    if isinstance(exc, ProviderConfigError):
        return HTTPException(503, str(exc))  # the message says manual add still works
    if isinstance(exc, RateLimited):
        return HTTPException(429, "BoardGameGeek is rate limiting requests; try again shortly")
    if isinstance(exc, ProviderUnavailable):
        return HTTPException(502, f"BoardGameGeek is unavailable: {exc}")
    return HTTPException(502, f"BoardGameGeek failed: {exc}")


def _steam_http(exc: ProviderError) -> HTTPException:
    """Steam failures: 404 unknown app, 503 switched off, 429 rate limit, 502 anything else."""
    if isinstance(exc, NotFound):
        return HTTPException(404, "Not found on Steam")
    if isinstance(exc, ProviderConfigError):
        return HTTPException(503, str(exc))
    if isinstance(exc, RateLimited):
        return HTTPException(429, "Steam is rate limiting requests; try again shortly")
    if isinstance(exc, ProviderUnavailable):
        return HTTPException(502, f"Steam is unavailable: {exc}")
    return HTTPException(502, f"Steam failed: {exc}")


async def _steam_source(request: Request, session: AsyncSession, user: User) -> SteamProvider:
    """The Steam source, or 503 when the server or this user has it switched off."""
    registry = request.app.state.providers
    manual = "Adding games manually still works"
    if not registry.is_enabled(STEAM_PROVIDER):
        entry = next((e for e in registry.status() if e["name"] == STEAM_PROVIDER), None)
        reason = (entry or {}).get("error") or "Steam is turned off in the server configuration"
        raise HTTPException(503, f"{reason}. {manual}")
    if STEAM_PROVIDER in await disabled_providers(session, user.id):
        raise HTTPException(503, f"Steam is turned off for you under Settings > Sources. {manual}")
    provider = registry.get(STEAM_PROVIDER)
    if not isinstance(provider, SteamProvider):
        raise HTTPException(503, f"Steam is not available. {manual}")
    return provider


async def _owned_game(session: AsyncSession, user: User, game_id: int) -> Game:
    game = await session.get(Game, game_id)
    if game is None or game.user_id != user.id:
        raise HTTPException(404, "game not found")
    return game


async def _owned_player(session: AsyncSession, user: User, player_id: int) -> Player:
    player = await session.get(Player, player_id)
    if player is None or player.user_id != user.id:
        raise HTTPException(404, "player not found")
    return player


# --- games: serialisation ----------------------------------------------------------------


async def _me_id(session: AsyncSession, user: User) -> int | None:
    return await session.scalar(
        select(Player.id).where(Player.user_id == user.id, Player.is_me.is_(True))
    )


async def _game_outs(session: AsyncSession, user: User, games: Sequence[Game]) -> list[GameOut]:
    """Games with play statistics from two grouped queries (not one per game)."""
    ids = [g.id for g in games]
    plays: dict[int, tuple[int, datetime | None]] = {}
    mine: dict[int, tuple[int, int]] = {}
    if ids:
        play_rows = await session.execute(
            select(Play.game_id, func.count(), func.max(Play.played_at))
            .where(Play.user_id == user.id, Play.game_id.in_(ids))
            .group_by(Play.game_id)
        )
        plays = {gid: (n, last) for gid, n, last in play_rows}
        me = await _me_id(session, user)
        if me is not None:
            win_rows = await session.execute(
                select(
                    Play.game_id,
                    func.count(),
                    func.coalesce(func.sum(case((PlayResult.is_winner.is_(True), 1), else_=0)), 0),
                )
                .join(PlayResult, PlayResult.play_id == Play.id)
                .where(Play.user_id == user.id, Play.game_id.in_(ids), PlayResult.player_id == me)
                .group_by(Play.game_id)
            )
            mine = {gid: (n, int(w)) for gid, n, w in win_rows}
    out = []
    for g in games:
        count, last = plays.get(g.id, (0, None))
        my_plays, my_wins = mine.get(g.id, (0, 0))
        out.append(
            GameOut.model_validate(
                {
                    **{k: getattr(g, k) for k in GameOut.model_fields if hasattr(g, k)},
                    "play_count": count,
                    "last_played_at": last,
                    "my_play_count": my_plays,
                    "my_wins": my_wins,
                }
            )
        )
    return out


async def _game_out(session: AsyncSession, user: User, game: Game) -> GameOut:
    return (await _game_outs(session, user, [game]))[0]


# --- games: endpoints --------------------------------------------------------------------


@router.get("", response_model=GamePage)
async def list_games(
    session: DbSession,
    user: CurrentUser,
    q: Annotated[str | None, Query(description="Name contains (ignoring case).")] = None,
    archived: Annotated[ArchivedFilter, Query()] = "exclude",
    kind: Annotated[GameKind | None, Query(description="Only games of this kind.")] = None,
    sort: Annotated[
        GameSort,
        Query(
            description="name (A-Z), last_played (newest first), plays (most first), year (newest)."
        ),
    ] = "name",
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> GamePage:
    """The user's games with play counts and last played date."""
    agg = (
        select(
            Play.game_id.label("game_id"),
            func.count().label("n"),
            func.max(Play.played_at).label("last"),
        )
        .where(Play.user_id == user.id)
        .group_by(Play.game_id)
        .subquery()
    )
    where = [Game.user_id == user.id]
    if q and q.strip():
        escaped = q.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(func.lower(Game.name).like(f"%{escaped}%", escape="\\"))
    if archived == "exclude":
        where.append(Game.archived.is_(False))
    elif archived == "only":
        where.append(Game.archived.is_(True))
    if kind is not None:
        where.append(Game.kind == kind)
    stmt = select(Game).outerjoin(agg, agg.c.game_id == Game.id).where(*where)
    order = {
        "name": [func.lower(Game.name)],
        "last_played": [agg.c.last.is_(None), desc(agg.c.last)],
        "plays": [desc(func.coalesce(agg.c.n, 0)), func.lower(Game.name)],
        "year": [Game.year.is_(None), desc(Game.year), func.lower(Game.name)],
    }[sort]
    total = await session.scalar(select(func.count()).select_from(Game).where(*where)) or 0
    games = (
        await session.scalars(stmt.order_by(*order, Game.id).limit(limit).offset(offset))
    ).all()
    return GamePage(
        items=await _game_outs(session, user, games), total=total, limit=limit, offset=offset
    )


@router.post("", response_model=GameOut, status_code=201)
async def create_game(body: GameCreate, session: DbSession, user: CurrentUser) -> GameOut:
    """Add a game by hand."""
    game = Game(user_id=user.id, source="manual", **body.model_dump())
    session.add(game)
    await session.commit()
    await session.refresh(game)
    return await _game_out(session, user, game)


@router.get("/search-bgg", response_model=BggSearchOut)
async def search_bgg(
    session: DbSession,
    user: CurrentUser,
    bgg: Bgg,
    q: Annotated[str, Query(min_length=1, max_length=200)],
) -> BggSearchOut:
    """Search BoardGameGeek by name; hits already in the user's games are flagged."""
    try:
        hits = await bgg.search(q)
    except ProviderError as exc:
        raise _provider_http(exc) from exc
    known = {
        a: b
        for a, b in await session.execute(
            select(Game.bgg_id, Game.id).where(
                Game.user_id == user.id, Game.bgg_id.in_([h.bgg_id for h in hits])
            )
        )
    }
    return BggSearchOut(
        items=[
            BggSearchHit(
                bgg_id=h.bgg_id,
                name=h.name,
                year=h.year,
                is_expansion=h.is_expansion,
                already_added=h.bgg_id in known,
                game_id=known.get(h.bgg_id),
            )
            for h in hits
        ]
    )


def _from_details(d: GameDetails) -> dict[str, object]:
    return {
        "name": d.name,
        "year": d.year,
        "image_url": d.image_url,
        "bgg_id": d.bgg_id,
        "min_players": d.min_players,
        "max_players": d.max_players,
        "playing_time_minutes": d.playing_time,
        "weight": d.weight,
        "designers": list(d.designers),
        "categories": list(d.categories),
        "source": "bgg",
    }


def _exists(game_id: int) -> JSONResponse:
    return error_response(
        409,
        "conflict",
        "This game is already in your games",
        details={"game_id": game_id},
    )


@router.post(
    "/from-bgg",
    response_model=GameOut,
    status_code=201,
    responses={409: {"description": "Already added; the error details hold `game_id`."}},
)
async def add_from_bgg(body: BggAdd, session: DbSession, user: CurrentUser, bgg: Bgg) -> object:
    """Add a game from BoardGameGeek by its id."""
    existing = await session.scalar(
        select(Game.id).where(Game.user_id == user.id, Game.bgg_id == body.bgg_id)
    )
    if existing is not None:
        return _exists(existing)
    try:
        details = await bgg.get(body.bgg_id)
    except ProviderError as exc:
        raise _provider_http(exc) from exc
    # BoardGameGeek only lists board games. The kind is not part of the details, so a refresh
    # never changes a kind the user has set.
    game = Game(user_id=user.id, kind="board", **_from_details(details))
    session.add(game)
    try:
        await session.commit()
    except IntegrityError:  # added concurrently
        await session.rollback()
        existing = await session.scalar(
            select(Game.id).where(Game.user_id == user.id, Game.bgg_id == details.bgg_id)
        )
        if existing is None:
            raise
        return _exists(existing)
    await session.refresh(game)
    return await _game_out(session, user, game)


# --- Steam (computer games; kind video; see docs/providers/steam.md) --------------------


@router.get("/search-steam", response_model=SteamSearchOut)
async def search_steam(
    request: Request,
    session: DbSession,
    user: CurrentUser,
    q: Annotated[str, Query(min_length=1, max_length=200)],
) -> SteamSearchOut:
    """Search the Steam store by name; apps already in the user's games are flagged."""
    steam = await _steam_source(request, session, user)
    try:
        hits = await steam.search_store(q)
    except ProviderError as exc:
        raise _steam_http(exc) from exc
    known = {
        a: b
        for a, b in await session.execute(
            select(Game.steam_app_id, Game.id).where(
                Game.user_id == user.id, Game.steam_app_id.in_([h.app_id for h in hits])
            )
        )
    }
    return SteamSearchOut(
        items=[
            SteamSearchHit(
                app_id=h.app_id,
                name=h.name,
                already_added=h.app_id in known,
                game_id=known.get(h.app_id),
            )
            for h in hits
        ]
    )


def _from_steam(d: SteamAppDetails) -> dict[str, object]:
    return {
        "name": d.name,
        "year": d.year,
        "image_url": d.image_url,
        "steam_app_id": d.app_id,
        "designers": list(d.developers),
        "categories": list(d.categories),
        "source": "steam",
    }


@router.post(
    "/from-steam",
    response_model=GameOut,
    status_code=201,
    responses={
        409: {"description": "Already added; the error details hold `game_id`."},
        422: {"description": "The Steam app is not a game (DLC, demo, ...)."},
    },
)
async def add_from_steam(
    body: SteamAdd, request: Request, session: DbSession, user: CurrentUser
) -> object:
    """Add a computer game from the Steam store by its app id (kind ``video``)."""
    existing = await session.scalar(
        select(Game.id).where(Game.user_id == user.id, Game.steam_app_id == body.app_id)
    )
    if existing is not None:
        return _exists(existing)
    steam = await _steam_source(request, session, user)
    try:
        details = await steam.app_details(body.app_id)
    except ProviderError as exc:
        raise _steam_http(exc) from exc
    if details.app_type not in (None, "game"):
        raise HTTPException(
            422,
            f"Steam app {body.app_id} is a {details.app_type}, not a game; only games can be added",
        )
    # The store does not say whether a title is a computer game, so the kind is set here; the
    # user can change it afterwards (a refresh never does).
    game = Game(user_id=user.id, kind="video", **_from_steam(details))
    session.add(game)
    try:
        await session.commit()
    except IntegrityError:  # added concurrently
        await session.rollback()
        existing = await session.scalar(
            select(Game.id).where(Game.user_id == user.id, Game.steam_app_id == body.app_id)
        )
        if existing is None:
            raise
        return _exists(existing)
    await session.refresh(game)
    return await _game_out(session, user, game)


# --- players -----------------------------------------------------------------------------


async def _owned_group(session: AsyncSession, user: User, group_id: int) -> PlayGroup:
    group = await session.get(PlayGroup, group_id)
    if group is None or group.user_id != user.id:
        raise HTTPException(404, "group not found")
    return group


async def _player_outs(session: AsyncSession, players: Sequence[Player]) -> list[PlayerOut]:
    ids = [p.id for p in players]
    counts: dict[int, int] = {}
    if ids:
        counts = {
            a: b
            for a, b in await session.execute(
                select(PlayResult.player_id, func.count())
                .where(PlayResult.player_id.in_(ids))
                .group_by(PlayResult.player_id)
            )
        }
    group_ids = {p.group_id for p in players if p.group_id is not None}
    group_names: dict[int, str] = {}
    if group_ids:
        rows = await session.execute(
            select(PlayGroup.id, PlayGroup.name).where(PlayGroup.id.in_(group_ids))
        )
        group_names = {gid: name for gid, name in rows}
    return [
        PlayerOut(
            id=p.id,
            name=p.name,
            colour=p.colour,
            archived=p.archived,
            is_me=p.is_me,
            created_at=p.created_at,
            play_count=counts.get(p.id, 0),
            group_id=p.group_id,
            group_name=group_names.get(p.group_id) if p.group_id is not None else None,
        )
        for p in players
    ]


@router.get("/stats", response_model=GamesStatsOut)
async def stats(
    session: DbSession,
    user: CurrentUser,
    year: Annotated[int | None, Query(ge=1900, le=2200, description="Calendar year (UTC).")] = None,
    game_id: Annotated[int | None, Query(description="Only plays of this game.")] = None,
    player_id: Annotated[
        int | None, Query(description="Only plays this player took part in.")
    ] = None,
    include_archived: Annotated[
        bool, Query(description="Include archived games and players (default true).")
    ] = True,
    group_id: Annotated[
        int | None,
        Query(description="Only plays of this play group (404 if not yours). Omit for all plays."),
    ] = None,
    kind: Annotated[
        GameKind | None,
        Query(description="Only plays of games of this kind (board, video, web, other)."),
    ] = None,
) -> GamesStatsOut:
    """Win/loss statistics, head to head against the "me" player; see docs/games-stats.md."""
    if game_id is not None:
        await _owned_game(session, user, game_id)
    if player_id is not None:
        await _owned_player(session, user, player_id)
    if group_id is not None:
        await _owned_group(session, user, group_id)
    return await games_stats(
        session,
        user.id,
        year=year,
        game_id=game_id,
        player_id=player_id,
        include_archived=include_archived,
        group_id=group_id,
        kind=kind,
    )


@router.get("/stats/overall", response_model=OverallStatsOut)
async def overall_stats_route(
    session: DbSession,
    user: CurrentUser,
    year: Annotated[int | None, Query(ge=1900, le=2200, description="Calendar year (UTC).")] = None,
    game_id: Annotated[int | None, Query(description="Only plays of this game.")] = None,
    include_archived: Annotated[
        bool, Query(description="Include archived games and players (default true).")
    ] = True,
    group_id: Annotated[
        int | None,
        Query(description="Only plays of this play group (404 if not yours). Omit for all plays."),
    ] = None,
    kind: Annotated[
        GameKind | None,
        Query(description="Only plays of games of this kind (board, video, web, other)."),
    ] = None,
) -> OverallStatsOut:
    """Per-player wins, losses, draws, average position and favourite game; docs/games-stats.md."""
    if game_id is not None:
        await _owned_game(session, user, game_id)
    if group_id is not None:
        await _owned_group(session, user, group_id)
    return await overall_stats(
        session,
        user.id,
        year=year,
        game_id=game_id,
        include_archived=include_archived,
        group_id=group_id,
        kind=kind,
    )


@router.get("/rivalries", response_model=RivalriesOut)
async def rivalry_matrix(
    session: DbSession,
    user: CurrentUser,
    year: Annotated[int | None, Query(ge=1900, le=2200, description="Calendar year (UTC).")] = None,
    game_id: Annotated[int | None, Query(description="Only plays of this game.")] = None,
    group_id: Annotated[
        int | None,
        Query(description="Only plays of this play group (404 if not yours). Omit for all plays."),
    ] = None,
    kind: Annotated[
        GameKind | None,
        Query(description="Only plays of games of this kind (board, video, web, other)."),
    ] = None,
) -> RivalriesOut:
    """Who beats whom: wins, losses and ties between every pair of players; docs/games-stats.md."""
    if game_id is not None:
        await _owned_game(session, user, game_id)
    if group_id is not None:
        await _owned_group(session, user, group_id)
    return await rivalries(
        session,
        user.id,
        year=year,
        game_id=game_id,
        group_id=group_id,
        kind=kind,
    )


@router.get("/players/{player_id}/placements", response_model=PlacementOut)
async def player_placements(
    player_id: int,
    session: DbSession,
    user: CurrentUser,
    year: Annotated[int | None, Query(ge=1900, le=2200, description="Calendar year (UTC).")] = None,
    game_id: Annotated[int | None, Query(description="Only plays of this game.")] = None,
    group_id: Annotated[
        int | None,
        Query(description="Only plays of this play group (404 if not yours). Omit for all plays."),
    ] = None,
    kind: Annotated[
        GameKind | None,
        Query(description="Only plays of games of this kind (board, video, web, other)."),
    ] = None,
) -> PlacementOut:
    """Where the player places in plays, normalised for the player count; docs/games-stats.md."""
    player = await _owned_player(session, user, player_id)
    if game_id is not None:
        await _owned_game(session, user, game_id)
    if group_id is not None:
        await _owned_group(session, user, group_id)
    return await placements(
        session,
        user.id,
        player_id,
        player.name,
        year=year,
        game_id=game_id,
        group_id=group_id,
        kind=kind,
    )


@router.get("/players/{player_id}/comparisons", response_model=ComparisonsOut)
async def player_comparisons(
    player_id: int,
    session: DbSession,
    user: CurrentUser,
    year: Annotated[int | None, Query(ge=1900, le=2200, description="Calendar year (UTC).")] = None,
    game_id: Annotated[int | None, Query(description="Only plays of this game.")] = None,
    group_id: Annotated[
        int | None,
        Query(description="Only plays of this play group (404 if not yours). Omit for all plays."),
    ] = None,
    kind: Annotated[
        GameKind | None,
        Query(description="Only plays of games of this kind (board, video, web, other)."),
    ] = None,
) -> ComparisonsOut:
    """How often each other player finished above or below this player; docs/games-stats.md."""
    player = await _owned_player(session, user, player_id)
    if game_id is not None:
        await _owned_game(session, user, game_id)
    if group_id is not None:
        await _owned_group(session, user, group_id)
    return await comparisons(
        session,
        user.id,
        player_id,
        player.name,
        year=year,
        game_id=game_id,
        group_id=group_id,
        kind=kind,
    )


@router.get("/ratings", response_model=RatingsOut)
async def rating_summary(
    session: DbSession,
    user: CurrentUser,
    year: Annotated[int | None, Query(ge=1900, le=2200, description="Calendar year (UTC).")] = None,
    game_id: Annotated[int | None, Query(description="Only plays of this game.")] = None,
    group_id: Annotated[
        int | None,
        Query(description="Only plays of this play group (404 if not yours). Omit for all plays."),
    ] = None,
    kind: Annotated[
        GameKind | None,
        Query(description="Only plays of games of this kind (board, video, web, other)."),
    ] = None,
    player_id: Annotated[
        int | None,
        Query(description="Only this player's rating and history (404 if not yours)."),
    ] = None,
) -> RatingsOut:
    """Skill ratings (Elo) over the filtered plays; docs/games-stats.md ("Rating")."""
    if game_id is not None:
        await _owned_game(session, user, game_id)
    if group_id is not None:
        await _owned_group(session, user, group_id)
    if player_id is not None:
        await _owned_player(session, user, player_id)
    return await skill_ratings(
        session,
        user.id,
        year=year,
        game_id=game_id,
        group_id=group_id,
        kind=kind,
        player_id=player_id,
    )


@router.get("/players", response_model=PlayerList)
async def list_players(
    session: DbSession,
    user: CurrentUser,
    archived: Annotated[ArchivedFilter, Query()] = "exclude",
) -> PlayerList:
    """The user's players, "me" first then by name. The "me" player is created on first use."""
    await service.get_or_create_me(session, user)
    await session.commit()
    stmt = select(Player).where(Player.user_id == user.id)
    if archived == "exclude":
        stmt = stmt.where(Player.archived.is_(False))
    elif archived == "only":
        stmt = stmt.where(Player.archived.is_(True))
    players = (
        await session.scalars(
            stmt.order_by(Player.is_me.desc(), func.lower(Player.name), Player.id)
        )
    ).all()
    return PlayerList(items=await _player_outs(session, players))


@router.post("/players", response_model=PlayerOut, status_code=201)
async def create_player(body: PlayerCreate, session: DbSession, user: CurrentUser) -> PlayerOut:
    """Add a player; the name must be unique ignoring case (409 otherwise)."""
    try:
        player = await service.create_player(
            session, user.id, body.name, body.colour, group_id=body.group_id
        )
    except GamesError as exc:
        raise _http(exc) from exc
    await session.commit()
    return (await _player_outs(session, [player]))[0]


@router.patch("/players/{player_id}", response_model=PlayerOut)
async def update_player(
    player_id: int, body: PlayerUpdate, session: DbSession, user: CurrentUser
) -> PlayerOut:
    """Rename, recolour (``null`` clears) or archive a player. "Me" cannot be archived."""
    player = await _owned_player(session, user, player_id)
    fields = body.model_fields_set
    try:
        if "name" in fields and body.name is not None:
            await service.rename_player(session, user.id, player, body.name)
        if "archived" in fields and body.archived is not None:
            if body.archived and player.is_me:
                raise GamesError("me_player", "the 'me' player cannot be archived")
            player.archived = body.archived
    except GamesError as exc:
        raise _http(exc) from exc
    if "colour" in fields:
        player.colour = body.colour
    if "group_id" in fields:
        try:
            await service.set_player_group(session, user.id, player, body.group_id)
        except GamesError as exc:
            raise _http(exc) from exc
    await session.commit()
    return (await _player_outs(session, [player]))[0]


@router.delete("/players/{player_id}", status_code=204)
async def delete_player(player_id: int, session: DbSession, user: CurrentUser) -> Response:
    """Delete a player without results; otherwise 409 (archive instead). Never "me"."""
    try:
        await service.delete_player(session, user.id, player_id)
    except GamesError as exc:
        raise _http(exc) from exc
    await session.commit()
    return Response(status_code=204)


@router.post("/players/{player_id}/merge", response_model=PlayerMergeOut)
async def merge_player(
    player_id: int, body: PlayerMerge, session: DbSession, user: CurrentUser
) -> PlayerMergeOut:
    """Merge this player into another: results move over and this player is deleted.

    When a play holds both players, their two results become one on the target: winner if either
    won, the better rank, and the target's score and team (the source's fill gaps). "Me" can be
    the target, never the source.
    """
    try:
        into, moved, combined = await service.merge_players(
            session, user.id, player_id, body.into_id
        )
    except GamesError as exc:
        raise _http(exc) from exc
    await session.commit()
    return PlayerMergeOut(
        player=(await _player_outs(session, [into]))[0],
        moved_results=moved,
        combined_results=combined,
    )


# --- plays -------------------------------------------------------------------------------


# --- play groups -------------------------------------------------------------------------


async def _group_outs(session: AsyncSession, groups: Sequence[PlayGroup]) -> list[PlayGroupOut]:
    ids = [g.id for g in groups]
    counts: dict[int, int] = {}
    if ids:
        rows = await session.execute(
            select(Play.group_id, func.count())
            .where(Play.group_id.in_(ids))
            .group_by(Play.group_id)
        )
        counts = {gid: n for gid, n in rows if gid is not None}
    return [
        PlayGroupOut(
            id=g.id,
            name=g.name,
            colour=g.colour,
            archived=g.archived,
            created_at=g.created_at,
            play_count=counts.get(g.id, 0),
        )
        for g in groups
    ]


@router.get("/groups", response_model=PlayGroupList)
async def list_groups(
    session: DbSession,
    user: CurrentUser,
    archived: Annotated[ArchivedFilter, Query()] = "exclude",
) -> PlayGroupList:
    """The user's play groups by name. Archived groups are hidden unless asked for."""
    stmt = select(PlayGroup).where(PlayGroup.user_id == user.id)
    if archived == "exclude":
        stmt = stmt.where(PlayGroup.archived.is_(False))
    elif archived == "only":
        stmt = stmt.where(PlayGroup.archived.is_(True))
    groups = (await session.scalars(stmt.order_by(func.lower(PlayGroup.name), PlayGroup.id))).all()
    return PlayGroupList(items=await _group_outs(session, groups))


@router.post("/groups", response_model=PlayGroupOut, status_code=201)
async def create_group(
    body: PlayGroupCreate, session: DbSession, user: CurrentUser
) -> PlayGroupOut:
    """Add a play group; the name must be unique ignoring case (409 otherwise)."""
    try:
        group = await service.create_group(session, user.id, body.name, body.colour)
    except GamesError as exc:
        raise _http(exc) from exc
    await session.commit()
    return (await _group_outs(session, [group]))[0]


@router.patch("/groups/{group_id}", response_model=PlayGroupOut)
async def update_group(
    group_id: int, body: PlayGroupUpdate, session: DbSession, user: CurrentUser
) -> PlayGroupOut:
    """Rename, recolour (``null`` clears) or archive a group. Plays keep their group."""
    try:
        group = await service.owned_group(session, user.id, group_id)
        changes = {k: getattr(body, k) for k in body.model_fields_set}
        await service.update_group(session, user.id, group, changes)
    except GamesError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return (await _group_outs(session, [group]))[0]


@router.delete("/groups/{group_id}", status_code=204)
async def delete_group(group_id: int, session: DbSession, user: CurrentUser) -> Response:
    """Delete a group. Its plays are kept and become untagged."""
    try:
        await service.delete_group(session, user.id, group_id)
    except GamesError as exc:
        raise _http(exc) from exc
    await session.commit()
    return Response(status_code=204)


def _inputs(results: Sequence[PlayResultIn]) -> list[ResultInput]:
    return [
        ResultInput(r.player_id, score=r.score, rank=r.rank, is_winner=r.is_winner, team=r.team)
        for r in results
    ]


async def _play_outs(session: AsyncSession, plays: Sequence[Play]) -> list[PlayOut]:
    names = {}
    ids = {p.game_id for p in plays}
    if ids:
        names = {
            a: b
            for a, b in await session.execute(select(Game.id, Game.name).where(Game.id.in_(ids)))
        }
    group_ids = {p.group_id for p in plays if p.group_id is not None}
    group_names: dict[int, str] = {}
    if group_ids:
        group_names = {
            a: b
            for a, b in await session.execute(
                select(PlayGroup.id, PlayGroup.name).where(PlayGroup.id.in_(group_ids))
            )
        }
    out = []
    for p in plays:
        results = sorted(p.results, key=lambda r: (r.rank is None, r.rank or 0, r.id))
        out.append(
            PlayOut(
                id=p.id,
                game_id=p.game_id,
                game_name=names.get(p.game_id, ""),
                played_at=p.played_at,
                duration_minutes=p.duration_minutes,
                location=p.location,
                notes=p.notes,
                cooperative=p.cooperative,
                group_id=p.group_id,
                group_name=group_names.get(p.group_id) if p.group_id is not None else None,
                created_at=p.created_at,
                updated_at=p.updated_at,
                results=[
                    PlayResultOut(
                        player_id=r.player_id,
                        player_name=r.player.name,
                        score=r.score,
                        rank=r.rank,
                        is_winner=r.is_winner,
                        team=r.team,
                    )
                    for r in results
                ],
                winners=[
                    PlayWinnerOut(player_id=r.player_id, player_name=r.player.name)
                    for r in results
                    if r.is_winner
                ],
            )
        )
    return out


async def _play_page(
    session: AsyncSession, user: User, limit: int, offset: int, *conditions: ColumnElement[bool]
) -> PlayPage:
    where = [Play.user_id == user.id, *conditions]
    total = await session.scalar(select(func.count()).select_from(Play).where(*where)) or 0
    plays = (
        await session.scalars(
            select(Play)
            .where(*where)
            .options(selectinload(Play.results).selectinload(PlayResult.player))
            .order_by(Play.played_at.desc(), Play.id.desc())
            .limit(limit)
            .offset(offset)
        )
    ).all()
    return PlayPage(items=await _play_outs(session, plays), total=total, limit=limit, offset=offset)


@router.get("/plays", response_model=PlayPage)
async def list_plays(
    session: DbSession,
    user: CurrentUser,
    game_id: int | None = None,
    player_id: Annotated[int | None, Query(description="Plays this player took part in.")] = None,
    from_: Annotated[datetime | None, Query(alias="from", description="played_at >=")] = None,
    to: Annotated[datetime | None, Query(description="played_at <=")] = None,
    group_id: Annotated[
        int | None, Query(description="Plays of this play group (404 if not yours).")
    ] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PlayPage:
    """The user's plays, newest first."""
    conditions: list[ColumnElement[bool]] = []
    if game_id is not None:
        conditions.append(Play.game_id == game_id)
    if group_id is not None:
        await _owned_group(session, user, group_id)
        conditions.append(Play.group_id == group_id)
    if player_id is not None:
        conditions.append(
            Play.id.in_(select(PlayResult.play_id).where(PlayResult.player_id == player_id))
        )
    if from_ is not None:
        conditions.append(Play.played_at >= from_)
    if to is not None:
        conditions.append(Play.played_at <= to)
    return await _play_page(session, user, limit, offset, *conditions)


@router.post("/plays", response_model=PlayOut, status_code=201)
async def create_play(body: PlayCreate, session: DbSession, user: CurrentUser) -> PlayOut:
    """Log a play. Winners follow the rules in docs/games.md (explicit, rank, score; co-op)."""
    try:
        play = await service.create_play(
            session,
            user.id,
            body.game_id,
            body.played_at,
            _inputs(body.results),
            cooperative=body.cooperative,
            duration_minutes=body.duration_minutes,
            location=body.location,
            notes=body.notes,
            group_id=body.group_id,
            infer_group="group_id" not in body.model_fields_set,
        )
    except GamesError as exc:
        raise _http(exc) from exc
    # A new play is one game of activity, in the month it was played (not on edit or delete).
    await activity.record(session, user.id, ActivityCategory.GAME, 1, play.played_at)
    await session.commit()
    return await _one_play(session, user, play.id)


async def _one_play(session: AsyncSession, user: User, play_id: int) -> PlayOut:
    play = await service.load_play(session, user.id, play_id)
    if play is None:
        raise HTTPException(404, "play not found")
    return (await _play_outs(session, [play]))[0]


@router.get("/plays/{play_id}", response_model=PlayOut)
async def get_play(play_id: int, session: DbSession, user: CurrentUser) -> PlayOut:
    return await _one_play(session, user, play_id)


@router.patch("/plays/{play_id}", response_model=PlayOut)
async def update_play(
    play_id: int, body: PlayUpdate, session: DbSession, user: CurrentUser
) -> PlayOut:
    """Edit a play; ``results`` replaces the whole list and the winners are re-derived."""
    play = await service.load_play(session, user.id, play_id)
    if play is None:
        raise HTTPException(404, "play not found")
    changes = {k: getattr(body, k) for k in body.model_fields_set if k != "results"}
    try:
        await service.update_play(
            session,
            user.id,
            play,
            changes,
            _inputs(body.results) if body.results is not None else None,
        )
    except GamesError as exc:
        await session.rollback()
        raise _http(exc) from exc
    await session.commit()
    return await _one_play(session, user, play_id)


@router.delete("/plays/{play_id}", status_code=204)
async def delete_play(play_id: int, session: DbSession, user: CurrentUser) -> Response:
    play = await session.get(Play, play_id)
    if play is None or play.user_id != user.id:
        raise HTTPException(404, "play not found")
    await session.delete(play)
    await session.commit()
    return Response(status_code=204)


# --- one game ----------------------------------------------------------------------------


@router.get("/{game_id}", response_model=GameOut)
async def get_game(game_id: int, session: DbSession, user: CurrentUser) -> GameOut:
    return await _game_out(session, user, await _owned_game(session, user, game_id))


@router.patch("/{game_id}", response_model=GameOut)
async def update_game(
    game_id: int, body: GameUpdate, session: DbSession, user: CurrentUser
) -> GameOut:
    """Edit a game; omitted fields stay, ``null`` clears an optional field."""
    game = await _owned_game(session, user, game_id)
    for key in body.model_fields_set:
        setattr(game, key, getattr(body, key))
    if game.min_players and game.max_players and game.min_players > game.max_players:
        await session.rollback()
        raise HTTPException(422, "min_players cannot be greater than max_players")
    await session.commit()
    await session.refresh(game)
    return await _game_out(session, user, game)


async def _set_archived(session: AsyncSession, user: User, game_id: int, archived: bool) -> GameOut:
    game = await _owned_game(session, user, game_id)
    game.archived = archived
    await session.commit()
    await session.refresh(game)
    return await _game_out(session, user, game)


@router.post("/{game_id}/archive", response_model=GameOut)
async def archive_game(game_id: int, session: DbSession, user: CurrentUser) -> GameOut:
    return await _set_archived(session, user, game_id, True)


@router.post("/{game_id}/unarchive", response_model=GameOut)
async def unarchive_game(game_id: int, session: DbSession, user: CurrentUser) -> GameOut:
    return await _set_archived(session, user, game_id, False)


@router.delete("/{game_id}", status_code=204)
async def delete_game(game_id: int, session: DbSession, user: CurrentUser) -> Response:
    """Delete a game that has no plays; otherwise 409 (archive it instead)."""
    game = await _owned_game(session, user, game_id)
    plays = await session.scalar(
        select(func.count()).select_from(Play).where(Play.game_id == game.id)
    )
    if plays:
        raise HTTPException(409, "This game has plays; archive it instead of deleting it")
    await session.delete(game)
    await session.commit()
    return Response(status_code=204)


@router.get("/{game_id}/plays", response_model=PlayPage)
async def game_plays(
    game_id: int,
    session: DbSession,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> PlayPage:
    """Plays of one game, newest first."""
    await _owned_game(session, user, game_id)
    return await _play_page(session, user, limit, offset, Play.game_id == game_id)


@router.post("/{game_id}/refresh-bgg", response_model=GameOut)
async def refresh_from_bgg(
    game_id: int, session: DbSession, user: CurrentUser, bgg: Bgg
) -> GameOut:
    """Re-fetch a BGG game's details (name, year, image, players, time, weight, lists).

    Notes, the archived flag and plays are kept. 422 for manual games.
    """
    game = await _owned_game(session, user, game_id)
    if game.bgg_id is None:
        raise HTTPException(422, "Only games added from BoardGameGeek can be refreshed")
    try:
        details = await bgg.get(game.bgg_id)
    except ProviderError as exc:
        raise _provider_http(exc) from exc
    for key, value in _from_details(details).items():
        setattr(game, key, value)
    await session.commit()
    await session.refresh(game)
    return await _game_out(session, user, game)


@router.post("/{game_id}/refresh-steam", response_model=GameOut)
async def refresh_from_steam(
    game_id: int, request: Request, session: DbSession, user: CurrentUser
) -> GameOut:
    """Re-fetch a Steam game's details (name, year, header image, developers, categories).

    The kind, notes, the archived flag and plays are kept. 422 for games not from Steam.
    """
    game = await _owned_game(session, user, game_id)
    if game.steam_app_id is None:
        raise HTTPException(422, "Only games added from Steam can be refreshed from Steam")
    steam = await _steam_source(request, session, user)
    try:
        # A refresh asks the store again instead of answering from the six hour cache.
        with bypass_caches():
            details = await steam.app_details(game.steam_app_id)
    except ProviderError as exc:
        raise _steam_http(exc) from exc
    for key, value in _from_steam(details).items():
        setattr(game, key, value)
    await session.commit()
    await session.refresh(game)
    return await _game_out(session, user, game)
