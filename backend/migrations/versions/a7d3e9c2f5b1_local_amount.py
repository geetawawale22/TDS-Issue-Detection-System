"""Add local_amount (SAP Local_Amount) to ledger lines, GL totals and tracked issues

Shown as the Local Amount column on the Issues, Open Issues and GL Ledger tabs,
and as a total above that column in the GL Ledger. Rows saved before this take
their document amount, which is the same figure for company-currency (INR)
documents; the stored totals are marked for a rebuild so the GL total appears.

Revision ID: a7d3e9c2f5b1
Revises: e2a7c4f9b1d3
Create Date: 2026-12-24
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a7d3e9c2f5b1"
down_revision: Union[str, Sequence[str], None] = "e2a7c4f9b1d3"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

TOTALS_INDEX = [
    "company_code", "posting_date", "gl_account", "section", "section_label",
    "sap_rate", "ldc_certificate", "ldc_rate", "ldc_expected_rate", "profit_center", "doc_type",
    "base_amount", "tds_amount", "rate_check_na", "has_open_issue",
]


def upgrade() -> None:
    op.add_column("ledger_lines", sa.Column("local_amount", sa.Numeric(18, 2), nullable=True))
    op.add_column("tracked_issues", sa.Column("local_amount", sa.Numeric(18, 2), nullable=True))
    op.add_column("ledger_totals", sa.Column("local_amount", sa.Numeric(20, 2), nullable=False, server_default="0"))
    # Each SAP line once: a second withholding row of the line keeps 0.
    op.execute("UPDATE ledger_lines SET local_amount = CASE WHEN is_primary_entry THEN amount ELSE 0 END")
    # The totals index also covers the new sum (16 columns, MySQL's limit).
    op.drop_index("ix_ledger_lines_totals", table_name="ledger_lines")
    op.create_index("ix_ledger_lines_totals", "ledger_lines", [*TOTALS_INDEX, "local_amount"])
    op.execute("UPDATE tracked_issues SET local_amount = document_amount")
    # Rebuilt when the backend starts (services/ledger_totals.rebuild_pending).
    op.execute("UPDATE stored_totals_state SET dirty = TRUE")


def downgrade() -> None:
    op.drop_index("ix_ledger_lines_totals", table_name="ledger_lines")
    op.create_index("ix_ledger_lines_totals", "ledger_lines", TOTALS_INDEX)
    op.drop_column("ledger_totals", "local_amount")
    op.drop_column("tracked_issues", "local_amount")
    op.drop_column("ledger_lines", "local_amount")
