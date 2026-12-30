"""Add user_name (SAP user who posted the document) to tracked issues

Shown as the User Name column on Open Issues, the GL Ledger issues and the
issue status report. Issues saved before this stay blank until a later run
raises them again. Ledger lines and report rows keep it in their saved JSON,
so they need no column.

Revision ID: b6e1c8d4a2f7
Revises: 551109f32961
Create Date: 2026-12-30
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b6e1c8d4a2f7"
down_revision: Union[str, Sequence[str], None] = "551109f32961"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("tracked_issues", sa.Column("user_name", sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column("tracked_issues", "user_name")
