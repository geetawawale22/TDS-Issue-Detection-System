"""A SAP line failing several rules is one issue, listing every type."""

from datetime import date
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.database import Base
from db.models import TrackedIssue
from services.issue_tracker import build_issue_key, manual_resolve, track_rule_run, tracked_issue_to_dict
from services.line_issues import combine_issues_per_line, issue_label, raised_as

PAN, MISSED, SECTION = "PAN Missing/Invalid — TDS Not Deducted", "Possible Missed TDS Deduction", "Wrong Section Applied"


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def _txn(line="001", tax_type="CI"):
    return SimpleNamespace(
        company_code="1001", fiscal_year="2026", doc_number="2510967340", line_item_number=line, posting_date=date(2026, 1, 7),
        withholding_tax_type=tax_type, withholding_tax_code="C1", doc_type="KR", vendor_code="V1", vendor_name="Vendor",
        vendor_pan=None, bill_amount=-1000.0, local_amount=-1000.0, debit_credit="H", profit_center=None, user_name=None,
        reversal_document=None, invoice_reference_document=None, invoice_reference_fiscal_year=None, tds_deducted_amount=0.0,
    )


def _issue(txn, category, severity="high"):
    return {"issueKey": build_issue_key(txn, category), "category": category, "severity": severity,
            "description": f"text of {category}", "baseAmount": -1000.0, "tdsAmount": 0.0}


def _run(db, *raised):
    """One analysis raising ``(txn, categories)``; returns its issues."""
    pairs = [(_issue(txn, category, "medium" if category == MISSED else "high"), txn) for txn, categories in raised for category in categories]
    issues, txns = combine_issues_per_line(db, [issue for issue, _ in pairs], [txn for _, txn in pairs])
    track_rule_run(
        db, issues=issues, issue_txns=txns, transactions=[txn for txn, _ in raised], user_id=None,
        source="upload", file_name="f", include_informational=False,
    )
    return issues


def _open(db):
    db.expire_all()
    return [(row.category, tracked_issue_to_dict(row)["otherCategories"]) for row in db.query(TrackedIssue).filter_by(status="open").order_by(TrackedIssue.id)]


def test_two_issues_on_a_line_are_one_with_both_types(db):
    issues = _run(db, (_txn(), [PAN, MISSED]))
    assert len(issues) == 1
    assert issue_label(issues[0]) == f"{PAN} | {MISSED}"
    assert issues[0]["severity"] == "high"
    assert issues[0]["description"] == f"{PAN}: text of {PAN} | {MISSED}: text of {MISSED}"
    assert _open(db) == [(PAN, [MISSED])]
    # Found by either type.
    assert [db.query(TrackedIssue).filter(raised_as([name])).count() for name in (PAN, MISSED, SECTION)] == [1, 1, 0]


def test_lines_and_withholding_rows_stay_separate(db):
    _run(db, (_txn("001"), [PAN]), (_txn("002"), [PAN, MISSED]), (_txn("002", "LI"), [PAN]))
    assert len(_open(db)) == 3


def test_the_line_stays_one_open_issue_as_its_types_change(db):
    for categories, expected in (
        ([PAN, MISSED], (PAN, [MISSED])), ([PAN], (PAN, [])), ([PAN, MISSED], (PAN, [MISSED])), ([MISSED], (MISSED, [])),
    ):
        _run(db, (_txn(), categories))
        assert _open(db) == [expected]
    assert db.query(TrackedIssue).count() == 1


@pytest.mark.parametrize("again", [[PAN, MISSED], [PAN], [MISSED]])
def test_a_line_resolved_by_a_user_stays_resolved_for_both(db, again):
    issues = _run(db, (_txn(), [PAN, MISSED]))
    manual_resolve(db, issues[0]["issueKey"], None, "checked", None)
    assert _run(db, (_txn(), again))[0]["status"] == "resolved"
    assert _open(db) == []


def test_a_new_problem_on_a_resolved_line_is_not_hidden(db):
    issues = _run(db, (_txn(), [PAN]))
    manual_resolve(db, issues[0]["issueKey"], None, "checked", None)
    _run(db, (_txn(), [PAN, SECTION]))
    assert _open(db) == [(SECTION, [])]
