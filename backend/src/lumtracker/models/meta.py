"""Instance-level metadata."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from lumtracker.db import Base
from lumtracker.models.types import UTCDateTime, utcnow


class AppMeta(Base):
    """Key/value store for instance-level metadata (e.g. creation time)."""

    __tablename__ = "app_meta"

    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(1024))
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
