"""Stored totals and indexes, so pages stay fast with lakhs of lines

New tables hold totals worked out from the saved lines (ledger_totals,
ledger_vendor_totals, report_lines); stored_totals_state says which companies
have them. They start empty: the backend fills them in the background the
first time it starts after this migration. New indexes let cards, counts and
page order be read without the wide rows.

On MySQL each statement commits on its own, so the migration only does what is
not there yet: if it is interrupted, run it again.

Revision ID: f4c8e1a7b2d9
Revises: e2b7c4d9f1a6
Create Date: 2026-12-02
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f4c8e1a7b2d9"
down_revision: Union[str, Sequence[str], None] = "e2b7c4d9f1a6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

INDEXES = [
    ("ix_tracked_issues_status_seen", "tracked_issues", ["status", "last_seen_at", "id"]),
    ("ix_tracked_issues_cards", "tracked_issues", [
        "status", "posting_date", "company_code", "severity", "report_category",
        "tds_amount", "tax_impact", "remaining_shortfall", "first_seen_run_id",
    ]),
    ("ix_tracked_issues_dashboard", "tracked_issues", [
        "posting_date", "company_code", "status", "severity", "section",
        "category", "vendor_code", "vendor_name", "tds_amount", "remaining_shortfall",
    ]),
    ("ix_ledger_lines_group_date", "ledger_lines", ["group_key", "posting_date", "company_code"]),
    ("ix_ledger_lines_vendor_date", "ledger_lines", ["vendor_code", "posting_date"]),
    ("ix_ledger_lines_vendor_name", "ledger_lines", ["vendor_name", "vendor_code"]),
    ("ix_ledger_lines_vendor_pan", "ledger_lines", ["vendor_pan"]),
    ("ix_ledger_lines_totals", "ledger_lines", [
        "company_code", "posting_date", "gl_account", "section", "section_label",
        "sap_rate", "ldc_certificate", "ldc_rate", "ldc_expected_rate", "profit_center", "doc_type",
        "base_amount", "tds_amount", "rate_check_na", "has_open_issue",
    ]),
    ("ix_ledger_lines_vendor_totals", "ledger_lines", ["company_code", "posting_date", "vendor_code", "vendor_name", "tds_amount"]),
    ("ix_ledger_lines_open_issue", "ledger_lines", ["has_open_issue", "company_code", "fiscal_year", "doc_no"]),
    ("ix_ledger_groups_page", "ledger_groups", [
        "status", "anchor_doc", "id", "open_item", "company_code", "min_posting_date", "max_posting_date",
    ]),
    ("ix_upload_rows_page", "upload_rows", [
        "run_id", "seq", "company_code", "posting_date", "status", "tds_deducted", "issue_tab", "report_category",
    ]),
]
# Covered by the first columns of a new index.
REPLACED = [
    ("ix_upload_rows_run_seq", "upload_rows", ["run_id", "seq"]),
    ("ix_ledger_lines_group_key", "ledger_lines", ["group_key"]),
]


def _tables() -> set[str]:
    return set(sa.inspect(op.get_bind()).get_table_names())


def _indexes(table: str) -> set[str]:
    return {index["name"] for index in sa.inspect(op.get_bind()).get_indexes(table)}


def _create_indexes(table: str, indexes: list[tuple[str, list[str]]]) -> None:
    present = _indexes(table)
    for name, columns in indexes:
        if name not in present:
            op.create_index(name, table, columns)


def upgrade() -> None:
    tables = _tables()
    if "ledger_totals" not in tables:
        op.create_table(
            "ledger_totals",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("company_code", sa.String(10), nullable=False, server_default=""),
            sa.Column("month", sa.Integer(), nullable=True),
            sa.Column("gl_account", sa.String(30), nullable=True),
            sa.Column("section", sa.String(100), nullable=True),
            sa.Column("section_label", sa.String(150), nullable=True),
            sa.Column("sap_rate", sa.Numeric(9, 4), nullable=True),
            sa.Column("ldc_certificate", sa.String(100), nullable=True),
            sa.Column("ldc_rate", sa.Numeric(9, 4), nullable=True),
            sa.Column("ldc_expected_rate", sa.Numeric(9, 4), nullable=True),
            sa.Column("profit_center", sa.String(50), nullable=True),
            sa.Column("doc_type", sa.String(10), nullable=True),
            sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("base_amount", sa.Numeric(20, 2), nullable=False, server_default="0"),
            sa.Column("tds_amount", sa.Numeric(20, 2), nullable=False, server_default="0"),
            sa.Column("deducted_rows", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("matched_rows", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("mismatched_rows", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("checked_base", sa.Numeric(20, 2), nullable=False, server_default="0"),
            sa.Column("checked_tds", sa.Numeric(20, 2), nullable=False, server_default="0"),
            sa.Column("issue_rows", sa.Integer(), nullable=False, server_default="0"),
        )
    if "ledger_vendor_totals" not in tables:
        op.create_table(
            "ledger_vendor_totals",
            sa.Column("id", sa.Integer(), primary_key=True),
            sa.Column("company_code", sa.String(10), nullable=False, server_default=""),
            sa.Column("month", sa.Integer(), nullable=True),
            sa.Column("vendor_code", sa.String(50), nullable=True),
            sa.Column("vendor_name", sa.String(255), nullable=True),
            sa.Column("row_count", sa.Integer(), nullable=False, server_default="0"),
            sa.Column("deducted_rows", sa.Integer(), nullable=False, server_default="0"),
        )
    if "report_lines" not in tables:
        op.create_table(
            "report_lines",
            sa.Column("line_id", sa.Integer(), primary_key=True, autoincrement=False),
            sa.Column("company_code", sa.String(10), nullable=False, server_default=""),
            sa.Column("fiscal_year", sa.String(10), nullable=False, server_default=""),
            sa.Column("doc_no", sa.String(50), nullable=False),
            sa.Column("line_item", sa.String(20), nullable=False, server_default=""),
            sa.Column("posting_date", sa.Date(), nullable=True),
            sa.Column("bill_date", sa.Date(), nullable=True),
            sa.Column("vendor_code", sa.String(50), nullable=True),
            sa.Column("vendor_name", sa.String(255), nullable=True),
            sa.Column("section", sa.String(100), nullable=True),
            sa.Column("raw_category", sa.String(30), nullable=True),
            sa.Column("raw_status", sa.String(20), nullable=True),
            sa.Column("correction_of", sa.String(50), nullable=True),
            sa.Column("category", sa.String(30), nullable=False, server_default="other"),
            sa.Column("status", sa.String(20), nullable=True),
            sa.Column("base_amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
            sa.Column("applicable_amount", sa.Numeric(18, 2), nullable=True),
            sa.Column("deducted_amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
            sa.Column("raw_applicable_amount", sa.Numeric(18, 2), nullable=True),
            sa.Column("raw_deducted_amount", sa.Numeric(18, 2), nullable=False, server_default="0"),
            sa.Column("counted", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("search_text", sa.Text(), nullable=True),
        )
    if "stored_totals_state" not in tables:
        op.create_table(
            "stored_totals_state",
            sa.Column("company_code", sa.String(10), primary_key=True),
            sa.Column("dirty", sa.Boolean(), nullable=False, server_default=sa.true()),
            sa.Column("refreshed_at", sa.DateTime(timezone=True), nullable=True),
        )
    _create_indexes("ledger_totals", [("ix_ledger_totals_company_month", ["company_code", "month"])])
    _create_indexes("ledger_vendor_totals", [
        ("ix_ledger_vendor_totals_company_month", ["company_code", "month"]),
        ("ix_ledger_vendor_totals_vendor", ["vendor_code"]),
    ])
    _create_indexes("report_lines", [
        ("ix_report_lines_totals", [
            "posting_date", "company_code", "category", "status", "counted",
            "section", "base_amount", "applicable_amount", "deducted_amount",
        ]),
        ("ix_report_lines_page", ["category", "posting_date", "doc_no", "line_item", "line_id", "company_code"]),
        ("ix_report_lines_identity", ["company_code", "doc_no"]),
        ("ix_report_lines_vendor", ["vendor_code", "vendor_name"]),
        ("ix_report_lines_correction", ["correction_of"]),
    ])
    for name, table, columns in INDEXES:
        _create_indexes(table, [(name, columns)])
    for name, table, _ in REPLACED:
        if name in _indexes(table):
            op.drop_index(name, table_name=table)


def downgrade() -> None:
    for name, table, columns in REPLACED:
        _create_indexes(table, [(name, columns)])
    for name, table, _ in INDEXES:
        if name in _indexes(table):
            op.drop_index(name, table_name=table)
    for table in ("stored_totals_state", "report_lines", "ledger_vendor_totals", "ledger_totals"):
        if table in _tables():
            op.drop_table(table)
