"""``GET`` / ``PATCH /api/me/preferences``."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import User
from lumtracker.preferences import service
from lumtracker.titles import TitleLanguage

router = APIRouter(prefix="/api/me", tags=["preferences"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class PreferencesOut(BaseModel):
    """The signed-in user's settings."""

    #: Which title of a work is shown: ``english`` (default; falls back to romaji, then the
    #: stored title), ``romaji``, ``native`` or ``default`` (the provider's own main title).
    title_language: TitleLanguage


class PreferencesPatch(BaseModel):
    """Fields to change; omitted fields keep their value. Unknown values are rejected (422)."""

    title_language: TitleLanguage | None = Field(default=None)


@router.get("/preferences", response_model=PreferencesOut)
async def get_preferences(session: DbSession, user: CurrentUser) -> PreferencesOut:
    """The caller's preferences (defaults for anything never set)."""
    return PreferencesOut(title_language=await service.get_title_language(session, user.id))


@router.patch("/preferences", response_model=PreferencesOut)
async def patch_preferences(
    body: PreferencesPatch, session: DbSession, user: CurrentUser
) -> PreferencesOut:
    """Change the caller's preferences; only the fields sent are touched."""
    if body.title_language is not None:
        await service.set_title_language(session, user.id, body.title_language)
        await session.commit()
    return PreferencesOut(title_language=await service.get_title_language(session, user.id))
