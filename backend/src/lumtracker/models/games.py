"""Board games: games, players, plays and per-player results (not ``Media``; see docs/games.md)."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import expression

from lumtracker.db import Base
from lumtracker.models.types import UTCDateTime, cascade_fk, utcnow


class Game(Base):
    """A game in one user's collection (own table, not ``Media``): board, video, web or other."""

    __tablename__ = "game"
    __table_args__ = (
        # NULL bgg_id (manual games) never collides: NULLs are distinct in a unique constraint.
        UniqueConstraint("user_id", "bgg_id", name="uq_game_user_bgg"),
        # Same rule for the Steam app id (issue #92); NULL (not from Steam) never collides.
        Index("uq_game_user_steam", "user_id", "steam_app_id", unique=True),
        Index("ix_game_user_name", "user_id", "name"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    name: Mapped[str] = mapped_column(String(256))
    year: Mapped[int | None] = mapped_column(Integer, default=None)
    image_url: Mapped[str | None] = mapped_column(String(1024), default=None)
    bgg_id: Mapped[int | None] = mapped_column(Integer, default=None)
    #: Steam app id of a game added from the Steam store (``source = steam``), see
    #: ``docs/providers/steam.md``. Unique per user.
    steam_app_id: Mapped[int | None] = mapped_column(Integer, default=None)
    min_players: Mapped[int | None] = mapped_column(Integer, default=None)
    max_players: Mapped[int | None] = mapped_column(Integer, default=None)
    playing_time_minutes: Mapped[int | None] = mapped_column(Integer, default=None)
    weight: Mapped[float | None] = mapped_column(Float, default=None)
    designers: Mapped[list[str]] = mapped_column(JSON, default=list)
    categories: Mapped[list[str]] = mapped_column(JSON, default=list)
    source: Mapped[str] = mapped_column(String(16), default="manual")  # 'bgg' | 'steam' | 'manual'
    #: 'board' | 'video' | 'web' | 'other' (no CHECK; the API validates it, see ``GameKind``).
    kind: Mapped[str] = mapped_column(String(16), default="board", server_default="board")
    notes: Mapped[str | None] = mapped_column(Text, default=None)
    archived: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=expression.false()
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class Player(Base):
    """A person who plays, by name. ``is_me`` marks the application user's own player."""

    __tablename__ = "player"
    __table_args__ = (
        # Case-insensitive unique name per user.
        Index("uq_player_user_name_ci", "user_id", text("lower(name)"), unique=True),
        # At most one 'me' player per user (partial unique index, works on SQLite and Postgres).
        Index(
            "uq_player_user_me",
            "user_id",
            unique=True,
            sqlite_where=text("is_me"),
            postgresql_where=text("is_me"),
        ),
        Index("ix_player_group_id", "group_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    name: Mapped[str] = mapped_column(String(128))
    colour: Mapped[str | None] = mapped_column(String(32), default=None)
    archived: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=expression.false()
    )
    is_me: Mapped[bool] = mapped_column(Boolean, default=False, server_default=expression.false())
    #: The player's one group tag (see ``docs/games.md``, Groups). Deleting the group clears it.
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("play_group.id", ondelete="SET NULL"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class PlayGroup(Base):
    """A named set of plays owned by one user, e.g. one friend group (see ``docs/games.md``).

    Players are shared across groups; a play belongs to at most one group. Deleting a group
    keeps its plays (``play.group_id`` becomes NULL). Names are unique per user ignoring case.
    """

    __tablename__ = "play_group"
    __table_args__ = (
        Index("uq_play_group_user_name_ci", "user_id", text("lower(name)"), unique=True),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    name: Mapped[str] = mapped_column(String(64))
    colour: Mapped[str | None] = mapped_column(String(32), default=None)
    archived: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=expression.false()
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)


class Play(Base):
    """One logged session of a game.

    Deleting a game that still has plays is refused (``RESTRICT``; archive it instead) so
    history is never lost by accident. Deleting a user removes everything. Deleting a play
    group only untags its plays (``SET NULL``).
    """

    __tablename__ = "play"
    __table_args__ = (
        Index("ix_play_user_game", "user_id", "game_id"),
        Index("ix_play_user_played_at", "user_id", "played_at"),
        Index("ix_play_user_group", "user_id", "group_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    game_id: Mapped[int] = mapped_column(ForeignKey("game.id", ondelete="RESTRICT"))
    played_at: Mapped[datetime] = mapped_column(UTCDateTime)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, default=None)
    location: Mapped[str | None] = mapped_column(String(256), default=None)
    notes: Mapped[str | None] = mapped_column(Text, default=None)
    cooperative: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=expression.false()
    )
    group_id: Mapped[int | None] = mapped_column(
        ForeignKey("play_group.id", ondelete="SET NULL"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    results: Mapped[list[PlayResult]] = relationship(
        back_populates="play", cascade="all, delete-orphan", passive_deletes=True, lazy="raise"
    )


class PlayResult(Base):
    """One player's outcome in a play. Deleting a play removes its results; a player with
    results cannot be deleted (``RESTRICT``; archive instead)."""

    __tablename__ = "play_result"
    __table_args__ = (
        UniqueConstraint("play_id", "player_id", name="uq_play_result_play_player"),
        CheckConstraint("rank IS NULL OR rank >= 1", name="rank_min"),
        Index("ix_play_result_player", "player_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    play_id: Mapped[int] = mapped_column(cascade_fk("play.id"))
    player_id: Mapped[int] = mapped_column(ForeignKey("player.id", ondelete="RESTRICT"))
    score: Mapped[float | None] = mapped_column(Float, default=None)
    rank: Mapped[int | None] = mapped_column(Integer, default=None)
    is_winner: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=expression.false()
    )
    team: Mapped[str | None] = mapped_column(String(64), default=None)

    play: Mapped[Play] = relationship(back_populates="results")
    player: Mapped[Player] = relationship()
