"""Response models for ``GET /api/wrapped``."""

from __future__ import annotations

from pydantic import BaseModel, Field

from lumtracker.models import ActivityCategory


class CategoryWrappedOut(BaseModel):
    """One category over the year."""

    category: ActivityCategory
    total: int
    #: Twelve counts, January first (zeros included).
    months: list[int] = Field(min_length=12, max_length=12)
    #: The busiest month (1-12; the earliest on a tie), or null when the total is 0.
    busiest_month: int | None


class WrappedOut(BaseModel):
    """The Wrapped summary of one year."""

    year: int
    #: Years with any activity, newest first.
    years: list[int]
    categories: list[CategoryWrappedOut]
