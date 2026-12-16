"""Play groups: a ``play_group`` table and a nullable ``group_id`` on ``play`` (issue #90).

Purely additive: a new table and one nullable column with no backfill (existing plays stay
untagged). Deleting a group sets ``play.group_id`` to NULL, so its plays are kept.

On SQLite, ``play`` has to be rebuilt to add or drop the foreign key (a named table-level
constraint, which SQLite cannot add with ``ALTER TABLE``). With foreign keys enforced the
rebuild drops the table, and the drop cascades to ``play_result``, so on SQLite the results are
copied aside first and written back afterwards.

Revision ID: 0020
Revises: 0019
Create Date: 2026-12-16 09:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0020"
down_revision = "0019"
branch_labels = None
depends_on = None

FK_NAME = "fk_play_group_id_play_group"


def _keep_results_aside() -> bool:
    """On SQLite: copy ``play_result`` aside so the rebuild of ``play`` cannot cascade into it."""
    if op.get_bind().dialect.name != "sqlite":
        return False
    op.execute("CREATE TABLE _keep_play_result AS SELECT * FROM play_result")
    return True


def _restore_results(kept: bool) -> None:
    """Write the copy back: whatever the rebuild left of ``play_result`` is replaced by it."""
    if kept:
        op.execute("DELETE FROM play_result")
        op.execute("INSERT INTO play_result SELECT * FROM _keep_play_result")
        op.execute("DROP TABLE _keep_play_result")


def upgrade() -> None:
    op.create_table(
        "play_group",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column(
            "user_id", sa.Integer(), sa.ForeignKey("user.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("colour", sa.String(length=32), nullable=True),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.false()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index(
        "uq_play_group_user_name_ci",
        "play_group",
        ["user_id", sa.text("lower(name)")],
        unique=True,
    )
    kept = _keep_results_aside()
    with op.batch_alter_table("play", schema=None) as batch_op:
        batch_op.add_column(sa.Column("group_id", sa.Integer(), nullable=True))
        batch_op.create_foreign_key(
            FK_NAME, "play_group", ["group_id"], ["id"], ondelete="SET NULL"
        )
        batch_op.create_index("ix_play_user_group", ["user_id", "group_id"])
    _restore_results(kept)


def downgrade() -> None:
    kept = _keep_results_aside()
    with op.batch_alter_table("play", schema=None) as batch_op:
        batch_op.drop_index("ix_play_user_group")
        batch_op.drop_constraint(FK_NAME, type_="foreignkey")
        batch_op.drop_column("group_id")
    _restore_results(kept)
    op.drop_index("uq_play_group_user_name_ci", table_name="play_group")
    op.drop_table("play_group")
