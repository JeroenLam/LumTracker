"""Per-user settings stored as key/value pairs."""

from __future__ import annotations

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column

from lumtracker.db import Base
from lumtracker.models.types import cascade_fk


class UserPreference(Base):
    """One setting of one user (``title_language``, ...).

    Only explicit choices are stored; a missing row means "the default", so a new setting
    needs no data migration and existing users get its default automatically. Keys and
    values are plain strings validated by the API layer (no CHECK constraint, so adding a
    setting or a value never needs a schema change).
    """

    __tablename__ = "user_preference"

    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"), primary_key=True)
    key: Mapped[str] = mapped_column(String(64), primary_key=True)
    value: Mapped[str] = mapped_column(String(256))
