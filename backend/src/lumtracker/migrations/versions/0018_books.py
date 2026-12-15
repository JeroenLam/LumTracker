"""Books: subtitle, publisher, language and edition columns on ``media``.

Purely additive (four nullable columns, no backfill). The ``book`` media type, the ``page`` unit
kind and the ``translator``/``illustrator`` credit roles are plain strings (no CHECK constraint
on those columns), so they need no schema change.

Revision ID: 0018
Revises: 0016
Create Date: 2026-12-15 10:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0018"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.add_column(sa.Column("subtitle", sa.String(length=512), nullable=True))
        batch_op.add_column(sa.Column("publisher", sa.String(length=256), nullable=True))
        batch_op.add_column(sa.Column("language", sa.String(length=16), nullable=True))
        batch_op.add_column(sa.Column("edition", sa.String(length=256), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.drop_column("edition")
        batch_op.drop_column("language")
        batch_op.drop_column("publisher")
        batch_op.drop_column("subtitle")
