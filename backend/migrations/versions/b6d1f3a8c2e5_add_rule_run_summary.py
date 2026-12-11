"""Keep each run's summary, so the latest analysis loads from the server

rule_runs.summary holds the totals, LDC utilization and FY the browser shows
for a run; with the run's saved rows (upload_rows) the latest analysis loads
after a sign-in, on another machine, or after a scheduled pull.

Revision ID: b6d1f3a8c2e5
Revises: a9d2e6f1c4b8
Create Date: 2026-12-11
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b6d1f3a8c2e5"
down_revision: Union[str, Sequence[str], None] = "a9d2e6f1c4b8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("rule_runs", sa.Column("summary", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("rule_runs", "summary")
