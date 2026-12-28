"""Games data model: constraints, isolation, migration drift and the play rules (issue #78)."""

from __future__ import annotations

from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.db import create_engine, create_session_factory, run_migrations
from lumtracker.games.service import (
    GamesError,
    ResultInput,
    create_play,
    create_player,
    delete_player,
    get_or_create_me,
    resolve_results,
    validate_play,
    winners_of,
)
from lumtracker.models import Game, Play, Player, PlayResult, User

NOW = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)


@pytest.fixture
async def session(tmp_path: Path) -> AsyncIterator[AsyncSession]:
    url = f"sqlite+aiosqlite:///{tmp_path / 'games.db'}"
    await run_migrations(url)
    engine = create_engine(url)
    try:
        async with create_session_factory(engine)() as s:
            yield s
    finally:
        await engine.dispose()


async def make_user(session: AsyncSession, name: str) -> User:
    user = User(username=name)
    session.add(user)
    await session.flush()
    return user


async def make_game(session: AsyncSession, user: User, name: str = "Azul", **kw: object) -> Game:
    game = Game(user_id=user.id, name=name, **kw)
    session.add(game)
    await session.flush()
    return game


def R(pid: int, **kw: object) -> ResultInput:
    return ResultInput(pid, **kw)  # type: ignore[arg-type]


# --- rules -------------------------------------------------------------------------------------


def test_play_needs_a_result() -> None:
    with pytest.raises(GamesError) as e:
        validate_play([], cooperative=False)
    assert e.value.code == "no_results"


def test_duplicate_player_rejected() -> None:
    with pytest.raises(GamesError) as e:
        validate_play([R(1), R(1)], cooperative=False)
    assert e.value.code == "duplicate_player"


def test_invalid_rank_and_score() -> None:
    with pytest.raises(GamesError) as e:
        validate_play([R(1, rank=0)], cooperative=False)
    assert e.value.code == "invalid_rank"
    with pytest.raises(GamesError) as e:
        validate_play([R(1, score=float("nan"))], cooperative=False)
    assert e.value.code == "invalid_score"


def test_highest_score_wins_and_ties_both_win() -> None:
    out = resolve_results([R(1, score=10), R(2, score=7)], cooperative=False)
    assert winners_of(out) == [1]
    out = resolve_results([R(1, score=10), R(2, score=10), R(3, score=1)], cooperative=False)
    assert winners_of(out) == [1, 2]


def test_rank_beats_score_and_ties_share_rank_one() -> None:
    out = resolve_results([R(1, score=1, rank=2), R(2, score=9, rank=1)], cooperative=False)
    assert winners_of(out) == [2]
    out = resolve_results([R(1, rank=1), R(2, rank=1), R(3, rank=3)], cooperative=False)
    assert winners_of(out) == [1, 2]


def test_score_only_play_gets_ranks_from_scores() -> None:
    out = resolve_results([R(1, score=10), R(2, score=7), R(3, score=7)], cooperative=False)
    assert [r.rank for r in out] == [1, 2, 2]
    assert [r.score for r in out] == [10, 7, 7]
    assert winners_of(out) == [1]


def test_score_ties_share_rank_by_competition_ranking() -> None:
    out = resolve_results([R(1, score=9), R(2, score=9), R(3, score=4)], cooperative=False)
    assert [r.rank for r in out] == [1, 1, 3]
    assert winners_of(out) == [1, 2]


def test_partial_scores_derive_no_rank() -> None:
    out = resolve_results([R(1, score=3), R(2, score=8), R(3)], cooperative=False)
    assert [r.rank for r in out] == [None, None, None]
    assert winners_of(out) == [2]


def test_explicit_rank_or_winner_is_not_rederived() -> None:
    out = resolve_results([R(1, score=10, rank=2), R(2, score=1)], cooperative=False)
    assert [r.rank for r in out] == [2, None]
    out = resolve_results([R(1, score=10, is_winner=False), R(2, score=1)], cooperative=False)
    assert [r.rank for r in out] == [None, None]
    assert winners_of(out) == []


def test_explicit_winner_wins_out() -> None:
    out = resolve_results([R(1, score=10), R(2, score=1, is_winner=True)], cooperative=False)
    assert winners_of(out) == [2]
    out = resolve_results([R(1, is_winner=False), R(2, is_winner=False)], cooperative=False)
    assert winners_of(out) == []


def test_no_information_means_no_winner() -> None:
    assert winners_of(resolve_results([R(1), R(2)], cooperative=False)) == []


def test_cooperative_shared_outcome() -> None:
    won = resolve_results([R(1, is_winner=True), R(2)], cooperative=True)
    assert winners_of(won) == [1, 2]
    lost = resolve_results([R(1, is_winner=False), R(2, score=3)], cooperative=True)
    assert winners_of(lost) == []


def test_cooperative_rules() -> None:
    with pytest.raises(GamesError) as e:
        validate_play([R(1), R(2)], cooperative=True)
    assert e.value.code == "outcome_required"
    with pytest.raises(GamesError) as e:
        validate_play([R(1, is_winner=True), R(2, is_winner=False)], cooperative=True)
    assert e.value.code == "mixed_outcome"
    with pytest.raises(GamesError) as e:
        validate_play([R(1, is_winner=True, rank=1)], cooperative=True)
    assert e.value.code == "rank_not_allowed"


# --- service and persistence ---------------------------------------------------------------------


async def test_get_or_create_me_is_lazy_and_idempotent(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    me = await get_or_create_me(session, user)
    assert me.name == "alice" and me.is_me
    assert (await get_or_create_me(session, user)).id == me.id
    other = await make_user(session, "bob")
    assert (await get_or_create_me(session, other)).id != me.id


async def test_me_cannot_be_deleted_and_in_use_players_are_kept(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    me = await get_or_create_me(session, user)
    with pytest.raises(GamesError) as e:
        await delete_player(session, user.id, me.id)
    assert e.value.code == "me_player"
    friend = await create_player(session, user.id, "Sam")
    game = await make_game(session, user)
    await create_play(session, user.id, game.id, NOW, [R(me.id, score=3), R(friend.id, score=2)])
    with pytest.raises(GamesError) as e:
        await delete_player(session, user.id, friend.id)
    assert e.value.code == "player_in_use"
    spare = await create_player(session, user.id, "Spare")
    await delete_player(session, user.id, spare.id)
    with pytest.raises(GamesError) as e:
        await delete_player(session, user.id, spare.id)
    assert e.value.code == "not_found"


async def test_create_player_names_unique_ignoring_case(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    await create_player(session, user.id, "Sam")
    with pytest.raises(GamesError) as e:
        await create_player(session, user.id, " sam ")
    assert e.value.code == "duplicate_name"
    with pytest.raises(GamesError):
        await create_player(session, user.id, "  ")
    other = await make_user(session, "bob")
    await create_player(session, other.id, "sam")  # another user may reuse the name


async def test_create_play_stores_resolved_winners(session: AsyncSession) -> None:
    user = await make_user(session, "alice")
    a = await create_player(session, user.id, "A")
    b = await create_player(session, user.id, "B")
    game = await make_game(session, user)
    play = await create_play(
        session, user.id, game.id, NOW, [R(a.id, score=5), R(b.id, score=5)], location="home"
    )
    await session.commit()
    rows = (await session.scalars(select(PlayResult).where(PlayResult.play_id == play.id))).all()
    assert sorted(winners_of(rows)) == sorted([a.id, b.id])


async def test_create_play_isolation(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    game = await make_game(session, alice)
    mine = await create_player(session, alice.id, "A")
    theirs = await create_player(session, bob.id, "B")
    with pytest.raises(GamesError) as e:
        await create_play(session, bob.id, game.id, NOW, [R(theirs.id)])
    assert e.value.code == "game_not_found"
    with pytest.raises(GamesError) as e:
        await create_play(session, alice.id, game.id, NOW, [R(theirs.id)])
    assert e.value.code == "player_not_found"
    await create_play(session, alice.id, game.id, NOW, [R(mine.id)])
    await session.commit()
    assert (await session.scalars(select(Play).where(Play.user_id == bob.id))).all() == []


# --- constraints ---------------------------------------------------------------------------------


async def test_bgg_id_unique_per_user_only_when_set(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    await make_game(session, alice, "A", bgg_id=1)
    await make_game(session, bob, "A", bgg_id=1)  # another user: fine
    await make_game(session, alice, "M1")
    await make_game(session, alice, "M2")  # several manual games without an id: fine
    with pytest.raises(IntegrityError):
        await make_game(session, alice, "Dup", bgg_id=1)


async def test_one_me_player_per_user(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    bob = await make_user(session, "bob")
    session.add_all(
        [
            Player(user_id=alice.id, name="a", is_me=True),
            Player(user_id=bob.id, name="b", is_me=True),
        ]
    )
    session.add_all([Player(user_id=alice.id, name="x"), Player(user_id=alice.id, name="y")])
    await session.flush()
    session.add(Player(user_id=alice.id, name="again", is_me=True))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_player_name_unique_case_insensitive_in_db(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    session.add_all([Player(user_id=alice.id, name="Sam"), Player(user_id=alice.id, name="sAM")])
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_result_unique_and_rank_check(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    p = await create_player(session, alice.id, "P")
    game = await make_game(session, alice)
    play = Play(user_id=alice.id, game_id=game.id, played_at=NOW)
    session.add(play)
    await session.flush()
    session.add(PlayResult(play_id=play.id, player_id=p.id))
    await session.flush()
    session.add(PlayResult(play_id=play.id, player_id=p.id))
    with pytest.raises(IntegrityError):
        await session.flush()
    await session.rollback()
    alice = await make_user(session, "carol")
    q = await create_player(session, alice.id, "Q")
    game = await make_game(session, alice)
    play = Play(user_id=alice.id, game_id=game.id, played_at=NOW)
    session.add(play)
    await session.flush()
    session.add(PlayResult(play_id=play.id, player_id=q.id, rank=0))
    with pytest.raises(IntegrityError):
        await session.flush()


async def test_cascade_and_restrict(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    p = await create_player(session, alice.id, "P")
    game = await make_game(session, alice)
    play = await create_play(session, alice.id, game.id, NOW, [R(p.id, score=1)])
    game_id, player_id, play_id = game.id, p.id, play.id
    await session.commit()
    # a game with plays and a player with results are restricted
    with pytest.raises(IntegrityError):
        await session.execute(delete(Game).where(Game.id == game_id))
    await session.rollback()
    with pytest.raises(IntegrityError):
        await session.execute(delete(Player).where(Player.id == player_id))
    await session.rollback()
    # deleting a play removes its results
    await session.execute(delete(Play).where(Play.id == play_id))
    assert (await session.scalars(select(PlayResult))).all() == []
    await session.commit()


async def test_deleting_a_user_removes_everything(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    p = await create_player(session, alice.id, "P")
    game = await make_game(session, alice)
    await create_play(session, alice.id, game.id, NOW, [R(p.id)])
    user_id = alice.id
    await session.commit()
    await session.execute(delete(User).where(User.id == user_id))
    await session.commit()
    for table in ("game", "player", "play", "play_result"):
        assert (await session.execute(text(f"select count(*) from {table}"))).scalar() == 0


async def test_json_lists_roundtrip(session: AsyncSession) -> None:
    alice = await make_user(session, "alice")
    game = await make_game(session, alice, designers=["Michael Kiesling"], categories=["Abstract"])
    game_id = game.id
    await session.commit()
    session.expire_all()
    got = await session.get(Game, game_id)
    assert got is not None
    assert (
        got.designers == ["Michael Kiesling"] and got.source == "manual" and got.archived is False
    )
