"""Recommended: categories made under the old grouping are made again.

``rec_categories`` holds each user's category chips. Until now every watch
was put in one of at most six groups, so a chip could be a group of leftover
watches with no subject; a group was taken for any stored row whose centre
had a plain cosine of 0.8 with its own, which the centres of unrelated
interests reach on the usual embed models, so a row and its name passed to
other videos; and such a name was then kept. A chip could also be named from
tags and title words, and now only a chat model names one. The rules changed
(ADR 0050). Rows made under the old ones are deleted, so none of their names
stays on a chip. They are derived from the watch history: the worker's next
naming pass (minutes after the server starts) makes them again.

Data only: no table is changed.

Revision ID: 0041_reset_rec_categories
Revises: 0040_monitoring_token
"""

from collections.abc import Sequence

from alembic import op

revision: str = "0041_reset_rec_categories"
down_revision: str | None = "0040_monitoring_token"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("DELETE FROM rec_categories")


def downgrade() -> None:
    # Nothing to put back: the previous revision makes its own rows again.
    pass
