"""Index upload_rows by run and document

Marking an issue "Not an issue" (or undoing that) moves its row of the latest
analysis between Issues and Passed. The rows of one document are found by run
and document number; without this index MySQL reads every row of the run.

Only an index is added; no saved values change.

Revision ID: d8f2b4c6e1a3
Revises: c7e3a9f2b4d6
Create Date: 2026-12-16
"""
from typing import Sequence, Union

from alembic import op

revision: str = "d8f2b4c6e1a3"
down_revision: Union[str, Sequence[str], None] = "c7e3a9f2b4d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_index("ix_upload_rows_run_doc", "upload_rows", ["run_id", "doc_no"])


def downgrade() -> None:
    op.drop_index("ix_upload_rows_run_doc", table_name="upload_rows")
