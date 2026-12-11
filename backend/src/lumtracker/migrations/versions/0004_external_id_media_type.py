"""Scope external ids by media type.

Ids are only unique per media type at some providers (MAL anime #1 and manga #1 are
different works; TMDB movie and TV ids overlap), so ``media_type`` joins the uniqueness key.

The column is added nullable, backfilled from ``media`` for any existing rows, and only then
made NOT NULL, so the migration is safe on databases that already contain data.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-11
"""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None

_MEDIA_TYPE = sa.Enum(
    "anime", "manga", "movie", "series", name="mediatype", native_enum=False, length=32
)


def upgrade() -> None:
    with op.batch_alter_table("external_id", schema=None) as batch_op:
        batch_op.add_column(sa.Column("media_type", _MEDIA_TYPE, nullable=True))
    op.execute(
        "UPDATE external_id SET media_type = "
        "(SELECT media.media_type FROM media WHERE media.id = external_id.media_id)"
    )
    with op.batch_alter_table("external_id", schema=None) as batch_op:
        batch_op.alter_column("media_type", existing_type=_MEDIA_TYPE, nullable=False)
        batch_op.drop_constraint("uq_external_id_provider_ref", type_="unique")
        batch_op.create_unique_constraint(
            "uq_external_id_provider_ref", ["provider", "media_type", "external_id"]
        )


def downgrade() -> None:
    with op.batch_alter_table("external_id", schema=None) as batch_op:
        batch_op.drop_constraint("uq_external_id_provider_ref", type_="unique")
        batch_op.create_unique_constraint(
            "uq_external_id_provider_ref", ["provider", "external_id"]
        )
        batch_op.drop_column("media_type")
