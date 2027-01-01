"""Monthly activity for the Wrapped summary: the ``activity_month`` table (issue #119).

Purely additive: one new table (``user_id``, ``month`` as ``YYYY-MM`` UTC, ``category``, ``count``)
with a cascading foreign key to ``user``. The table is backfilled from existing history in the same
migration, so a Wrapped for the past year is not empty:

* unit progress rows, grouped by the UTC month of ``completed_at``: an episode counts as ``anime``
  or ``series`` by the media type, a chapter as ``manga``, a movie as ``movie``; volumes are not
  counted;
* game plays, grouped by the UTC month of ``played_at``, as ``game``.

Counter-only progress (books, and anime or manga whose progress was set without unit rows) has no
dates, so it is not backfilled. The categories and rules are written out here rather than imported
from the application, so the migration keeps its meaning when the models change.

The backfill runs in Python (not in SQL), so it reads the same on SQLite and other databases.

Revision ID: 0025
Revises: 0024
Create Date: 2027-01-01 09:00:00.000000
"""

from collections import Counter
from datetime import UTC, datetime

import sqlalchemy as sa
from alembic import op

revision = "0025"
down_revision = "0024"
branch_labels = None
depends_on = None

UNIT_CATEGORY = {
    ("episode", "anime"): "anime",
    ("episode", "series"): "series",
    ("chapter", "manga"): "manga",
    ("movie", "movie"): "movie",
}


def _month(value: datetime) -> str:
    """The UTC ``YYYY-MM`` month; stored values are UTC, naive ones are read as UTC."""
    if value.tzinfo is not None:
        value = value.astimezone(UTC)
    return value.strftime("%Y-%m")


def _backfill() -> None:
    bind = op.get_bind()
    unit_progress = sa.table(
        "unit_progress",
        sa.column("entry_id", sa.Integer),
        sa.column("unit_id", sa.Integer),
        sa.column("completed_at", sa.DateTime(timezone=True)),
    )
    media_unit = sa.table("media_unit", sa.column("id", sa.Integer), sa.column("kind", sa.String))
    library_entry = sa.table(
        "library_entry",
        sa.column("id", sa.Integer),
        sa.column("user_id", sa.Integer),
        sa.column("media_id", sa.Integer),
    )
    media = sa.table("media", sa.column("id", sa.Integer), sa.column("media_type", sa.String))
    play = sa.table(
        "play",
        sa.column("user_id", sa.Integer),
        sa.column("played_at", sa.DateTime(timezone=True)),
    )

    counts: Counter[tuple[int, str, str]] = Counter()
    unit_rows = bind.execute(
        sa.select(
            library_entry.c.user_id,
            unit_progress.c.completed_at,
            media_unit.c.kind,
            media.c.media_type,
        )
        .select_from(unit_progress)
        .join(media_unit, media_unit.c.id == unit_progress.c.unit_id)
        .join(library_entry, library_entry.c.id == unit_progress.c.entry_id)
        .join(media, media.c.id == library_entry.c.media_id)
    )
    for user_id, completed_at, kind, media_type in unit_rows:
        category = UNIT_CATEGORY.get((kind, media_type))
        if category is not None and completed_at is not None:
            counts[(user_id, _month(completed_at), category)] += 1

    for user_id, played_at in bind.execute(sa.select(play.c.user_id, play.c.played_at)):
        if played_at is not None:
            counts[(user_id, _month(played_at), "game")] += 1

    if counts:
        activity = sa.table(
            "activity_month",
            sa.column("user_id", sa.Integer),
            sa.column("month", sa.String),
            sa.column("category", sa.String),
            sa.column("count", sa.Integer),
        )
        op.bulk_insert(
            activity,
            [
                {"user_id": user_id, "month": month, "category": category, "count": n}
                for (user_id, month, category), n in sorted(counts.items())
            ],
        )


def upgrade() -> None:
    op.create_table(
        "activity_month",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("category", sa.String(length=32), nullable=False),
        sa.Column("count", sa.Integer(), nullable=False),
        sa.CheckConstraint("count >= 0", name=op.f("ck_activity_month_count_nonneg")),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
            name=op.f("fk_activity_month_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "month", "category", name=op.f("pk_activity_month")),
    )
    _backfill()


def downgrade() -> None:
    op.drop_table("activity_month")
