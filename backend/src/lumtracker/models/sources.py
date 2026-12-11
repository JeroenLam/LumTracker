"""Per-user metadata source preferences."""

from __future__ import annotations

from sqlalchemy import Boolean, String
from sqlalchemy.orm import Mapped, mapped_column

from lumtracker.db import Base
from lumtracker.models.types import cascade_fk


class UserProviderPreference(Base):
    """One user's explicit on/off choice for one metadata provider.

    Only explicit choices are stored: no row means "enabled" (the default), so new
    providers are on for everyone until a user turns them off.
    """

    __tablename__ = "user_provider_preference"

    user_id: Mapped[int] = mapped_column(cascade_fk("user.id"), primary_key=True)
    provider: Mapped[str] = mapped_column(String(64), primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean)
