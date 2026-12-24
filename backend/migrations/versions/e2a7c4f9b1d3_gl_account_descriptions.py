"""Add gl_account_descriptions (GL Ledger shows each GL's SAP description)

One row per GL account with SAP's GL_Account_Description, filled by each
analysis run. Lines saved before this have no description: it appears after
the next SAP pull or re-analysis.

Revision ID: e2a7c4f9b1d3
Revises: d8f2b4c6e1a3
Create Date: 2026-12-23
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e2a7c4f9b1d3"
down_revision: Union[str, Sequence[str], None] = "d8f2b4c6e1a3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gl_account_descriptions",
        sa.Column("gl_account", sa.String(30), primary_key=True),
        sa.Column("description", sa.String(255), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("gl_account_descriptions")
