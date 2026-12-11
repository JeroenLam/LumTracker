"""Dependency that resolves the signed-in user's title language once per request."""

from __future__ import annotations

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import User
from lumtracker.preferences.service import get_title_language
from lumtracker.titles import TitleLanguage


async def _title_language(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
) -> TitleLanguage:
    return await get_title_language(session, user.id)


#: Annotate a route parameter with this to receive the caller's title language.
TitlePreference = Annotated[TitleLanguage, Depends(_title_language)]
