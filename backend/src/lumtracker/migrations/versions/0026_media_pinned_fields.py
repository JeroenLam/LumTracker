"""Pinned book fields: a ``pinned_fields`` JSON list on ``media`` (issue #121).

Purely additive: one column, NOT NULL with the server default ``[]``, so every existing row
starts with no pinned field and nothing is backfilled. The list holds the names a user edited by
hand on a book (``PATCH /api/media/{id}/book``); a provider refresh keeps those values. The
downgrade drops the column, which loses only the pins.

Revision ID: 0026
Revises: 0024
Create Date: 2027-01-01 09:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0026"
down_revision = "0024"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("pinned_fields", sa.JSON(), nullable=False, server_default="[]")
        )


def downgrade() -> None:
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.drop_column("pinned_fields")
