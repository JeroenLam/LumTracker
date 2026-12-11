"""Per-user metadata source preferences.

Purely additive (one new table). Only explicit choices are stored, so existing users keep
every source enabled.

Revision ID: 0012
Revises: 0008
Create Date: 2026-12-11 14:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0012"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "user_provider_preference",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("provider", sa.String(length=64), nullable=False),
        sa.Column("enabled", sa.Boolean(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
            name=op.f("fk_user_provider_preference_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "provider", name=op.f("pk_user_provider_preference")),
    )


def downgrade() -> None:
    op.drop_table("user_provider_preference")
