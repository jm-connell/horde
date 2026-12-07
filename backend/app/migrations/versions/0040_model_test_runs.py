"""Keep the admin's model tests.

``model_test_runs``: one row per job, writing the test set from a sample of
the library or testing models for one setting, with its progress, cost,
estimate and error. Reports and the test set are files under the data folder.
A new table only, starting empty: ``videos`` is not rebuilt, so the tag and
full-text triggers are untouched.

Revision ID: 0040_model_test_runs
Revises: 0039_stream_began_live
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0040_model_test_runs"
down_revision: str | None = "0039_stream_began_live"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "model_test_runs",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column(
            "kind",
            sa.Enum(
                "test_set", "embedding", "background", "assistant", name="modeltestkind"
            ),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "queued",
                "running",
                "done",
                "failed",
                "cancelled",
                name="modelteststatus",
            ),
            nullable=False,
        ),
        sa.Column("models", sa.String(), nullable=False),
        sa.Column("judge_model", sa.String(), nullable=True),
        sa.Column("writer_model", sa.String(), nullable=True),
        sa.Column("sample_size", sa.Integer(), nullable=True),
        sa.Column("progress_step", sa.String(), nullable=False),
        sa.Column("progress_done", sa.Integer(), nullable=False),
        sa.Column("progress_total", sa.Integer(), nullable=False),
        sa.Column("cost_usd", sa.Float(), nullable=False),
        sa.Column("estimate_low_usd", sa.Float(), nullable=True),
        sa.Column("estimate_high_usd", sa.Float(), nullable=True),
        sa.Column("error", sa.String(), nullable=True),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("started_at", sa.DateTime(), nullable=True),
        sa.Column("finished_at", sa.DateTime(), nullable=True),
        sa.PrimaryKeyConstraint("id"),
        sqlite_autoincrement=True,
    )
    with op.batch_alter_table("model_test_runs", schema=None) as batch_op:
        batch_op.create_index(
            batch_op.f("ix_model_test_runs_status"), ["status"], unique=False
        )


def downgrade() -> None:
    with op.batch_alter_table("model_test_runs", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_model_test_runs_status"))
    op.drop_table("model_test_runs")
