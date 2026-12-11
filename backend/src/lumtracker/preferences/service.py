"""Reading and writing per-user preferences, and localising titles for a user."""

from __future__ import annotations

from collections.abc import Iterable

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lumtracker.models import Media, MediaTitle, UserPreference
from lumtracker.titles import DEFAULT_TITLE_LANGUAGE, TitleLanguage, display_title

TITLE_LANGUAGE_KEY = "title_language"
_CHUNK = 500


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
