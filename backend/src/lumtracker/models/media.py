"""Media catalogue: the provider-independent description of things you can track.

``Media`` is deliberately type-agnostic. Anime, manga, movies and series all share this
shape; only the ``media_type`` value and the kind of ``MediaUnit`` rows differ.
"""

from __future__ import annotations

from datetime import date, datetime

from sqlalchemy import (
    JSON,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    Float,
    Index,
    Integer,
    String,
    Table,
    Text,
    UniqueConstraint,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from lumtracker.db import Base
from lumtracker.models.enums import (
    CreatorKind,
    CreditRole,
    ImageKind,
    MediaFormat,
    MediaSource,
    MediaType,
    RelationType,
    ReleaseStatus,
    TitleKind,
    UnitKind,
)
from lumtracker.models.types import UTCDateTime, cascade_fk, str_enum, utcnow


class Media(Base):
    """One trackable work (a series, a manga, a film, ...)."""

    __tablename__ = "media"
    __table_args__ = (
        CheckConstraint("unit_count IS NULL OR unit_count >= 0", name="unit_count_nonneg"),
        CheckConstraint("volume_count IS NULL OR volume_count >= 0", name="volume_count_nonneg"),
        Index("ix_media_type_status", "media_type", "release_status"),
        Index("ix_media_title", "title"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    media_type: Mapped[MediaType] = mapped_column(str_enum(MediaType))
    format: Mapped[MediaFormat | None] = mapped_column(str_enum(MediaFormat), default=None)
    release_status: Mapped[ReleaseStatus] = mapped_column(
        str_enum(ReleaseStatus), default=ReleaseStatus.NOT_YET_RELEASED
    )
    title: Mapped[str] = mapped_column(String(512))  # preferred display title
    description: Mapped[str | None] = mapped_column(Text, default=None)
    start_date: Mapped[date | None] = mapped_column(Date, default=None)
    end_date: Mapped[date | None] = mapped_column(Date, default=None)
    season: Mapped[str | None] = mapped_column(String(16), default=None)
    season_year: Mapped[int | None] = mapped_column(Integer, default=None)
    unit_count: Mapped[int | None] = mapped_column(Integer, default=None)  # episodes/chapters
    volume_count: Mapped[int | None] = mapped_column(Integer, default=None)
    unit_duration_minutes: Mapped[int | None] = mapped_column(Integer, default=None)
    country_of_origin: Mapped[str | None] = mapped_column(String(2), default=None)
    is_adult: Mapped[bool] = mapped_column(Boolean, default=False)
    average_score: Mapped[float | None] = mapped_column(Float, default=None)  # 0-100
    #: Highest chapter number a provider reports as released (manga whose total is not
    #: announced while it runs). Decimals are kept; ``library/released.py`` counts the whole part.
    latest_chapter: Mapped[float | None] = mapped_column(Float, default=None)
    #: Provider name that supplied ``latest_chapter`` (``mangaupdates`` or ``mangadex``).
    latest_chapter_source: Mapped[str | None] = mapped_column(String(32), default=None)
    #: When that chapter came out (the provider's date), if it gave one.
    latest_chapter_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    #: Book fields (``MediaType.BOOK``; ``unit_count`` is the page count and ``start_date`` the
    #: publication date). ISBNs are external ids (providers ``isbn10`` and ``isbn13``); authors,
    #: translators and illustrators are credits; the series is a group/relations.
    subtitle: Mapped[str | None] = mapped_column(String(512), default=None)
    publisher: Mapped[str | None] = mapped_column(String(256), default=None)
    language: Mapped[str | None] = mapped_column(String(16), default=None)  # e.g. "en"
    edition: Mapped[str | None] = mapped_column(String(256), default=None)  # "2nd ed., hardcover"
    #: ``manual`` for items a user created without any provider (never refreshed); ``None`` for
    #: everything the providers supplied.
    source: Mapped[MediaSource | None] = mapped_column(str_enum(MediaSource), default=None)
    #: Book fields a user edited by hand (``PATCH /api/media/{id}/book``, see
    #: ``aggregation/pins.py``): a provider refresh keeps their stored values.
    pinned_fields: Mapped[list[str]] = mapped_column(JSON, default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, default=utcnow, onupdate=utcnow)
    metadata_refreshed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    units_refreshed_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    titles: Mapped[list[MediaTitle]] = relationship(
        back_populates="media", cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )
    external_ids: Mapped[list[ExternalId]] = relationship(
        back_populates="media", cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )
    genres: Mapped[list[Genre]] = relationship(
        secondary="media_genre", back_populates="media", lazy="selectin"
    )
    tag_links: Mapped[list[MediaTag]] = relationship(
        back_populates="media", cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )
    credits: Mapped[list[MediaCredit]] = relationship(
        back_populates="media", cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )
    images: Mapped[list[MediaImage]] = relationship(
        back_populates="media", cascade="all, delete-orphan", passive_deletes=True, lazy="selectin"
    )
    # Potentially large: load explicitly (selectinload) rather than implicitly.
    units: Mapped[list[MediaUnit]] = relationship(
        back_populates="media",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="MediaUnit.season_number, MediaUnit.number",
        lazy="raise",
    )
    relations: Mapped[list[MediaRelation]] = relationship(
        foreign_keys="MediaRelation.source_id",
        back_populates="source",
        cascade="all, delete-orphan",
        passive_deletes=True,
        lazy="raise",
    )


class MediaTitle(Base):
    """A title or alias of a media item in some language/script."""

    __tablename__ = "media_title"
    __table_args__ = (
        UniqueConstraint("media_id", "kind", "title", name="uq_media_title_entry"),
        Index("ix_media_title_title", "title"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"), index=True)
    kind: Mapped[TitleKind] = mapped_column(str_enum(TitleKind))
    title: Mapped[str] = mapped_column(String(512))
    language: Mapped[str | None] = mapped_column(String(8), default=None)

    media: Mapped[Media] = relationship(back_populates="titles")


class ExternalId(Base):
    """Mapping from a media item to its identifier at an external provider."""

    __tablename__ = "external_id"
    __table_args__ = (
        # An external work maps to exactly one local item. Ids are only unique *per media
        # type* at some providers (MAL anime 1 vs manga 1, TMDB movie vs tv), hence media_type.
        UniqueConstraint(
            "provider", "media_type", "external_id", name="uq_external_id_provider_ref"
        ),
        # ... and a local item has at most one id per provider.
        UniqueConstraint("media_id", "provider", name="uq_external_id_media_provider"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"), index=True)
    #: Denormalised from ``Media.media_type`` so the uniqueness rule above can be enforced.
    media_type: Mapped[MediaType] = mapped_column(str_enum(MediaType))
    provider: Mapped[str] = mapped_column(String(32))  # free-form: 'anilist', 'tmdb', 'plex', ...
    external_id: Mapped[str] = mapped_column(String(128))
    url: Mapped[str | None] = mapped_column(String(1024), default=None)

    media: Mapped[Media] = relationship(back_populates="external_ids")


media_genre = Table(
    "media_genre",
    Base.metadata,
    Column("media_id", cascade_fk("media.id"), primary_key=True),
    Column("genre_id", cascade_fk("genre.id"), primary_key=True),
    Index("ix_media_genre_genre_id", "genre_id"),
)


class Genre(Base):
    """A genre label (shared across media)."""

    __tablename__ = "genre"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(64), unique=True)

    media: Mapped[list[Media]] = relationship(secondary=media_genre, back_populates="genres")


class Tag(Base):
    """A fine-grained descriptive tag (shared across media)."""

    __tablename__ = "tag"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(128), unique=True)
    category: Mapped[str | None] = mapped_column(String(64), default=None)
    is_adult: Mapped[bool] = mapped_column(Boolean, default=False)


class MediaTag(Base):
    """Association between media and tag, carrying the tag's relevance (0-100)."""

    __tablename__ = "media_tag"
    __table_args__ = (
        CheckConstraint("rank IS NULL OR (rank >= 0 AND rank <= 100)", name="rank_range"),
        Index("ix_media_tag_tag_id", "tag_id"),
    )

    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"), primary_key=True)
    tag_id: Mapped[int] = mapped_column(cascade_fk("tag.id"), primary_key=True)
    rank: Mapped[int | None] = mapped_column(Integer, default=None)

    media: Mapped[Media] = relationship(back_populates="tag_links")
    tag: Mapped[Tag] = relationship(lazy="joined")


class Creator(Base):
    """A person or company (studio, author, publisher, ...)."""

    __tablename__ = "creator"
    __table_args__ = (UniqueConstraint("kind", "name", name="uq_creator_kind_name"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    kind: Mapped[CreatorKind] = mapped_column(str_enum(CreatorKind))
    name: Mapped[str] = mapped_column(String(256))


class MediaCredit(Base):
    """A creator's role on a media item."""

    __tablename__ = "media_credit"
    __table_args__ = (Index("ix_media_credit_creator_id", "creator_id"),)

    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"), primary_key=True)
    creator_id: Mapped[int] = mapped_column(cascade_fk("creator.id"), primary_key=True)
    role: Mapped[CreditRole] = mapped_column(str_enum(CreditRole), primary_key=True)
    is_main: Mapped[bool] = mapped_column(Boolean, default=False)

    media: Mapped[Media] = relationship(back_populates="credits")
    creator: Mapped[Creator] = relationship(lazy="joined")


class MediaImage(Base):
    """Artwork for a media item; ``local_path`` is set once cached under the data dir."""

    __tablename__ = "media_image"
    __table_args__ = (UniqueConstraint("media_id", "kind", "url", name="uq_media_image_entry"),)

    id: Mapped[int] = mapped_column(primary_key=True)
    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"), index=True)
    kind: Mapped[ImageKind] = mapped_column(str_enum(ImageKind))
    url: Mapped[str] = mapped_column(String(1024))
    local_path: Mapped[str | None] = mapped_column(String(1024), default=None)
    width: Mapped[int | None] = mapped_column(Integer, default=None)
    height: Mapped[int | None] = mapped_column(Integer, default=None)
    provider: Mapped[str | None] = mapped_column(String(32), default=None)

    media: Mapped[Media] = relationship(back_populates="images")


class MediaUnit(Base):
    """A consumable unit: episode, chapter, volume, or (for films) the movie itself.

    ``number`` is a float so specials/extras (``12.5``) fit. ``season_number`` groups
    episodes of multi-season series later; ``0`` means "not applicable" (chosen over NULL
    so the uniqueness constraint also applies, since NULLs compare distinct).
    """

    __tablename__ = "media_unit"
    __table_args__ = (
        UniqueConstraint("media_id", "kind", "season_number", "number", name="uq_media_unit_entry"),
        CheckConstraint("number >= 0", name="number_nonneg"),
        CheckConstraint("season_number >= 0", name="season_nonneg"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"), index=True)
    kind: Mapped[UnitKind] = mapped_column(str_enum(UnitKind))
    season_number: Mapped[int] = mapped_column(Integer, default=0)
    number: Mapped[float] = mapped_column(Float)
    title: Mapped[str | None] = mapped_column(String(512), default=None)
    released_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)
    duration_minutes: Mapped[int | None] = mapped_column(Integer, default=None)
    #: When this unit was first stored. Used to tell "appeared after tracking began" from
    #: back catalogue.
    first_seen_at: Mapped[datetime] = mapped_column(
        UTCDateTime, default=utcnow, server_default=func.now()
    )
    #: When the ``new_unit_available`` question was settled for this unit (event emitted, or
    #: deliberately skipped for back catalogue). ``NULL`` means "not yet looked at".
    announced_at: Mapped[datetime | None] = mapped_column(UTCDateTime, default=None)

    media: Mapped[Media] = relationship(back_populates="units")


class MediaSeason(Base):
    """An optional name for one season of a media item (``"Arc name"`` of a fan edit, issue #111).

    Only seasons that have a name have a row. Episodes stay in ``media_unit``; renaming never
    touches them. Keyed by media, so it works for any media, not only hand-made series.
    """

    __tablename__ = "media_season"
    __table_args__ = (
        UniqueConstraint("media_id", "season_number", name="uq_media_season_media_number"),
        CheckConstraint("season_number >= 1", name="season_number_min"),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    media_id: Mapped[int] = mapped_column(cascade_fk("media.id"), index=True)
    season_number: Mapped[int] = mapped_column(Integer)
    name: Mapped[str] = mapped_column(String(256))


class MediaRelation(Base):
    """Directed relation between two media items (sequel, adaptation, ...)."""

    __tablename__ = "media_relation"
    __table_args__ = (
        CheckConstraint("source_id != target_id", name="no_self_relation"),
        Index("ix_media_relation_target_id", "target_id"),
    )

    source_id: Mapped[int] = mapped_column(cascade_fk("media.id"), primary_key=True)
    target_id: Mapped[int] = mapped_column(cascade_fk("media.id"), primary_key=True)
    relation_type: Mapped[RelationType] = mapped_column(str_enum(RelationType), primary_key=True)

    source: Mapped[Media] = relationship(foreign_keys=[source_id], back_populates="relations")
    target: Mapped[Media] = relationship(foreign_keys=[target_id])
