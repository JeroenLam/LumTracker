"""Latest released chapter of a manga: ``media.latest_chapter`` and its source and date.

Purely additive (three nullable columns, no backfill): existing media simply have no latest
chapter until the next refresh, and every released count keeps its previous value until then.

Revision ID: 0016
Revises: 0015
Create Date: 2026-12-13 10:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0016"
down_revision = "0015"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.add_column(sa.Column("latest_chapter", sa.Float(), nullable=True))
        batch_op.add_column(sa.Column("latest_chapter_source", sa.String(length=32), nullable=True))
        batch_op.add_column(
            sa.Column("latest_chapter_at", sa.DateTime(timezone=True), nullable=True)
        )


def downgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.drop_column("latest_chapter_at")
        batch_op.drop_column("latest_chapter_source")
        batch_op.drop_column("latest_chapter")
