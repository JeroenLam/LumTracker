"""``GET /api/modules``: the registry plus whether each module is enabled for the caller."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import User
from lumtracker.modules.registry import MODULES
from lumtracker.preferences import service

router = APIRouter(prefix="/api/modules", tags=["modules"])


class ModuleOut(BaseModel):
    """A module as the API shows it."""

    id: str
    label: str
    #: ``MediaType`` values the module owns (empty for Games, which is not Media).
    media_types: list[str]
    #: ``false`` when the caller hid the module in their preferences (the default is enabled).
    enabled: bool


@router.get("", response_model=list[ModuleOut])
async def list_modules(
    session: Annotated[AsyncSession, Depends(get_session)],
    user: Annotated[User, Depends(current_user)],
) -> list[ModuleOut]:
    """Every module in display order, with the caller's enabled flag."""
    hidden = set(await service.get_hidden_modules(session, user.id))
    return [
        ModuleOut(
            id=m.id.value,
            label=m.label,
            media_types=list(m.media_types),
            enabled=m.id.value not in hidden,
        )
        for m in MODULES
    ]
