"""User-defined library groups (``library_group`` and ``library_group_member``).

Purely additive (two new tables, no backfill): existing libraries simply have no groups.

Revision ID: 0015
Revises: 0013
Create Date: 2026-12-12 10:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0015"
down_revision = "0014"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "library_group",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("cover_media_id", sa.Integer(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
            name=op.f("fk_library_group_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["cover_media_id"],
            ["media.id"],
            name=op.f("fk_library_group_cover_media_id_media"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_library_group")),
    )
    op.create_index("ix_library_group_user_id", "library_group", ["user_id"])
    op.create_table(
        "library_group_member",
        sa.Column("group_id", sa.Integer(), nullable=False),
        sa.Column("entry_id", sa.Integer(), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("label", sa.String(length=100), nullable=True),
        sa.ForeignKeyConstraint(
            ["group_id"],
            ["library_group.id"],
            name=op.f("fk_library_group_member_group_id_library_group"),
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["entry_id"],
            ["library_entry.id"],
            name=op.f("fk_library_group_member_entry_id_library_entry"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("group_id", "entry_id", name=op.f("pk_library_group_member")),
        sa.UniqueConstraint("entry_id", name="uq_library_group_member_entry"),
    )


def downgrade() -> None:
    op.drop_table("library_group_member")
    op.drop_index("ix_library_group_user_id", table_name="library_group")
    op.drop_table("library_group")
