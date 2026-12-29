"""TDS Category Report from saved lines: the issue history decides open vs resolved."""

import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api.issues import ledger_event
from db.database import Base
from db.models import LedgerLine, ReportLine, StoredTotalsState, TrackedIssue
from ingestion.sap_translator import build_transactions_from_sap_export
from services.category_report import ReportFilters, category_rows, category_summary, lines_without_report
from services.ledger_store import refresh_document_state, refresh_issue_state, save_run_lines
from services.tds_case_builder import classify_event


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


ROW = {
    "Company_Code": "1001", "Fiscal_Year": "2026", "Document_Number": "3190024299", "Line_Item": "001",
    "Document_Type": "RE", "Posting_Date": "2026-01-07", "Vendor_Number": "V1", "Vendor_Name": "Vendor One",
    "Vendor_PAN": "AAACV1234F", "Local_Amount": -19706, "Debit_Credit": "H",
    "Withholding_Tax_Base_Amount": -16700, "Withholding_Tax_Amount": 0,
    "withholding_tax_type": "CP", "withholding_tax_code": "C1", "tds_rate": 2,
    "tds_description": "Cont. Cos - 2%-New Sec-393(1)6(i)",
}

REPORT = {
    "status": "issue", "reportCategory": "not_deducted", "docNo": "3190024299", "lineItem": "001",
    "companyCode": "1001", "postingDate": "2026-01-07", "tdsAmount": 0, "baseAmount": -16700,
    "applicableAmount": 334.0, "issueCategory": "TDS Not Deducted — Amount Zero", "reason": "TDS Not Deducted",
}


def _save(db, report):
    txns = build_transactions_from_sap_export([ROW])
    items = [(txn, classify_event(txn), ledger_event(txn, classify_event(txn), None)) for txn in txns]
    save_run_lines(db, 1, items, reports={id(txns[0]): report})


def _issue(db, **values):
    db.add(TrackedIssue(
        issue_key="k1", company_code="1001", fiscal_year="2026", doc_no="3190024299", line_item="001",
        category="TDS Not Deducted — Amount Zero", **values,
    ))
    db.commit()


def _rows(db, **options):
    return category_rows(db, ReportFilters(company_codes=["1001"]), **options)["items"]


def _counts(db):
    return {c["id"]: c["count"] for c in category_summary(db, ReportFilters())["categories"] if c["count"]}


def test_saved_issue_row_stays_in_its_category_while_open(db):
    _save(db, REPORT)
    _issue(db, status="open")
    refresh_issue_state(db, ["1001"])
    rows = _rows(db)
    assert [(r["status"], r["reportCategory"]) for r in rows] == [("issue", "not_deducted")]
    assert db.query(LedgerLine).one().report_category == "not_deducted"
    assert _counts(db) == {"not_deducted": 1}


def test_issue_resolved_by_a_later_correction_moves_to_resolved(db):
    _save(db, REPORT)
    docs = [{"docNo": "5100000001", "tdsEffect": 334.0, "postingDate": "2026-01-20"}]
    _issue(db, status="resolved", resolution_type="CORRECTION_POSTED", correction_docs=json.dumps(docs))
    refresh_issue_state(db, ["1001"])
    row = _rows(db, tab="resolved")[0]
    assert row["status"] == "corrected"
    assert row["reportCategory"] == "resolved"
    assert row["resolvedFrom"] == "not_deducted"
    assert row["reportTdsAmount"] == 334.0
    assert row["linkedDoc"] == "5100000001"
    resolved = next(c for c in category_summary(db, ReportFilters())["categories"] if c["id"] == "resolved")
    assert (resolved["count"], resolved["resolved"], resolved["deducted"], resolved["difference"]) == (1, 1, 334.0, 0.0)


def test_manual_resolve_and_reopen_update_one_document(db):
    _save(db, REPORT)
    _issue(db, status="open")
    refresh_issue_state(db, ["1001"])
    issue = db.query(TrackedIssue).one()
    issue.status, issue.resolution_type = "resolved", "MANUAL"
    db.commit()
    refresh_document_state(db, "1001", "2026", "3190024299")
    assert _counts(db) == {"resolved": 1}
    assert db.query(LedgerLine).one().has_open_issue is False
    issue.status, issue.resolution_type = "open", None
    db.commit()
    refresh_document_state(db, "1001", "2026", "3190024299")
    assert _counts(db) == {"not_deducted": 1}
    assert db.query(LedgerLine).one().has_open_issue is True


def test_correction_entry_of_a_resolved_document_is_not_counted_twice(db):
    _save(db, REPORT)
    entry = {**ROW, "Document_Number": "5100000001", "Posting_Date": "2026-01-20"}
    txns = build_transactions_from_sap_export([entry])
    report = {
        **REPORT, "docNo": "5100000001", "status": "passed", "reportCategory": "excess", "tdsAmount": 334.0,
        "applicableAmount": None, "rowKind": "correction", "correctionOf": "3190024299", "postingDate": "2026-01-20",
    }
    items = [(txn, classify_event(txn), ledger_event(txn, classify_event(txn), None)) for txn in txns]
    save_run_lines(db, 2, items, reports={id(txns[0]): report})
    _issue(db, status="resolved", resolution_type="CORRECTION_POSTED", correction_docs=json.dumps([{"docNo": "5100000001", "tdsEffect": 334.0}]))
    refresh_issue_state(db, ["1001"])
    assert _counts(db) == {"resolved": 2}
    resolved = next(c for c in category_summary(db, ReportFilters())["categories"] if c["id"] == "resolved")
    assert resolved["deducted"] == 334.0
    row = next(r for r in _rows(db) if r["docNo"] == "5100000001")
    assert (row["resolvedFrom"], row["reportCountedOn"]) == ("excess", "3190024299")


def test_search_status_and_paging(db):
    _save(db, REPORT)
    refresh_issue_state(db, ["1001"])
    assert len(_rows(db, search="3190024299")) == 1
    assert _rows(db, search="no such document") == []
    assert _rows(db, search="%") == []
    assert len(_rows(db, status="issue")) == 1
    assert _rows(db, status="passed") == []
    assert _rows(db, page=2) == []


def test_lines_saved_before_report_rows_are_counted(db):
    _save(db, None)
    assert _rows(db) == []
    assert lines_without_report(db, ReportFilters()) == 1


def test_lines_saved_by_an_older_version_are_filled_in(db):
    _save(db, REPORT)
    db.query(ReportLine).delete()
    db.query(StoredTotalsState).delete()
    db.commit()
    refresh_issue_state(db, ["1001"])
    assert _counts(db) == {"not_deducted": 1}


def test_reports_page_search_narrows_counts_and_rows(db):
    _save(db, {**REPORT, "vendor": "Vendor One", "vendorId": "V1", "vendorPan": "AAACV1234F"})
    section = db.query(ReportLine.section).scalar()

    def count(search):
        return sum(c["count"] for c in category_summary(db, ReportFilters(search=search))["categories"])

    assert count("") == 1
    assert count("vendor one") == count("3190024299") == count("aaacv1234f") == 1
    assert count("nothing like this") == 0
    if section:
        assert count(section.lower()) == 1  # the section is searched too
    filters = ReportFilters(company_codes=["1001"], search="Vendor One")
    assert len(category_rows(db, filters)["items"]) == 1
    # The viewer's own search applies on top of the page's.
    assert category_rows(db, filters, search="no such doc")["items"] == []


@pytest.mark.parametrize("status, tds, category", [
    ("passed", 167, "properly_deducted"), ("passed", 0, "not_applicable"), ("issue", 0, "ldc"),
])
def test_ldc_category_holds_only_issues(db, status, tds, category):
    # Rows saved while correct LDC rows were filed under LDC move out of it.
    _save(db, {**REPORT, "status": status, "reportCategory": "ldc", "tdsAmount": tds})
    assert _counts(db) == {category: 1}
    assert [row["reportCategory"] for row in _rows(db)] == [category]


_CERTIFICATE = {"ldcCertificate": "1AC0425LYY", "ldcValidFrom": "2025-04-01", "ldcValidTo": "2026-03-31"}


@pytest.mark.parametrize("posted, shown", [
    ("2026-01-07", "1AC0425LYY"), ("2025-04-01", "1AC0425LYY"), ("2026-03-31", "1AC0425LYY"),
    ("2026-04-01", None), ("2025-03-31", None),
])
def test_ldc_certificate_is_shown_only_when_active_on_the_posting_date(db, posted, shown):
    _save(db, {**REPORT, **_CERTIFICATE, "postingDate": posted, "withholdingTaxCode": "C1"})
    row = _rows(db)[0]
    assert (row["activeLdcCertificate"], row["withholdingTaxCode"]) == (shown, "C1")


@pytest.mark.parametrize("pan, values, starts", [
    ("AAXFM1434F", {"status": "issue", "deductedRate": 1.0, "tdsAmount": 100, "applicableRate": 2.0},
     "If 4th letter of PAN is C, F, T or A then 2% TDS is to be deducted; if P or H then 1%. "
     "In the given case, 4th letter is F, but TDS is deducted at only 1% instead of 2%. Old remark"),
    ("BOJPG9805F", {"status": "issue", "deductedRate": 2.0, "tdsAmount": 200, "applicableRate": 1.0},
     "If 4th letter of PAN is C, F, T or A then 2% TDS is to be deducted; if P or H then 1%. "
     "In the given case, 4th letter is P, but TDS is deducted at 2% instead of 1%. Old remark"),
    ("AAACV1234F", {"status": "issue", "deductedRate": None, "tdsAmount": 0, "applicableRate": 2.0},
     "If 4th letter of PAN is C, F, T or A then 2% TDS is to be deducted; if P or H then 1%. "
     "In the given case, 4th letter is C, so 2% TDS is due, but no TDS is deducted. Old remark"),
    ("AAACV1234F", {"status": "passed", "deductedRate": 2.0, "tdsAmount": 200, "applicableRate": 2.0},
     "4th letter of PAN is C, so the normal TDS rate is 2%. Old remark"),
    # An active certificate sets the rate, so the PAN gives only the normal one.
    ("AAACV1234F", {"status": "issue", "deductedRate": 2.0, "tdsAmount": 200, "applicableRate": 1.35, **_CERTIFICATE},
     "4th letter of PAN is C, so the normal TDS rate is 2%. Old remark"),
    ("—", {"status": "issue", "applicableRate": 20.0}, "Old remark"),
    ("AAACV1234F", {"status": "passed", "applicableSection": "194J", "applicableRate": 10.0}, "Old remark"),
])
def test_remark_explains_the_rate_by_the_pan_4th_letter(db, pan, values, starts):
    _save(db, {**REPORT, "vendorPan": pan, "applicableSection": "194C", "remark": "Old remark", **values})
    assert _rows(db)[0]["remark"] == starts
