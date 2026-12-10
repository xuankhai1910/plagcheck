"""checks.started_at: when a worker last claimed the check (PLAN M4 T5, sweeper).

Set from the database clock (``now()``) in the UPDATE that moves a check from ``queued`` to
``extracting``, again on every claim (a requeued check starts its clock afresh). Rows already
processing before this migration keep NULL: the sweeper falls back to ``created_at`` for them.
No index yet (DECISIONS 2026-12-10): add a partial one on ``status`` if the table grows.

Revision ID: 0002
Revises: 0001
Create Date: 2026-12-10
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | None = None
depends_on: str | None = None


def upgrade() -> None:
    op.add_column("checks", sa.Column("started_at", sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    op.drop_column("checks", "started_at")
