"""Player groups: a nullable ``group_id`` on ``player`` (issue #117).

Purely additive: one nullable column with a foreign key to ``play_group`` (deleting a group sets it
to NULL, so its players are kept untagged) and an index. No backfill: every existing player starts
untagged.

On SQLite, ``player`` is rebuilt to add or drop the named foreign key (SQLite cannot add a named
table-level constraint with ``ALTER TABLE``, nor drop a column that is part of a foreign key). The
rebuild drops the table, and ``play_result`` references ``player`` with RESTRICT, so the results
are copied aside and emptied first, then written back. The expression indexes are recreated by
hand, because Alembic's batch mode cannot reflect them. ``play`` is rebuilt unchanged after
``player``: a user delete must reach ``play`` before ``player`` (see ``_rebuild_play_on_sqlite``).
The downgrade loses only the player tags.

Revision ID: 0024
Revises: 0023
Create Date: 2026-12-28 09:00:00.000000
"""

import sqlalchemy as sa
from alembic import op

revision = "0024"
down_revision = "0023"
branch_labels = None
depends_on = None

FK_NAME = "fk_player_group_id_play_group"
INDEX_NAME = "ix_player_group_id"


def _is_sqlite() -> bool:
    return op.get_bind().dialect.name == "sqlite"


def _rebuild_player_on_sqlite(*, with_group: bool) -> None:
    """Rebuild ``player`` with or without the ``group_id`` column (rows and indexes kept)."""
    group_column = "group_id INTEGER," if with_group else ""
    group_constraint = (
        f",\n            CONSTRAINT {FK_NAME} FOREIGN KEY(group_id) REFERENCES play_group (id)"
        " ON DELETE SET NULL"
        if with_group
        else ""
    )
    op.execute(
        f"""
        CREATE TABLE _player_rebuilt (
            id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            name VARCHAR(128) NOT NULL,
            colour VARCHAR(32),
            archived BOOLEAN DEFAULT (0) NOT NULL,
            is_me BOOLEAN DEFAULT (0) NOT NULL,
            {group_column}
            created_at DATETIME NOT NULL,
            CONSTRAINT pk_player PRIMARY KEY (id),
            CONSTRAINT fk_player_user_id_user FOREIGN KEY(user_id) REFERENCES "user" (id)
                ON DELETE CASCADE{group_constraint}
        )
        """
    )
    op.execute(
        "INSERT INTO _player_rebuilt "
        "(id, user_id, name, colour, archived, is_me, created_at) "
        "SELECT id, user_id, name, colour, archived, is_me, created_at FROM player"
    )
    op.execute("DROP TABLE player")  # takes its indexes with it
    op.execute("ALTER TABLE _player_rebuilt RENAME TO player")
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
    if with_group:
        op.create_index(INDEX_NAME, "player", ["group_id"])


def _rebuild_play_on_sqlite() -> None:
    """Rebuild ``play`` unchanged, so it is created after ``player``.

    SQLite runs the cascade of a user delete over the child tables in the reverse of their
    creation order. ``play_result`` refers to ``player`` with RESTRICT, so ``play`` (and with it
    the results) must be cleared before ``player``; a rebuilt ``player`` would otherwise come
    first. Rebuilding ``play`` after ``player`` keeps that order.
    """
    op.execute(
        """
        CREATE TABLE _play_rebuilt (
            id INTEGER NOT NULL,
            user_id INTEGER NOT NULL,
            game_id INTEGER NOT NULL,
            played_at DATETIME NOT NULL,
            duration_minutes INTEGER,
            location VARCHAR(256),
            notes TEXT,
            cooperative BOOLEAN DEFAULT 0 NOT NULL,
            created_at DATETIME NOT NULL,
            updated_at DATETIME NOT NULL,
            group_id INTEGER,
            CONSTRAINT pk_play PRIMARY KEY (id),
            CONSTRAINT fk_play_user_id_user FOREIGN KEY(user_id) REFERENCES "user" (id)
                ON DELETE CASCADE,
            CONSTRAINT fk_play_game_id_game FOREIGN KEY(game_id) REFERENCES game (id)
                ON DELETE RESTRICT,
            CONSTRAINT fk_play_group_id_play_group FOREIGN KEY(group_id) REFERENCES play_group (id)
                ON DELETE SET NULL
        )
        """
    )
    op.execute(
        "INSERT INTO _play_rebuilt (id, user_id, game_id, played_at, duration_minutes, location, "
        "notes, cooperative, created_at, updated_at, group_id) "
        "SELECT id, user_id, game_id, played_at, duration_minutes, location, notes, cooperative, "
        "created_at, updated_at, group_id FROM play"
    )
    op.execute("DROP TABLE play")  # takes its indexes with it
    op.execute("ALTER TABLE _play_rebuilt RENAME TO play")
    op.create_index("ix_play_user_game", "play", ["user_id", "game_id"])
    op.create_index("ix_play_user_played_at", "play", ["user_id", "played_at"])
    op.create_index("ix_play_user_group", "play", ["user_id", "group_id"])


def _rebuild_on_sqlite(*, with_group: bool) -> None:
    """Rebuild ``player`` then ``play``, with the results copied aside and written back."""
    op.execute("CREATE TABLE _keep_play_result AS SELECT * FROM play_result")
    op.execute("DELETE FROM play_result")
    _rebuild_player_on_sqlite(with_group=with_group)
    _rebuild_play_on_sqlite()
    op.execute("INSERT INTO play_result SELECT * FROM _keep_play_result")
    op.execute("DROP TABLE _keep_play_result")


def upgrade() -> None:
    if _is_sqlite():
        _rebuild_on_sqlite(with_group=True)
        return
    op.add_column("player", sa.Column("group_id", sa.Integer(), nullable=True))
    op.create_foreign_key(
        FK_NAME, "player", "play_group", ["group_id"], ["id"], ondelete="SET NULL"
    )
    op.create_index(INDEX_NAME, "player", ["group_id"])


def downgrade() -> None:
    if _is_sqlite():
        _rebuild_on_sqlite(with_group=False)
        return
    op.drop_index(INDEX_NAME, table_name="player")
    op.drop_constraint(FK_NAME, "player", type_="foreignkey")
    op.drop_column("player", "group_id")
