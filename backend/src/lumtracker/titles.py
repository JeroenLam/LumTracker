"""Choosing which title of a work to show a user.

A work has one stored *main* title (``Media.title``, whatever the best provider called it)
plus any number of titles of known kind (romaji, english, native, synonym). Each user picks
which of them is shown (the ``title_language`` preference). :func:`display_title` is the one
pure function that applies the choice; everything that renders a title for a user goes
through it, so the fallback rules live in a single place.

Fallbacks (first non-blank title wins; the main title is always the last resort):

=========  =======================================
english    english, then romaji, then main
romaji     romaji, then main
native     native, then main
default    main (exactly what is stored)
=========  =======================================

Synonyms are never chosen automatically: they are aliases, not translations.
"""

from __future__ import annotations

from collections.abc import Iterable
from enum import StrEnum
from typing import Protocol

from lumtracker.models.enums import TitleKind


class TitleLanguage(StrEnum):
    """Values of the per-user ``title_language`` preference."""

    ENGLISH = "english"
    ROMAJI = "romaji"
    NATIVE = "native"
    #: The provider's own main title, as stored.
    DEFAULT = "default"


#: What a new (or never-configured) user sees.
DEFAULT_TITLE_LANGUAGE = TitleLanguage.ENGLISH

_PREFERRED_KINDS: dict[TitleLanguage, tuple[TitleKind, ...]] = {
    TitleLanguage.ENGLISH: (TitleKind.ENGLISH, TitleKind.ROMAJI),
    TitleLanguage.ROMAJI: (TitleKind.ROMAJI,),
    TitleLanguage.NATIVE: (TitleKind.NATIVE,),
    TitleLanguage.DEFAULT: (),
}


def fallback_kinds(preference: TitleLanguage) -> tuple[TitleKind, ...]:
    """Title kinds tried in order before falling back to the stored main title."""
    return _PREFERRED_KINDS[preference]


class TitleLike(Protocol):
    """Anything with a title kind and text: ``MediaTitle`` rows and ``TitleDTO`` both fit."""

    @property
    def kind(self) -> TitleKind: ...

    @property
    def title(self) -> str: ...


def display_title(
    titles: Iterable[TitleLike], main_title: str, preference: TitleLanguage | str
) -> str:
    """The title to show for ``preference``.

    Blank or whitespace-only titles are ignored and surrounding whitespace is trimmed. When
    several titles share a kind the first one wins, so callers should pass them in priority
    order. Unknown ``preference`` values behave like ``default``.
    """
    try:
        wanted = _PREFERRED_KINDS[TitleLanguage(preference)]
    except ValueError:
        wanted = ()
    if wanted:
        by_kind: dict[TitleKind, str] = {}
        for entry in titles:
            text = entry.title.strip()
            if text and entry.kind not in by_kind:
                by_kind[entry.kind] = text
        for kind in wanted:
            if kind in by_kind:
                return by_kind[kind]
    return main_title
