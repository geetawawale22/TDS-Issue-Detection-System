"""Not an Issue: a user marks a raised issue as wrong; the line counts as passed (2026-12-16)."""

import json
from types import SimpleNamespace

import pytest

from api.issues import _mark_corrected_rows
from db.models import RuleRun, UploadRow
from services.correction_register import (
    CorrectionError,
    create_group,
    group_amounts,
    group_to_dict,
    mark_not_an_issue,
    undo_group,
    users_by_id,
)
from tests.test_corrections import ISSUE, _row, _tracked, _user, db  # noqa: F401 - fixture


def _upload_row(db, issues, status="issue"):
    db.add(RuleRun(id=1, source="upload", company_codes="1001"))
    db.flush()
    data = {"status": status, "reason": "Wrong TDS rate", "reportCategory": "short", "docNo": ISSUE["docNo"], "issues": issues}
    row = UploadRow(
        run_id=1, seq=1, company_code="1001", status=status, tds_deducted=True, report_category="short",
        issue_tab="short", doc_no=ISSUE["docNo"], section_keys="", has_section=False,
        issue_severities="|high|", issue_statuses="|open|", data=json.dumps(data),
    )
    db.add(row)
    db.commit()
    return row


def _issue(key, status="open"):
    return {"issueKey": key, "status": status, "severity": "high", "category": "Wrong TDS rate"}


def test_marks_issue_resolved_records_the_user_and_moves_the_row_to_passed(db):
    maker = _user(db, 1)
    tracked = _tracked(db)
    upload = _upload_row(db, [_issue("K1")])

    group = mark_not_an_issue(db, maker, ISSUE, "Interest is below the threshold", tracked)

    db.refresh(tracked)
    assert tracked.status == "resolved" and tracked.resolution_type == "NOT_AN_ISSUE"
    assert tracked.resolved_by == maker.id
    assert "Not an issue — marked by User 1" in tracked.resolution_note
    assert "Interest is below the threshold" in tracked.resolution_note

    # Takes effect at once, nothing left to reconcile, and listed with its maker.
    assert group.method == "NOT_AN_ISSUE" and group.status == "approved"
    assert group_amounts(group)["unreconciledAmount"] == 0
    shown = group_to_dict(group, users_by_id(db, [group]), maker)
    assert shown["createdBy"]["name"] == "User 1" and shown["remarks"] == "Interest is below the threshold"
    assert shown["canUndo"] is True and shown["canReview"] is False

    db.refresh(upload)
    data = json.loads(upload.data)
    assert upload.status == "passed" and upload.issue_tab is None
    assert data["status"] == "passed" and data["resolutionType"] == "NOT_AN_ISSUE"
    assert data["originalReason"] == "Wrong TDS rate"
    assert data["issues"][0]["status"] == "resolved"


def test_row_stays_an_issue_while_another_issue_on_it_is_open(db):
    maker = _user(db, 1)
    tracked = _tracked(db)
    upload = _upload_row(db, [_issue("K1"), _issue("K2")])
    mark_not_an_issue(db, maker, ISSUE, "Not applicable", tracked)
    db.refresh(upload)
    assert upload.status == "issue"
    assert [issue["status"] for issue in json.loads(upload.data)["issues"]] == ["resolved", "open"]


def test_reason_is_required_and_a_second_resolution_is_refused(db):
    maker = _user(db, 1)
    tracked = _tracked(db)
    with pytest.raises(CorrectionError):
        mark_not_an_issue(db, maker, ISSUE, "  ", tracked)
    create_group(db, maker, ISSUE, "DIFFERENCE_ONLY", None, [_row("5100000001", "ADDITIONAL_DEDUCTION", 1000)], tracked)
    with pytest.raises(CorrectionError) as error:
        mark_not_an_issue(db, maker, ISSUE, "Wrong flag", tracked)
    assert error.value.status_code == 409


def test_maker_can_undo_and_the_issue_and_row_open_again(db):
    maker = _user(db, 1)
    tracked = _tracked(db)
    upload = _upload_row(db, [_issue("K1")])
    group = mark_not_an_issue(db, maker, ISSUE, "Wrong flag", tracked)

    assert undo_group(db, maker, group, "Marked by mistake") is True
    db.refresh(tracked)
    db.refresh(upload)
    assert tracked.status == "open" and tracked.resolution_type is None
    data = json.loads(upload.data)
    assert upload.status == "issue" and upload.issue_tab == "short"
    assert data["status"] == "issue" and data["reason"] == "Wrong TDS rate"
    assert data["issues"][0]["status"] == "open"


def test_another_accountant_cannot_undo(db):
    maker, other = _user(db, 1), _user(db, 2)
    group = mark_not_an_issue(db, maker, ISSUE, "Wrong flag", _tracked(db))
    with pytest.raises(CorrectionError):
        undo_group(db, other, group, "No")


def test_a_later_run_shows_the_line_as_passed():
    txn = SimpleNamespace()
    row = {"status": "issue", "reason": "Wrong TDS rate"}
    issue = {"status": "resolved", "resolutionType": "NOT_AN_ISSUE", "resolutionNote": "Not an issue — marked by User 1", "severity": "high"}
    assert _mark_corrected_rows([issue], [txn], [txn], [row]) == 1
    assert row["status"] == "passed" and row["reason"].startswith("Not an issue")

    matched = {"status": "issue", "reason": "Wrong TDS rate"}
    _mark_corrected_rows([{**issue, "resolutionType": "MANUAL"}], [txn], [txn], [matched])
    assert matched["status"] == "corrected"


def test_a_later_run_keeps_the_issue_resolved_as_not_an_issue():
    from datetime import date

    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker

    from api.issues import _transaction_issue
    from db.database import Base
    from db.models import TrackedIssue
    from rules.tds_rule_engine import TDSIssue
    from rules.transaction_model import Transaction
    from services.issue_tracker import track_rule_run

    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    txn = Transaction(
        doc_number="2510724369", doc_type="KR", posting_date=date(2025, 10, 27), company_code="1001",
        fiscal_year="2026", line_item_number="1", vendor_code="DIS02167AB", vendor_pan="ABKPP6288N",
        bill_amount=22672.74, basic_amount=22672.74, tds_deducted_amount=0,
    )

    def run():
        issue = _transaction_issue(1, txn, TDSIssue("Possible Missed TDS Deduction", "Interest: 194A at 10%", "medium", expected_rate=10.0))
        track_rule_run(
            session, issues=[issue], issue_txns=[txn], transactions=[txn], user_id=None,
            source="upload", file_name="test.csv", include_informational=False,
        )
        return issue

    run()
    saved = session.query(TrackedIssue).one()
    saved.status, saved.resolution_type, saved.resolution_note = "resolved", "NOT_AN_ISSUE", "Not an issue — marked by User 1"
    session.commit()

    issue = run()
    session.refresh(saved)
    assert saved.status == "resolved" and saved.resolution_type == "NOT_AN_ISSUE"
    assert issue["status"] == "resolved" and issue["resolutionType"] == "NOT_AN_ISSUE"
    session.close()
