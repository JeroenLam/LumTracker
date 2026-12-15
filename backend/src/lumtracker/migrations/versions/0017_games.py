"""Board games module tables: ``game``, ``player``, ``play`` and ``play_result``.

Purely additive (new tables only). Self-contained: no application imports.

Revision ID: 0017
Revises: 0016
Create Date: 2026-12-15 10:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0017"
down_revision = "0016"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "game",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(length=256), nullable=False),
        sa.Column("year", sa.Integer(), nullable=True),
        sa.Column("image_url", sa.String(length=1024), nullable=True),
        sa.Column("bgg_id", sa.Integer(), nullable=True),
        sa.Column("min_players", sa.Integer(), nullable=True),
        sa.Column("max_players", sa.Integer(), nullable=True),
        sa.Column("playing_time_minutes", sa.Integer(), nullable=True),
        sa.Column("weight", sa.Float(), nullable=True),
        sa.Column("designers", sa.JSON(), nullable=False),
        sa.Column("categories", sa.JSON(), nullable=False),
        sa.Column("source", sa.String(length=16), nullable=False),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "bgg_id", name="uq_game_user_bgg"),
    )
    op.create_index("ix_game_user_name", "game", ["user_id", "name"])

    op.create_table(
        "player",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(length=128), nullable=False),
        sa.Column("colour", sa.String(length=32), nullable=True),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("is_me", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_player_user_name_ci", "player", ["user_id", sa.text("lower(name)")], unique=True
    )
    op.create_index(
        "uq_player_user_me",
        "player",
        ["user_id"],
        unique=True,
        sqlite_where=sa.text("is_me"),
        postgresql_where=sa.text("is_me"),
    )

    op.create_table(
        "play",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "game_id", sa.Integer(), sa.ForeignKey("game.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("played_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_minutes", sa.Integer(), nullable=True),
        sa.Column("location", sa.String(length=256), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("cooperative", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_play_user_game", "play", ["user_id", "game_id"])
    op.create_index("ix_play_user_played_at", "play", ["user_id", "played_at"])

    op.create_table(
        "play_result",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "play_id", sa.Integer(), sa.ForeignKey("play.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "player_id",
            sa.Integer(),
            sa.ForeignKey("player.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("score", sa.Float(), nullable=True),
        sa.Column("rank", sa.Integer(), nullable=True),
        sa.Column("is_winner", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("team", sa.String(length=64), nullable=True),
        sa.UniqueConstraint("play_id", "player_id", name="uq_play_result_play_player"),
        sa.CheckConstraint("rank IS NULL OR rank >= 1", name="ck_play_result_rank_min"),
    )
    op.create_index("ix_play_result_player", "play_result", ["player_id"])


def downgrade() -> None:
    op.drop_index("ix_play_result_player", table_name="play_result")
    op.drop_table("play_result")
    op.drop_index("ix_play_user_played_at", table_name="play")
    op.drop_index("ix_play_user_game", table_name="play")
    op.drop_table("play")
    op.drop_index("uq_player_user_me", table_name="player")
    op.drop_index("uq_player_user_name_ci", table_name="player")
    op.drop_table("player")
    op.drop_index("ix_game_user_name", table_name="game")
    op.drop_table("game")
