"""Mark stream progress that only played on from a live watch.

``user_stream_state.began_live``: what is saved comes from a playback that
began on the broadcast while it was live and went on with its recording by
itself. Continue watching leaves such a row out; a watch of the finished stream
clears the mark. Existing rows were all saved from recordings: not marked.

It takes the place of ``user_live_watch`` (0038), which kept when a broadcast
was watched live and is dropped unused: what matters is how the playback of
the recording began, not how long after the live watch it played.

A plain ADD COLUMN: ``user_stream_state`` is not rebuilt.

Revision ID: 0039_stream_began_live
Revises: 0038_user_live_watch
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0039_stream_began_live"
down_revision: str | None = "0038_user_live_watch"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.drop_table("user_live_watch")
    with op.batch_alter_table("user_stream_state", schema=None) as batch_op:
        batch_op.add_column(
            sa.Column("began_live", sa.Boolean(), nullable=False, server_default="0")
        )


def downgrade() -> None:
    with op.batch_alter_table("user_stream_state", schema=None) as batch_op:
        batch_op.drop_column("began_live")
    op.create_table(
        "user_live_watch",
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("yt_id", sa.String(), nullable=False),
        sa.Column("watched_at", sa.DateTime(), nullable=False),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name="fk_user_live_watch_user_id_users",
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("user_id", "yt_id"),
    )
