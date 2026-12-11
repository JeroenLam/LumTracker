"""Integrations: configured instances and their sync log.

Purely additive (two new tables), so existing data is untouched. Every column has a safe
default: a row inserted without options is disabled, pulls only, never overwrites LumTracker
data and has no webhook.

Revision ID: 0007
Revises: 0006
Create Date: 2026-12-11 11:21:54.544077
"""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "integration_instance",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("integration_id", sa.String(length=64), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("enabled", sa.Boolean(), server_default=sa.text("0"), nullable=False),
        sa.Column("config", sa.JSON(), server_default="{}", nullable=False),
        sa.Column("state", sa.JSON(), server_default="{}", nullable=False),
        sa.Column(
            "direction",
            sa.Enum("in", "out", "both", name="syncdirection", native_enum=False, length=32),
            server_default="in",
            nullable=False,
        ),
        sa.Column(
            "conflict_policy",
            sa.Enum(
                "lumtracker_wins",
                "remote_wins",
                "newest_wins",
                name="conflictpolicy",
                native_enum=False,
                length=32,
            ),
            server_default="lumtracker_wins",
            nullable=False,
        ),
        sa.Column("interval_minutes", sa.Integer(), nullable=True),
        sa.Column("webhook_secret_hash", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=16), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_summary", sa.String(length=512), nullable=True),
        sa.Column("run_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("success_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["user.id"],
            name=op.f("fk_integration_instance_user_id_user"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_integration_instance")),
    )
    with op.batch_alter_table("integration_instance", schema=None) as batch_op:
        batch_op.create_index("ix_integration_instance_user_id", ["user_id"], unique=False)

    op.create_table(
        "sync_log",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("instance_id", sa.Integer(), nullable=False),
        sa.Column("trigger", sa.String(length=16), nullable=False),
        sa.Column("direction", sa.String(length=16), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("created", sa.Integer(), server_default="0", nullable=False),
        sa.Column("updated", sa.Integer(), server_default="0", nullable=False),
        sa.Column("skipped", sa.Integer(), server_default="0", nullable=False),
        sa.Column("conflicts", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failed", sa.Integer(), server_default="0", nullable=False),
        sa.Column("summary", sa.String(length=512), nullable=True),
        sa.Column("error", sa.Text(), nullable=True),
        sa.Column("item_errors", sa.JSON(), server_default="[]", nullable=False),
        sa.ForeignKeyConstraint(
            ["instance_id"],
            ["integration_instance.id"],
            name=op.f("fk_sync_log_instance_id_integration_instance"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_sync_log")),
    )
    with op.batch_alter_table("sync_log", schema=None) as batch_op:
        batch_op.create_index(
            "ix_sync_log_instance_id_started_at", ["instance_id", "started_at"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("sync_log", schema=None) as batch_op:
        batch_op.drop_index("ix_sync_log_instance_id_started_at")

    op.drop_table("sync_log")
    with op.batch_alter_table("integration_instance", schema=None) as batch_op:
        batch_op.drop_index("ix_integration_instance_user_id")

    op.drop_table("integration_instance")
