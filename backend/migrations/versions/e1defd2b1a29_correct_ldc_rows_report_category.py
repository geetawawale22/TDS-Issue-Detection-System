"""TDS Category Report: the LDC category holds only TDS Not Deducted as per LDC

Rows whose LDC was applied correctly were filed there too, so the report's
Properly Deducted / Not Applicable counts differed from the Issues page. Saved
rows move to those two, as services/report_category.correct_ldc_category does.

Revision ID: e1defd2b1a29
Revises: a7d3e9c2f5b1
Create Date: 2026-12-29
"""
from typing import Sequence, Union

from alembic import op

revision: str = "e1defd2b1a29"
down_revision: Union[str, Sequence[str], None] = "a7d3e9c2f5b1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # As it stands now, then as analysed (raw_*).
    for prefix in ("", "raw_"):
        op.execute(f"""
            UPDATE report_lines SET
                {prefix}category = CASE
                    WHEN {prefix}status = 'insufficient' THEN 'other'
                    WHEN {prefix}deducted_amount > 0 AND COALESCE({prefix}status, '') <> 'skipped' THEN 'properly_deducted'
                    ELSE 'not_applicable' END,
                {prefix}applicable_amount = CASE
                    WHEN {prefix}deducted_amount <= 0 AND COALESCE({prefix}status, '') <> 'insufficient' THEN NULL
                    ELSE {prefix}applicable_amount END
            WHERE {prefix}category = 'ldc' AND COALESCE({prefix}status, '') NOT IN ('issue', 'corrected')
        """)


def downgrade() -> None:
    """Nothing to undo: the rows are filed again from the saved lines when analysed."""
