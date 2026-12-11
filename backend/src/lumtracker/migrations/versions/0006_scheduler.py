"""Scheduler: job state table and per-unit announcement markers.

Existing units are back catalogue, so they are marked as already announced; only units that
appear after this migration can trigger ``new_unit_available``.

Revision ID: 0006
Revises: 0005
Create Date: 2026-12-11 08:14:35.790244
"""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_state",
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("last_started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_status", sa.String(length=16), nullable=True),
        sa.Column("last_error", sa.Text(), nullable=True),
        sa.Column("last_summary", sa.String(length=512), nullable=True),
        sa.Column("run_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("success_count", sa.Integer(), server_default="0", nullable=False),
        sa.Column("failure_count", sa.Integer(), server_default="0", nullable=False),
        sa.PrimaryKeyConstraint("name", name=op.f("pk_job_state")),
    )
    with op.batch_alter_table("media_unit", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column(
                "first_seen_at",
                sa.DateTime(timezone=True),
                server_default=sa.text("(CURRENT_TIMESTAMP)"),
                nullable=False,
            )
        )
        batch_op.add_column(sa.Column("announced_at", sa.DateTime(timezone=True), nullable=True))
    # Everything stored so far is back catalogue: never announce it.
    op.execute("UPDATE media_unit SET announced_at = first_seen_at")


def downgrade() -> None:
    with op.batch_alter_table("media_unit", schema=None) as batch_op:
        batch_op.drop_column("announced_at")
        batch_op.drop_column("first_seen_at")
    op.drop_table("job_state")
