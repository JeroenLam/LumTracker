"""Automation rules: what to do when a new episode/chapter of a tracked item appears."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, Index, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import expression

from lumtracker.db import Base
from lumtracker.models.types import UTCDateTime, cascade_fk, utcnow


class AutomationRule(Base):
    """One user's rule for ``NewUnitAvailable`` events.

    ``media_id`` NULL means "every item I am watching" (library status ``current`` or
    ``repeating``); otherwise the rule covers that one item for as long as it is in the
    user's library. The actions are plain flags. A rule is **off** until switched on.
    """

    __tablename__ = "automation_rule"
    __table_args__ = (Index("ix_automation_rule_user_id", "user_id"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"))
    media_id: Mapped[int | None] = mapped_column(cascade_fk("media.id"), default=None)
    name: Mapped[str] = mapped_column(String(100))
    enabled: Mapped[bool] = mapped_column(Boolean, default=False, server_default=expression.false())
    #: Action: send a notification (to channels marked ``rules_only``).
    notify: Mapped[bool] = mapped_column(Boolean, default=False, server_default=expression.false())
    #: Action: ask the user's Sonarr/Radarr instances to search for the new unit(s).
    search: Mapped[bool] = mapped_column(Boolean, default=False, server_default=expression.false())
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)


class AutomationRun(Base):
    """Ledger of executed actions; its unique key is what makes an action run exactly once.

    A row is inserted (claimed) *before* the action runs, so a repeated or concurrent event
    for the same unit finds it and does nothing, and a failed action is not retried
    (``status`` ``failed`` plus ``error``; at most once, never twice).
    """

    __tablename__ = "automation_run"
    __table_args__ = (
        UniqueConstraint("rule_id", "unit_id", "action", name="uq_automation_run_once"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    rule_id: Mapped[int] = mapped_column(cascade_fk("automation_rule.id"))
    unit_id: Mapped[int] = mapped_column(cascade_fk("media_unit.id"))
    #: ``notify`` or ``search``.
    action: Mapped[str] = mapped_column(String(16))
    #: ``running`` (claimed), ``ok``, ``skipped`` or ``failed``.
    status: Mapped[str] = mapped_column(String(16), default="running")
    detail: Mapped[str | None] = mapped_column(Text, default=None)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
