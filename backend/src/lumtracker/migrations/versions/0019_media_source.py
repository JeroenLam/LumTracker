"""Manual books: a ``source`` column on ``media`` (issue #88).

Purely additive: one nullable column, no backfill. ``NULL`` means the item came from the
providers (or an import) as before; ``manual`` marks a book a user typed in, which the refresh
paths never touch. The value is a plain string (no CHECK), like the other media enums.

Revision ID: 0019
Revises: 0018
Create Date: 2026-12-15 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0019"
down_revision = "0018"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.add_column(sa.Column("source", sa.String(length=32), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.drop_column("source")
