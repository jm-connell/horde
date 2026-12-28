"""Download jobs can be put in another order.

``download_jobs.queue_rank`` is a job's place in the queue once it, or one it
traded places with, was moved. NULL means its id: the order it was queued in.

Revision ID: 0043_download_queue_rank
Revises: 0042_reset_rec_categories
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0043_download_queue_rank"
down_revision: str | None = "0042_reset_rec_categories"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("download_jobs") as batch_op:
        batch_op.add_column(sa.Column("queue_rank", sa.Integer(), nullable=True))


def downgrade() -> None:
    # The column stays: dropping it would rebuild the table without its
    # AUTOINCREMENT, and the previous revision never reads it.
    pass
