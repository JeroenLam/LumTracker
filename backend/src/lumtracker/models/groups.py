"""User-defined library groups: an ordered, labelled set of a user's library entries."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import ForeignKey, Index, Integer, String, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lumtracker.db import Base
from lumtracker.models.types import UTCDateTime, cascade_fk, utcnow


class LibraryGroup(Base):
    """A named group of library entries shown as one series (see ``docs/groups.md``)."""

    __tablename__ = "library_group"
    __table_args__ = (Index("ix_library_group_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    name: Mapped[str] = mapped_column(String(200))
    #: Media whose cover represents the group; ``None`` means the first member's cover.
    #: Always the media of a member (cleared when that member leaves the group).
    cover_media_id: Mapped[int | None] = mapped_column(
        ForeignKey("media.id", ondelete="SET NULL"), default=None
    )
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)

    members: Mapped[list[LibraryGroupMember]] = relationship(
        back_populates="group",
        order_by="LibraryGroupMember.position, LibraryGroupMember.entry_id",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="selectin",
    )


class LibraryGroupMember(Base):
    """One entry of a group. An entry belongs to at most one group (``entry_id`` is unique)."""

    __tablename__ = "library_group_member"
    __table_args__ = (UniqueConstraint("entry_id", name="uq_library_group_member_entry"),)

    group_id: Mapped[int] = mapped_column(cascade_fk("library_group.id"), primary_key=True)
    entry_id: Mapped[int] = mapped_column(cascade_fk("library_entry.id"), primary_key=True)
    position: Mapped[int] = mapped_column(Integer, default=0)
    #: Free text such as "Season 2", "Movie" or "OVA".
    label: Mapped[str | None] = mapped_column(String(100), default=None)

    group: Mapped[LibraryGroup] = relationship(back_populates="members")
