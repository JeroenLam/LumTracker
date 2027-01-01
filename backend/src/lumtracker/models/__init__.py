"""ORM models. Importing this package registers every table on ``Base.metadata``."""

from lumtracker.models.auth import ApiKey, AuthSession, CalendarFeedToken
from lumtracker.models.automation import AutomationRule, AutomationRun
from lumtracker.models.enums import (
    ActivityCategory,
    CreatorKind,
    CreditRole,
    ImageKind,
    LibraryStatus,
    MediaFormat,
    MediaSource,
    MediaType,
    ProgressSource,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.models.games import Game, Play, Player, PlayGroup, PlayResult
from lumtracker.models.groups import LibraryGroup, LibraryGroupMember
from lumtracker.models.integrations import (
    ConflictPolicy,
    IntegrationInstance,
    SyncDirection,
    SyncLog,
)
from lumtracker.models.library import (
    ActivityMonth,
    LibraryEntry,
    LibrarySeasonScore,
    UnitProgress,
    User,
)
from lumtracker.models.media import (
    Creator,
    ExternalId,
    Genre,
    Media,
    MediaCredit,
    MediaImage,
    MediaRelation,
    MediaSeason,
    MediaTag,
    MediaTitle,
    MediaUnit,
    Tag,
)
from lumtracker.models.meta import AppMeta
from lumtracker.models.preferences import UserPreference
from lumtracker.models.scheduler import JobState
from lumtracker.models.sources import UserProviderPreference

__all__ = [
    "ActivityCategory",
    "ActivityMonth",
    "CalendarFeedToken",
    "ApiKey",
    "AppMeta",
    "AutomationRule",
    "AutomationRun",
    "AuthSession",
    "ConflictPolicy",
    "Creator",
    "CreatorKind",
    "CreditRole",
    "ExternalId",
    "Game",
    "Genre",
    "ImageKind",
    "IntegrationInstance",
    "JobState",
    "LibraryEntry",
    "LibraryGroup",
    "LibraryGroupMember",
    "LibrarySeasonScore",
    "LibraryStatus",
    "Media",
    "MediaCredit",
    "MediaFormat",
    "MediaImage",
    "MediaRelation",
    "MediaSeason",
    "MediaTag",
    "MediaTitle",
    "MediaType",
    "MediaUnit",
    "Play",
    "PlayGroup",
    "PlayResult",
    "Player",
    "MediaSource",
    "ProgressSource",
    "RelationType",
    "ReleaseStatus",
    "SyncDirection",
    "SyncLog",
    "Tag",
    "TitleKind",
    "UnitKind",
    "UnitProgress",
    "User",
    "UserPreference",
    "UserProviderPreference",
]
