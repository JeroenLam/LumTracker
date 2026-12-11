"""Configured integration instances and their sync history."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import JSON, Boolean, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import expression

from lumtracker.db import Base
from lumtracker.models.types import UTCDateTime, cascade_fk, str_enum, utcnow


class SyncDirection(StrEnum):
    """Which way an instance synchronises."""

    IN = "in"  # remote -> LumTracker
    OUT = "out"  # LumTracker -> remote
    BOTH = "both"


class ConflictPolicy(StrEnum):
    """Who wins when LumTracker and the remote disagree about the same item."""

    LUMTRACKER_WINS = "lumtracker_wins"
    REMOTE_WINS = "remote_wins"
    NEWEST_WINS = "newest_wins"


class IntegrationInstance(Base):
    """One configured connection to an external system (for example one Sonarr server).

    ``config`` holds the connector's settings as validated by its config model; every field
    marked secret is stored as an encrypted token (never plaintext). ``state`` is private,
    non-secret bookkeeping the connector may keep between runs (cursors, last-seen ids).
    The ``last_*`` and counter columns mirror :class:`~lumtracker.models.scheduler.JobState`.
    """

    __tablename__ = "integration_instance"
    __table_args__ = (Index("ix_integration_instance_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    integration_id: Mapped[str] = mapped_column(String(64))
    name: Mapped[str] = mapped_column(String(100))
    #: Whose library this instance reads and writes.
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    #: Off unless switched on explicitly: a row never starts syncing by accident.
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=expression.false())
    config: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")
    state: Mapped[dict[str, Any]] = mapped_column(JSON, default=dict, server_default="{}")
    #: The least destructive defaults: pull only, and never overwrite LumTracker data.
    direction: Mapped[SyncDirection] = mapped_column(
        str_enum(SyncDirection), default=SyncDirection.IN, server_default=SyncDirection.IN.value
    )
    conflict_policy: Mapped[ConflictPolicy] = mapped_column(
        str_enum(ConflictPolicy),
        default=ConflictPolicy.LUMTRACKER_WINS,
        server_default=ConflictPolicy.LUMTRACKER_WINS.value,
    )
    #: Minutes between automatic runs; NULL means manual (and webhook) runs only.
    interval_minutes: Mapped[int | None] = mapped_column(Integer, default=None)
    #: SHA-256 of the webhook secret; NULL means the webhook is disabled.
    webhook_secret_hash: Mapped[str | None] = mapped_column(String(64), default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    last_started_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    last_finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    #: ``running``, ``success``, ``partial``, ``failed`` (NULL: never ran).
    last_status: Mapped[str | None] = mapped_column(String(16), default=None)
    last_error: Mapped[str | None] = mapped_column(Text, default=None)
    last_summary: Mapped[str | None] = mapped_column(String(512), default=None)
    run_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    success_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failure_count: Mapped[int] = mapped_column(Integer, default=0, server_default="0")


class SyncLog(Base):
    """One run of an instance (scheduled, manual or webhook), kept for the settings UI."""

    __tablename__ = "sync_log"
    __table_args__ = (Index("ix_sync_log_instance_id_started_at", "instance_id", "started_at"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    instance_id: Mapped[int] = mapped_column(cascade_fk("integration_instance.id"))
    #: ``manual``, ``schedule`` or ``webhook``.
    trigger: Mapped[str] = mapped_column(String(16))
    #: What actually ran: ``in``, ``out``, ``both`` or ``webhook``.
    direction: Mapped[str] = mapped_column(String(16))
    started_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    finished_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    #: ``running``, ``success``, ``partial`` (some items failed), ``failed``.
    status: Mapped[str] = mapped_column(String(16))
    created: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    updated: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    skipped: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    conflicts: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    failed: Mapped[int] = mapped_column(Integer, default=0, server_default="0")
    summary: Mapped[str | None] = mapped_column(String(512), default=None)
    #: Whole-run failure text (trimmed, secrets redacted).
    error: Mapped[str | None] = mapped_column(Text, default=None)
    #: Per-item failures: ``[{"item": ..., "message": ...}]`` (capped, redacted).
    item_errors: Mapped[list[dict[str, str]]] = mapped_column(
        JSON, default=list, server_default="[]"
    )
