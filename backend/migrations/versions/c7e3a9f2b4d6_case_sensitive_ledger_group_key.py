"""Compare ledger group keys exactly (case-sensitive)

A group key is "company|fiscal year|anchor", and the anchor can be free text
from SAP's Assignment field. The code tells keys apart exactly ("Advance" and
"ADVANCE" are two groups), but the columns used MySQL's default
case-insensitive collation, which treats them as one value. Rebuilding the
groups then inserted a key the unique index on ledger_groups.group_key already
held under another spelling, and the analysis failed with a duplicate-entry
error. With a binary collation the database compares keys the way the code
does.

Only the collation changes; no saved values change. Going from
case-insensitive to exact comparison cannot create duplicates, so the upgrade
cannot fail on existing rows.

Revision ID: c7e3a9f2b4d6
Revises: b6d1f3a8c2e5
Create Date: 2026-12-11
"""
from typing import Sequence, Union

from alembic import op

revision: str = "c7e3a9f2b4d6"
down_revision: Union[str, Sequence[str], None] = "b6d1f3a8c2e5"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_TABLES = ("ledger_lines", "ledger_groups")


def upgrade() -> None:
    if op.get_bind().dialect.name != "mysql":
        return
    for table in _TABLES:
        op.execute(
            f"ALTER TABLE {table} MODIFY group_key VARCHAR(200) "
            "CHARACTER SET utf8mb4 COLLATE utf8mb4_bin NOT NULL"
        )


def downgrade() -> None:
    # Back to the table's default (case-insensitive) collation. This fails if
    # ledger_groups now holds keys that differ only in case; remove or merge
    # those groups first.
    if op.get_bind().dialect.name != "mysql":
        return
    for table in _TABLES:
        op.execute(f"ALTER TABLE {table} MODIFY group_key VARCHAR(200) NOT NULL")
