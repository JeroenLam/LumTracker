"""Reading and writing per-user preferences, and localising titles for a user."""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import Media, MediaTitle, UserPreference
from lumtracker.modules.registry import MODULES
from lumtracker.titles import DEFAULT_TITLE_LANGUAGE, TitleLanguage, display_title
from lumtracker.watch.regions import REGIONS

TITLE_LANGUAGE_KEY = "title_language"
WATCH_REGION_KEY = "watch_region"
UI_MODE_KEY = "ui_mode"
HIDDEN_MODULES_KEY = "hidden_modules"
_CHUNK = 500


class UiMode(StrEnum):
    """Which frontend layout is used: pick by device (``auto``) or force one."""

    AUTO = "auto"
    MOBILE = "mobile"
    DESKTOP = "desktop"


DEFAULT_UI_MODE = UiMode.AUTO


async def get_title_language(session: AsyncSession, user_id: int) -> TitleLanguage:
    """The user's title language; the default when never set or the stored value is stale."""
    value = await session.scalar(
        select(UserPreference.value).where(
            UserPreference.user_id == user_id, UserPreference.key == TITLE_LANGUAGE_KEY
        )
    )
    try:
        return TitleLanguage(value) if value is not None else DEFAULT_TITLE_LANGUAGE
    except ValueError:  # a value written by a newer version and since removed
        return DEFAULT_TITLE_LANGUAGE


async def set_title_language(
    session: AsyncSession, user_id: int, language: TitleLanguage
) -> TitleLanguage:
    """Store the choice (the caller commits)."""
    row = await session.get(UserPreference, (user_id, TITLE_LANGUAGE_KEY))
    if row is None:
        session.add(UserPreference(user_id=user_id, key=TITLE_LANGUAGE_KEY, value=language.value))
    else:
        row.value = language.value
    await session.flush()
    return language


async def get_watch_region(session: AsyncSession, user_id: int) -> str | None:
    """The user's streaming region (uppercase ISO code); ``None`` when never chosen."""
    value = await session.scalar(
        select(UserPreference.value).where(
            UserPreference.user_id == user_id, UserPreference.key == WATCH_REGION_KEY
        )
    )
    return value if value in REGIONS else None  # a stale code reads as "not set"


async def set_watch_region(session: AsyncSession, user_id: int, region: str | None) -> None:
    """Store the region, or clear it with ``None`` (the caller commits)."""
    row = await session.get(UserPreference, (user_id, WATCH_REGION_KEY))
    if region is None:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(UserPreference(user_id=user_id, key=WATCH_REGION_KEY, value=region))
    else:
        row.value = region
    await session.flush()


async def get_ui_mode(session: AsyncSession, user_id: int) -> UiMode:
    """The user's layout mode; ``auto`` when never set or the stored value is stale."""
    value = await session.scalar(
        select(UserPreference.value).where(
            UserPreference.user_id == user_id, UserPreference.key == UI_MODE_KEY
        )
    )
    try:
        return UiMode(value) if value is not None else DEFAULT_UI_MODE
    except ValueError:  # a value written by a newer version and since removed
        return DEFAULT_UI_MODE


async def set_ui_mode(session: AsyncSession, user_id: int, mode: UiMode) -> UiMode:
    """Store the choice (the caller commits)."""
    row = await session.get(UserPreference, (user_id, UI_MODE_KEY))
    if row is None:
        session.add(UserPreference(user_id=user_id, key=UI_MODE_KEY, value=mode.value))
    else:
        row.value = mode.value
    await session.flush()
    return mode


async def get_hidden_modules(session: AsyncSession, user_id: int) -> list[str]:
    """Ids of the modules the user hid, in registry order; none by default.

    Stored as a comma-separated string; ids that are no longer registered are dropped.
    """
    value = await session.scalar(
        select(UserPreference.value).where(
            UserPreference.user_id == user_id, UserPreference.key == HIDDEN_MODULES_KEY
        )
    )
    stored = set(value.split(",")) if value else set()
    return [m.id.value for m in MODULES if m.id.value in stored]


async def set_hidden_modules(session: AsyncSession, user_id: int, hidden: Iterable[str]) -> None:
    """Store the hidden module ids (already validated; the caller commits)."""
    ids = set(hidden)
    value = ",".join(m.id.value for m in MODULES if m.id.value in ids)
    row = await session.get(UserPreference, (user_id, HIDDEN_MODULES_KEY))
    if not value:
        if row is not None:
            await session.delete(row)
    elif row is None:
        session.add(UserPreference(user_id=user_id, key=HIDDEN_MODULES_KEY, value=value))
    else:
        row.value = value
    await session.flush()


async def localized_titles(
    session: AsyncSession, media_ids: Iterable[int], language: TitleLanguage
) -> dict[int, str]:
    """``{media_id: title to show}`` for works that are not loaded as ORM objects."""
    ids = sorted(set(media_ids))
    mains: dict[int, str] = {}
    titles: dict[int, list[MediaTitle]] = {}
    for i in range(0, len(ids), _CHUNK):
        chunk = ids[i : i + _CHUNK]
        for media_id, title in await session.execute(
            select(Media.id, Media.title).where(Media.id.in_(chunk))
        ):
            mains[media_id] = title
        for row in await session.scalars(
            select(MediaTitle).where(MediaTitle.media_id.in_(chunk)).order_by(MediaTitle.id)
        ):
            titles.setdefault(row.media_id, []).append(row)
    return {mid: display_title(titles.get(mid, ()), main, language) for mid, main in mains.items()}
