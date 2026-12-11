"""Authentication state: browser sessions and API keys.

Both store only a SHA-256 digest of the secret token, never the token itself. The tokens
are long random values, so a fast hash is appropriate (unlike passwords).
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column

from lumtracker.db import Base
from lumtracker.models.types import UTCDateTime, cascade_fk, utcnow


class AuthSession(Base):
    """A browser login session (identified by a cookie)."""

    __tablename__ = "auth_session"
    __table_args__ = (Index("ix_auth_session_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime)
    user_agent: Mapped[str | None] = mapped_column(String(256), default=None)


class ApiKey(Base):
    """A long-lived credential for scripts and integrations."""

    __tablename__ = "api_key"
    __table_args__ = (Index("ix_api_key_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    name: Mapped[str] = mapped_column(String(64))
    #: First characters of the token, shown in the UI to tell keys apart.
    prefix: Mapped[str] = mapped_column(String(16))
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    last_used_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    expires_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    revoked_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)


class CalendarFeedToken(Base):
    """The one token that grants read-only access to a user's iCalendar feed.

    At most one row per user (rotating replaces it, revoking deletes it). Only the SHA-256
    digest is stored; the plaintext is shown once, when it is created.
    """

    __tablename__ = "calendar_feed_token"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"), unique=True)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
