"""SAP user_name is carried to the Issues rows, Open Issues, GL Ledger lines and reports."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.issues import _transaction_issue, _transaction_validation_row, ledger_event
from api.ledger import _event
from db.database import Base
from db.models import LedgerLine, TrackedIssue
from ingestion.sap_translator import build_transactions_from_sap_export
from rules.tds_rule_engine import TDSIssue
from services.category_report import ReportFilters, category_rows
from services.issue_status_report import issue_status_rows
from services.issue_tracker import track_rule_run
from services.ledger_store import save_run_lines
from services.tds_case_builder import classify_event

ROW = {
    "Company_Code": "1001", "Fiscal_Year": "2026", "Document_Number": "3190024299", "Line_Item": "001",
    "Document_Type": "RE", "Posting_Date": "2026-01-07", "Vendor_Number": "V1", "Vendor_Name": "Vendor One",
    "Vendor_PAN": "AAACV1234F", "Local_Amount": -19706, "Debit_Credit": "H",
    "Withholding_Tax_Base_Amount": -16700, "Withholding_Tax_Amount": 0,
    "withholding_tax_type": "CP", "withholding_tax_code": "C1", "tds_rate": 2,
    "tds_description": "Cont. Cos - 2%-New Sec-393(1)6(i)",
}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _txn(**values):
    return build_transactions_from_sap_export([{**ROW, **values}])[0]


def _track(db, txn):
    issue = _transaction_issue(1, txn, TDSIssue("TDS Not Deducted — Amount Zero", "No TDS", "high", expected_rate=2.0))
    track_rule_run(
        db, issues=[issue], issue_txns=[txn], transactions=[txn], user_id=None,
        source="upload", file_name="test.csv", include_informational=False,
    )
    return issue


@pytest.mark.parametrize("header, value, expected", [
    ("user_name", "MAHFI01", "MAHFI01"), ("User_Name", " MAHFI01 ", "MAHFI01"), ("USER NAME", "MAHFI01", "MAHFI01"),
    ("user_name", 23012345.0, "23012345"), ("user_name", "", None),
])
def test_user_name_is_read_from_the_data(header, value, expected):
    assert _txn(**{header: value}).user_name == expected


def test_file_without_the_column_still_loads():
    assert _txn().user_name is None


def test_open_issue_keeps_the_user_and_older_ones_are_filled_in(db):
    assert _track(db, _txn())["userName"] is None
    assert db.query(TrackedIssue).one().user_name is None

    # The same line pulled again, now with the new column.
    assert _track(db, _txn(user_name="MAHFI01"))["userName"] == "MAHFI01"
    [item] = issue_status_rows(db, ReportFilters(), sort="userName")["items"]
    assert item["userName"] == "MAHFI01"

    # A later file without it does not blank it.
    _track(db, _txn())
    assert db.query(TrackedIssue).one().user_name == "MAHFI01"


def test_gl_ledger_line_and_category_report_show_the_user(db):
    for user in (None, "MAHFI01"):  # saved before the column, then pulled again
        txn = _txn(user_name=user)
        event_type = classify_event(txn)
        report = {**_transaction_validation_row(txn, "passed", "ok", 1), "reportCategory": "not_applicable"}
        save_run_lines(db, 1, [(txn, event_type, ledger_event(txn, event_type, None))], reports={id(txn): report})
    db.commit()

    assert _event(db.query(LedgerLine).one(), {})["userName"] == "MAHFI01"
    [row] = category_rows(db, ReportFilters())["items"]
    assert row["userName"] == "MAHFI01"
