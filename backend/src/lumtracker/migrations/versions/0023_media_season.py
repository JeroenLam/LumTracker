"""Season names: ``media_season`` (issue #111).

One new table, purely additive: an optional name per season of a media item, keyed by
``media_id`` (cascade) and ``season_number`` (unique per media). Existing media simply have no
names, so nothing is backfilled and every season keeps showing its number. The downgrade drops
the table, which loses only the names.

Revision ID: 0023
Revises: 0022
Create Date: 2026-12-26 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0023"
down_revision = "0022"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "media_season",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("media_id", sa.Integer(), nullable=False),
        sa.Column("season_number", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.CheckConstraint(
            "season_number >= 1",
            name=op.f("ck_media_season_season_number_min"),
        ),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media.id"],
            name=op.f("fk_media_season_media_id_media"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_season")),
        sa.UniqueConstraint("media_id", "season_number", name="uq_media_season_media_number"),
    )
    op.create_index(op.f("ix_media_season_media_id"), "media_season", ["media_id"], unique=False)


def downgrade() -> None:
    op.drop_index(op.f("ix_media_season_media_id"), table_name="media_season")
    op.drop_table("media_season")
