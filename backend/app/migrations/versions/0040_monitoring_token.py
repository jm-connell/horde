"""The monitoring token: a read-only credential for dashboards.

``monitoring_tokens`` holds at most one row: the SHA-256 of the token, its
first characters (so Settings can tell which one is in use), when it was made
and when it was last accepted. A new table; nothing else changes.

Revision ID: 0040_monitoring_token
Revises: 0039_stream_began_live
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040_monitoring_token"
down_revision: str | None = "0039_stream_began_live"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "monitoring_tokens",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("token_hash", sa.String(), nullable=False),
        sa.Column("hint", sa.String(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("last_used_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
    )


def downgrade() -> None:
    op.drop_table("monitoring_tokens")
