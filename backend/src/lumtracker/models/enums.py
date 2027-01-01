"""Enumerations used by the domain model.

All are ``StrEnum`` stored as plain strings (see :func:`lumtracker.models.types.str_enum`),
so adding a member never requires a schema migration.
"""

from __future__ import annotations

from enum import StrEnum


class MediaType(StrEnum):
    """Top-level kind of media. ``MOVIE`` and ``SERIES`` are served by the TMDB provider."""

    ANIME = "anime"
    MANGA = "manga"
    MOVIE = "movie"
    SERIES = "series"
    BOOK = "book"  # read in pages; progress is a page counter on the library entry


class MediaFormat(StrEnum):
    """Release format within a media type."""

    TV = "tv"
    TV_SHORT = "tv_short"
    MOVIE = "movie"
    SPECIAL = "special"
    OVA = "ova"
    ONA = "ona"
    MUSIC = "music"
    MANGA = "manga"
    NOVEL = "novel"
    ONE_SHOT = "one_shot"
    MANHWA = "manhwa"
    MANHUA = "manhua"
    WEBTOON = "webtoon"
    OTHER = "other"


class ReleaseStatus(StrEnum):
    """Publication / airing status of the media itself."""

    NOT_YET_RELEASED = "not_yet_released"
    RELEASING = "releasing"
    FINISHED = "finished"
    HIATUS = "hiatus"
    CANCELLED = "cancelled"


class UnitKind(StrEnum):
    """What a ``MediaUnit`` is: the thing a user consumes and progresses through."""

    EPISODE = "episode"
    CHAPTER = "chapter"
    VOLUME = "volume"
    MOVIE = "movie"
    PAGE = "page"  # books only; never stored as rows (progress is a page counter)


class TitleKind(StrEnum):
    """Kind of title/alias."""

    ROMAJI = "romaji"
    ENGLISH = "english"
    NATIVE = "native"
    SYNONYM = "synonym"


class ImageKind(StrEnum):
    """Kind of artwork."""

    COVER = "cover"
    BANNER = "banner"
    POSTER = "poster"
    BACKDROP = "backdrop"


class CreatorKind(StrEnum):
    """Whether a creator is a person or a company."""

    PERSON = "person"
    COMPANY = "company"


class CreditRole(StrEnum):
    """Role a creator played on a media item."""

    STUDIO = "studio"
    PRODUCER = "producer"
    PUBLISHER = "publisher"
    AUTHOR = "author"
    ARTIST = "artist"
    DIRECTOR = "director"
    WRITER = "writer"
    ACTOR = "actor"
    CREATOR = "creator"  # the person who created a series
    TRANSLATOR = "translator"  # books
    ILLUSTRATOR = "illustrator"  # books


class RelationType(StrEnum):
    """How one media item relates to another (including anime <-> manga adaptations)."""

    SEQUEL = "sequel"
    PREQUEL = "prequel"
    SIDE_STORY = "side_story"
    PARENT_STORY = "parent_story"
    SPIN_OFF = "spin_off"
    ALTERNATIVE = "alternative"
    SUMMARY = "summary"
    ADAPTATION = "adaptation"  # target is the work this was adapted from
    SOURCE = "source"  # target is an adaptation of this
    CHARACTER = "character"
    OTHER = "other"


class LibraryStatus(StrEnum):
    """A user's status for an item in their library."""

    PLANNING = "planning"
    CURRENT = "current"
    COMPLETED = "completed"
    PAUSED = "paused"
    DROPPED = "dropped"
    REPEATING = "repeating"


class MediaSource(StrEnum):
    """Where a ``Media`` row came from when it did not come from a provider."""

    MANUAL = "manual"  # a book typed in by a user (issue #88); never refreshed from providers


class ActivityCategory(StrEnum):
    """What a month of activity counts (``activity_month.category``; see ``docs/wrapped.md``).

    The five media categories equal their ``MediaType`` values; ``GAME`` counts game plays.
    """

    ANIME = "anime"
    SERIES = "series"
    MOVIE = "movie"
    MANGA = "manga"
    BOOK = "book"
    GAME = "game"


class ProgressSource(StrEnum):
    """Where a unit-progress record came from."""

    MANUAL = "manual"
    IMPORT = "import"
    JELLYFIN = "jellyfin"
    PLEX = "plex"
