"""Download jobs keep a video's views, length and date.

The queue shows them. The list of a playlist or channel has them for every video,
so they need no request of their own.

Revision ID: 0044_download_job_facts
Revises: 0043_download_queue_rank
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0044_download_job_facts"
down_revision: str | None = "0043_download_queue_rank"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("download_jobs") as batch_op:
        batch_op.add_column(sa.Column("view_count", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("duration_sec", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("posted_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    # The columns stay, as in 0043: the previous revision never reads them.
    pass
