"""Users and their personal tracking data."""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.sql import expression

from lumtracker.db import Base
from lumtracker.models.enums import ActivityCategory, LibraryStatus, ProgressSource
from lumtracker.models.media import Media, MediaUnit
from lumtracker.models.types import UTCDateTime, cascade_fk, str_enum, utcnow


class User(Base):
    """A LumTracker user.

    ``password_hash`` is NULL for users authenticated by a reverse proxy (they have no local
    password and cannot log in with one).
    """

    __tablename__ = "user"

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), unique=True)  # stored lowercase
    password_hash: Mapped[str | None] = mapped_column(String(256), default=None)
    is_admin: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=expression.false()
    )
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=expression.true())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_login_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)


class LibraryEntry(Base):
    """A user's relationship with one media item: status, score and progress."""

    __tablename__ = "library_entry"
    __table_args__ = (
        UniqueConstraint("user_id", "media_id", name="uq_library_entry_user_media"),
        CheckConstraint("score IS NULL OR (score >= 0 AND score <= 100)", name="score_range"),
        CheckConstraint("progress >= 0", name="progress_nonneg"),
        CheckConstraint("progress_volumes IS NULL OR progress_volumes >= 0", name="volumes_nonneg"),
        CheckConstraint("repeat_count >= 0", name="repeat_nonneg"),
        Index("ix_library_entry_user_status", "user_id", "status"),
        Index("ix_library_entry_media_id", "media_id"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"))
    status: Mapped[LibraryStatus] = mapped_column(
        str_enum(LibraryStatus), default=LibraryStatus.PLANNING
    )
    score: Mapped[int | None] = mapped_column(Integer, default=None)  # canonical 0-100 scale
    progress: Mapped[int] = mapped_column(Integer, default=0)  # episodes watched / chapters read
    progress_volumes: Mapped[int | None] = mapped_column(Integer, default=None)
    repeat_count: Mapped[int] = mapped_column(Integer, default=0)
    started_on: Mapped[date | None] = mapped_column(Date, default=None)
    completed_on: Mapped[date | None] = mapped_column(Date, default=None)
    notes: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    user: Mapped[User] = relationship()
    media: Mapped[Media] = relationship(lazy="joined")
    unit_progress: Mapped[list[UnitProgress]] = relationship(
        back_populates="entry", cascade="all, delete-orphan", passive_deletes=True, lazy="raise"
    )


class UnitProgress(Base):
    """Per-unit consumed marker; lets integrations (Jellyfin/Plex) sync individual units."""

    __tablename__ = "unit_progress"
    __table_args__ = (Index("ix_unit_progress_unit_id", "unit_id"),)

    entry_id: Mapped[int] = mapped_column(cascade_fk("library_entry.id"), primary_key=True)
    unit_id: Mapped[int] = mapped_column(cascade_fk("media_unit.id"), primary_key=True)
    completed_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    source: Mapped[ProgressSource] = mapped_column(
        str_enum(ProgressSource), default=ProgressSource.MANUAL
    )

    entry: Mapped[LibraryEntry] = relationship(back_populates="unit_progress")
    unit: Mapped[MediaUnit] = relationship()


class ActivityMonth(Base):
    """Consumption a user recorded in one UTC calendar month, per category (``docs/wrapped.md``).

    Counts only grow: a decrease (unmarking, lowering a counter, deleting a play) does not
    subtract. Rows are created on the first increase and updated by upsert.
    """

    __tablename__ = "activity_month"
    __table_args__ = (CheckConstraint("count >= 0", name="count_nonneg"),)

    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"), primary_key=True)
    month: Mapped[str] = mapped_column(String(7), primary_key=True)  # "YYYY-MM", UTC
    category: Mapped[ActivityCategory] = mapped_column(str_enum(ActivityCategory), primary_key=True)
    count: Mapped[int] = mapped_column(Integer, default=0)


class LibrarySeasonScore(Base):
    """A user's own rating of one season of a series, independent of the overall entry score."""

    __tablename__ = "library_season_score"
    __table_args__ = (
        UniqueConstraint("entry_id", "season_number", name="uq_library_season_score_entry_season"),
        CheckConstraint("score >= 0 AND score <= 100", name="season_score_range"),
        CheckConstraint("season_number >= 0", name="season_number_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    entry_id: Mapped[int] = mapped_column(cascade_fk("library_entry.id"))
    season_number: Mapped[int] = mapped_column(Integer)  # 0 = specials
    score: Mapped[int] = mapped_column(Integer)  # canonical 0-100 scale
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
