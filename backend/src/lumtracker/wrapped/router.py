"""HTTP API: the yearly Wrapped summary (``GET /api/wrapped``); see ``docs/wrapped.md``."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import User
from lumtracker.models.types import utcnow
from lumtracker.wrapped import service
from lumtracker.wrapped.schemas import CategoryWrappedOut, WrappedOut

router = APIRouter(prefix="/api", tags=["wrapped"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


@router.get("/wrapped", response_model=WrappedOut)
async def wrapped(
    session: DbSession,
    user: CurrentUser,
    year: Annotated[int | None, Query(ge=1970, le=9999)] = None,
) -> WrappedOut:
    """The user's activity in ``year`` (default: the current UTC year), per category."""
    summary = await service.wrapped_year(
        session, user.id, year if year is not None else utcnow().year
    )
    return WrappedOut(
        year=summary.year,
        years=summary.years,
        categories=[
            CategoryWrappedOut(
                category=c.category,
                total=c.total,
                months=c.months,
                busiest_month=c.busiest_month,
            )
            for c in summary.categories
        ],
    )
