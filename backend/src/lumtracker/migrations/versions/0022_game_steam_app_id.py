"""Steam app id on games (issue #92).

A nullable ``steam_app_id`` column on ``game``, for games added from the Steam store (``source =
steam``). A unique index on ``(user_id, steam_app_id)`` detects a game the user already has; NULL
(every other game) never collides. Existing rows keep NULL, so nothing is backfilled.

Added with a plain ``ALTER TABLE`` and an index, no batch rebuild: ``game`` is the target of the
``play.game_id`` foreign key (``RESTRICT``), and rebuilding it on SQLite would drop a referenced
table. The downgrade drops the index first, then the column (SQLite 3.35 or newer).

Revision ID: 0022
Revises: 0021
Create Date: 2026-12-16 12:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0022"
down_revision = "0021"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("game", sa.Column("steam_app_id", sa.Integer(), nullable=True))
    op.create_index("uq_game_user_steam", "game", ["user_id", "steam_app_id"], unique=True)


def downgrade() -> None:
    op.drop_index("uq_game_user_steam", table_name="game")
    op.drop_column("game", "steam_app_id")
