"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from lumtracker.models.auth import ApiKey, AuthSession
from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    LibraryStatus,
    MediaFormat,
    MediaType,
    ProgressSource,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.models.library import LibraryEntry, UnitProgress, User
from lumtracker.models.media import (
    Creator,
    ExternalId,
    Genre,
    Media,
    MediaCredit,
    MediaImage,
    MediaRelation,
    MediaTag,
    MediaTitle,
    MediaUnit,
    Tag,
)
from lumtracker.models.meta import AppMeta
from lumtracker.models.scheduler import JobState

__all__ = [
    "ApiKey",
    "AppMeta",
    "AuthSession",
    "Creator",
    "CreatorKind",
    "CreditRole",
    "ExternalId",
    "Genre",
    "ImageKind",
    "JobState",
    "LibraryEntry",
    "LibraryStatus",
    "Media",
    "MediaCredit",
    "MediaFormat",
    "MediaImage",
    "MediaRelation",
    "MediaTag",
    "MediaTitle",
    "MediaType",
    "MediaUnit",
    "ProgressSource",
    "RelationType",
    "ReleaseStatus",
    "Tag",
    "TitleKind",
    "UnitKind",
    "UnitProgress",
    "User",
]
