"""Game kinds: a ``kind`` column on ``game`` (issue #91).

``board`` (the default), ``video`` (computer or console games), ``web`` (browser games) and
``other``. Existing games become ``board`` through the server default, so nothing is backfilled.
The value is a plain string with no CHECK, like the other games enums; the API validates it.

The column is added with a plain ``ALTER TABLE`` (no batch rebuild): ``game`` is the target of
the ``play.game_id`` foreign key (``RESTRICT``), and rebuilding it on SQLite would mean dropping
a referenced table. The downgrade drops the column the same way (SQLite 3.35 or newer).

Revision ID: 0021
Revises: 0020
Create Date: 2026-12-16 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0021"
down_revision = "0020"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "game",
        sa.Column("kind", sa.String(length=16), nullable=False, server_default="board"),
    )


def downgrade() -> None:
    op.drop_column("game", "kind")
