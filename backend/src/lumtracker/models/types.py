"""Custom column types shared by the models."""

from __future__ import annotations

from datetime import UTC, datetime
from enum import StrEnum
from typing import Any

from sqlalchemy import DateTime, Dialect, Enum, ForeignKey, TypeDecorator


class UTCDateTime(TypeDecorator[datetime]):
    """Timezone-aware UTC datetimes, even on SQLite (which drops tzinfo).

    Naive values are rejected on write rather than silently guessed at; values read
    back are always aware and in UTC.
    """

    impl = DateTime(timezone=True)
    cache_ok = True

    def process_bind_param(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Normalise to UTC before storing."""
        if value is None:
            return None
        if value.tzinfo is None:
            raise ValueError("naive datetime is not allowed; use a timezone-aware value")
        return value.astimezone(UTC)

    def process_result_value(self, value: datetime | None, dialect: Dialect) -> datetime | None:
        """Re-attach UTC on the way out."""
        if value is None:
            return None
        return value.replace(tzinfo=UTC) if value.tzinfo is None else value.astimezone(UTC)


def utcnow() -> datetime:
    """Timezone-aware current UTC time."""
    return datetime.now(UTC)


def str_enum(enum_cls: type[StrEnum], length: int = 32, **kw: Any) -> Enum:
    """Column type storing a ``StrEnum`` as plain VARCHAR *without* a CHECK constraint.

    Deliberate: adding a new member (e.g. ``MediaType.MOVIE``) must never need a schema
    migration. Validity is enforced by the ORM / API layer instead.
    """
    return Enum(
        enum_cls,
        native_enum=False,
        create_constraint=False,
        length=length,
        values_callable=lambda e: [m.value for m in e],
        **kw,
    )


def cascade_fk(target: str) -> ForeignKey:
    """Foreign key to ``target`` (``"table.column"``) with ``ON DELETE CASCADE``.

    The database does the cascading (``PRAGMA foreign_keys=ON``), so deleting a parent
    row cleans up its children without loading them into the session.
    """
    return ForeignKey(target, ondelete="CASCADE")
