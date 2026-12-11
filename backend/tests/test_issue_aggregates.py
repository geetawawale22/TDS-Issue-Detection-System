"""Issue counts worked out in the database: Dashboard, Open Issues cards, Issue Status report."""

import json
from datetime import date, datetime, timedelta

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import tracked_issues
from db.database import Base
from db.models import RuleRun, TrackedIssue, User
from services.category_report import ReportFilters
from services.issue_status_report import issue_status_months, issue_status_rows, issue_status_summary

ADMIN = User(id=1, role="admin")
TODAY = date.today()


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(RuleRun(id=1, source="upload"))
    ages = [5, 45, 75, 120, 400]
    for index in range(20):
        posted = TODAY - timedelta(days=ages[index % 5])
        resolved = index % 4 == 0
        session.add(TrackedIssue(
            issue_key=f"k{index}", company_code="1001" if index % 2 else "1079", fiscal_year="2026", doc_no=f"D{index:02d}",
            category=["Short TDS Deducted", "Wrong TDS Rate"][index % 2], report_category=["short", "other"][index % 2],
            severity=["high", "medium"][index % 2], vendor_code=f"V{index % 3}", vendor_name=f"Vendor {index % 3}" if index % 3 else None,
            section=["194C", None][index % 2], posting_date=posted if index else None, tds_amount=index % 3, tax_impact=-10 * index,
            status="resolved" if resolved else "open", resolved_at=datetime.combine(posted, datetime.min.time()) + timedelta(days=10) if resolved else None,
            remaining_shortfall=3 if index == 5 else None, correction_docs=json.dumps([{"docNo": "X"}]) if index == 6 else "[]" if index == 7 else None,
            first_seen_run_id=1 if index > 10 else None,
        ))
    session.commit()
    yield session
    session.close()


def _dashboard(db, **values):
    return tracked_issues.dashboard(**{
        "company_code": "", "financial_year": "", "date_from": None, "date_to": None, "month": "", "vendor_code": "",
        "vendor_name": "", "section": "", "issue_type": "", "tds": "", **values,
    }, current_user=ADMIN, db=db)


def test_dashboard_cells_add_up_to_the_issues(db):
    data = _dashboard(db)
    assert sum(cell["count"] for cell in data["cells"]) == 20
    assert sum(cell["count"] for cell in data["cells"] if cell["status"] == "resolved") == 5
    assert sum(cell["partlyCorrected"] for cell in data["cells"]) == 1
    assert sum(cell["count"] for cell in data["cells"] if cell["month"] is None) == 1
    # A vendor without a name is shown by its code.
    assert {row["vendor"]: row["count"] for row in data["topVendors"]} == {"V0": 7, "Vendor 1": 7, "Vendor 2": 6}


def test_dashboard_filters(db):
    def total(**values):
        return sum(cell["count"] for cell in _dashboard(db, **values)["cells"])

    assert total(company_code="1001") == 10
    assert total(tds="deducted") + total(tds="not_deducted") == 20
    assert total(vendor_name="V0") == total(vendor_code="V0") == 7
    assert total(section="194C") == total(issue_type="Short TDS Deducted") == 10
    assert total(date_from=TODAY - timedelta(days=60)) == 7  # dated issues only
    options = tracked_issues.dashboard_options("", "", ADMIN, db)
    assert options["open"] == 15
    assert options["sections"] == ["194C"]
    assert [vendor["vendorCode"] for vendor in options["vendors"]] == ["V0", "V1", "V2"]


def test_dashboard_search(db):
    def total(search):
        return sum(cell["count"] for cell in _dashboard(db, search=search)["cells"])

    assert total("d07") == 1  # doc no, any case
    assert total("vendor 2") == 6  # vendor name
    assert total("V0") == 7  # vendor code (V0 has no name)
    assert total("194") == 10  # section
    assert total("wrong tds") == 10  # issue type
    assert total("  ") == 20  # blank = no search
    assert total("nothing like this") == 0
    assert sum(cell["count"] for cell in _dashboard(db, search="vendor", company_code="1001")["cells"]) == sum(
        1 for i in range(20) if i % 2 and i % 3)  # combines with the other filters


def test_issue_status_report_page_search(db):
    def count(page_search, **view):
        return issue_status_rows(db, ReportFilters(search=page_search), **view)["total"]

    assert issue_status_summary(db, ReportFilters(search="vendor 2"))["totals"]["count"] == 6
    assert count("d07") == 1
    assert count("") == 20
    assert count("vendor 2", search="d05") == 1  # with the viewer's own search
    assert count("vendor 2", search="d07") == 0


def test_open_issue_cards(db):
    bar = tracked_issues._BarFilters([], [], [], [], [], [], None, None, "")
    cards = tracked_issues.tracked_issue_summary("", "", bar, ADMIN, db)
    issues = db.query(TrackedIssue).filter(TrackedIssue.status == "open").all()
    assert (cards["open"], cards["resolved"], cards["partlyCorrected"]) == (15, 5, 1)
    assert cards["openTaxImpact"] == sum(float(issue.tax_impact) for issue in issues)
    assert cards["openTdsDeducted"] == sum(1 for issue in issues if issue.tds_amount)
    assert cards["openHigh"] + cards["openMedium"] == 15
    assert cards["openNewInLatestRun"] == sum(1 for issue in issues if issue.first_seen_run_id == 1)
    assert sum(cards["openByIssueTab"].values()) == 15


def test_issue_status_report(db):
    summary = issue_status_summary(db, ReportFilters())
    totals = summary["totals"]
    assert (totals["count"], totals["open"], totals["partial"], totals["resolved"]) == (20, 13, 2, 5)
    issues = db.query(TrackedIssue).filter(TrackedIssue.status == "open").all()
    # A partly corrected issue counts what is left of it.
    assert totals["pendingImpact"] == sum(3 if issue.remaining_shortfall is not None else abs(float(issue.tax_impact)) for issue in issues)
    assert totals["oldestOpen"] == 400
    buckets = {row["id"]: row["open"] + row["partial"] for row in summary["ageRows"]}
    assert buckets == {"0-30": 3, "31-60": 3, "61-90": 3, "91-180": 3, "180+": 3}
    # A resolved issue's age stops at its resolution (10 days).
    assert {row["id"]: row["resolved"] for row in summary["ageRows"]}["0-30"] == 4

    rows = issue_status_rows(db, ReportFilters(), tab="partial")
    assert [row["docNo"] for row in rows["items"]] == ["D06", "D05"] and rows["total"] == 2
    assert issue_status_rows(db, ReportFilters(), age="180+", search="vendor 1")["total"] == 1  # the other one was resolved after 10 days
    page = issue_status_rows(db, ReportFilters(), sort="docNo", descending=True, page=2, page_size=5, totals=False)
    assert [row["docNo"] for row in page["items"]] == ["D14", "D13", "D12", "D11", "D10"]
    assert [row["serial"] for row in page["items"]] == [6, 7, 8, 9, 10] and "total" not in page
    assert sum(month["count"] for month in issue_status_months(db, ReportFilters(), "all", "", "")) == 19
    assert issue_status_rows(db, ReportFilters(basis="billDate", period_from=TODAY))["total"] == 0  # no bill date on issues
