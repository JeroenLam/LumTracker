"""Per-season scores: ``library_season_score``.

Purely additive (one new table); existing entries simply have no season scores.

Revision ID: 0014
Revises: 0013
Create Date: 2026-12-12 10:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0014"
down_revision = "0013"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "library_season_score",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("entry_id", sa.Integer(), nullable=False),
        sa.Column("season_number", sa.Integer(), nullable=False),
        sa.Column("score", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "score >= 0 AND score <= 100",
            name=op.f("ck_library_season_score_season_score_range"),
        ),
        sa.CheckConstraint(
            "season_number >= 0",
            name=op.f("ck_library_season_score_season_number_nonneg"),
        ),
        sa.ForeignKeyConstraint(
            ["entry_id"],
            ["library_entry.id"],
            name=op.f("fk_library_season_score_entry_id_library_entry"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_season_score")),
        sa.UniqueConstraint(
            "entry_id", "season_number", name="uq_library_season_score_entry_season"
        ),
    )


def downgrade() -> None:
    op.drop_table("library_season_score")
