"""``GET`` / ``PATCH /api/me/preferences``."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.auth.deps import current_user
from lumtracker.db import get_session
from lumtracker.models import User
from lumtracker.modules.registry import parse_module
from lumtracker.preferences import service
from lumtracker.preferences.service import UiMode
from lumtracker.titles import TitleLanguage
from lumtracker.watch.regions import normalize_region

router = APIRouter(prefix="/api/me", tags=["preferences"])

DbSession = Annotated[AsyncSession, Depends(get_session)]
CurrentUser = Annotated[User, Depends(current_user)]


class PreferencesOut(BaseModel):
    """The signed-in user's settings."""

    #: Which title of a work is shown: ``english`` (default; falls back to romaji, then the
    #: stored title), ``romaji``, ``native`` or ``default`` (the provider's own main title).
    title_language: TitleLanguage
    #: Country (ISO 3166-1 alpha-2, uppercase) "where to watch" is shown for; ``null`` until
    #: the user picks one.
    watch_region: str | None = None
    #: Frontend layout: ``auto`` (by viewport and input type), ``mobile`` or ``desktop``.
    ui_mode: UiMode = UiMode.AUTO
    #: Module ids (``watch``, ``read``, ``games``) the user hid; empty means all enabled.
    hidden_modules: list[str] = Field(default_factory=list)


class PreferencesPatch(BaseModel):
    """Fields to change; omitted fields keep their value. Unknown values are rejected (422)."""

    title_language: TitleLanguage | None = Field(default=None)
    #: A known region code (any case); ``null`` clears the choice, omit to keep it.
    watch_region: str | None = Field(default=None)
    ui_mode: UiMode | None = Field(default=None)
    #: Replaces the hidden set; unknown module ids are rejected (422). Omit to keep it.
    hidden_modules: list[str] | None = Field(default=None)

    @field_validator("hidden_modules")
    @classmethod
    def _known_modules(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        try:
            return [parse_module(v).value for v in value]
        except HTTPException as exc:
            raise ValueError(exc.detail) from None

    @field_validator("watch_region")
    @classmethod
    def _known_region(cls, value: str | None) -> str | None:
        if value is None:
            return None
        region = normalize_region(value)
        if region is None:
            raise ValueError("unknown region; use an ISO 3166-1 alpha-2 code such as US")
        return region


async def _out(session: AsyncSession, user: User) -> PreferencesOut:
    return PreferencesOut(
        title_language=await service.get_title_language(session, user.id),
        watch_region=await service.get_watch_region(session, user.id),
        ui_mode=await service.get_ui_mode(session, user.id),
        hidden_modules=await service.get_hidden_modules(session, user.id),
    )


@router.get("/preferences", response_model=PreferencesOut)
async def get_preferences(session: DbSession, user: CurrentUser) -> PreferencesOut:
    """The caller's preferences (defaults for anything never set)."""
    return await _out(session, user)


@router.patch("/preferences", response_model=PreferencesOut)
async def patch_preferences(
    body: PreferencesPatch, session: DbSession, user: CurrentUser
) -> PreferencesOut:
    """Change the caller's preferences; only the fields sent are touched."""
    if body.title_language is not None:
        await service.set_title_language(session, user.id, body.title_language)
    if "watch_region" in body.model_fields_set:
        await service.set_watch_region(session, user.id, body.watch_region)
    if body.ui_mode is not None:
        await service.set_ui_mode(session, user.id, body.ui_mode)
    if body.hidden_modules is not None:
        await service.set_hidden_modules(session, user.id, body.hidden_modules)
    await session.commit()
    return await _out(session, user)
