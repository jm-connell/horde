"""Remember the broadcasts a user watched while they were live.

``user_live_watch``: per user, one row for each broadcast they watched live,
with when. A live watch leaves nothing else (no position, no history entry);
the row only keeps the broadcast's recording, played straight afterwards, out
of Continue watching.
Deleting the account deletes them. A new table only, starting empty: ``videos``
is not rebuilt, so the tag and full-text triggers are untouched.

Revision ID: 0038_user_live_watch
Revises: 0037_rec_categories
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0038_user_live_watch"
down_revision: str | None = "0037_rec_categories"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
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


def downgrade() -> None:
    # The previous revision never reads the table; it is made again on upgrade.
    op.drop_table("user_live_watch")
