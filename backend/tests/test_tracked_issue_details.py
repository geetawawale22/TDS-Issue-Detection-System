"""Review drawer details for a saved issue: LDC, WTax type/code, sections (2026-12-16)."""

import json
from datetime import date

from api import tracked_issues
from db.models import LDCCertificateMaster, LedgerLine, TrackedIssue
from tests.test_issue_aggregates import ADMIN, db  # noqa: F401 - fixture


def _ledger(wtax_type, tds, primary, certificate=None, rate=None):
    return LedgerLine(
        company_code="1001", fiscal_year="2025", doc_no="3184616851", line_item="1",
        withholding_tax_type=wtax_type, withholding_tax_code="C1", is_primary_entry=primary,
        group_key="g", vendor_pan="AAFCM2530H", posting_date=date(2025, 8, 4), gl_account="400100",
        amount=0, tds_amount=tds, ldc_certificate=certificate, ldc_rate=rate,
        event=json.dumps({"newSection": "393(1)", "legacySection": "194C", "ldcCertificate": certificate}),
    )


def test_details_come_from_the_matching_ledger_line_and_ldc_master(db):  # noqa: F811
    issue = TrackedIssue(
        issue_key="ldc-detail", company_code="1001", fiscal_year="2025", doc_no="3184616851", line_item="1",
        category="TDS Not Deducted as per LDC", status="open", vendor_pan="AAFCM2530H",
        posting_date=date(2025, 8, 4), tds_amount=12982,
    )
    db.add(issue)
    db.add(_ledger("J2", 50, False))
    db.add(_ledger("J1", 12982, True, "1AB0725BXV", 60))
    db.add(LDCCertificateMaster(
        certificate_number="1AB0725BXV", certificate_type="LDC", vendor_pan="AAFCM2530H",
        applicable_tds_section="194C", approved_tds_rate=0.8,
        valid_from=date(2025, 4, 1), valid_to=date(2026, 3, 31),
    ))
    db.commit()

    details = tracked_issues.tracked_issue_details(issue.id, ADMIN, db)
    assert details["withholdingTaxType"] == "J1"
    assert details["withholdingTaxCode"] == "C1"
    assert details["ldcCertificate"] == "1AB0725BXV"
    assert details["ldcExemptionPercent"] == 60
    assert (details["ldcValidFrom"], details["ldcValidTo"]) == ("2025-04-01", "2026-03-31")
    assert (details["newSection"], details["legacySection"]) == ("393(1)", "194C")


def test_no_ledger_line_gives_empty_details(db):  # noqa: F811
    issue = TrackedIssue(issue_key="no-line", company_code="1001", fiscal_year="2025", doc_no="X1", category="c", status="open")
    db.add(issue)
    db.commit()
    assert tracked_issues.tracked_issue_details(issue.id, ADMIN, db) == {}


def test_match_rows_search_saved_lines_exact_first_then_contains(db):  # noqa: F811
    db.add(_ledger("J1", 500, True))
    other = _ledger("J1", 300, True)
    other.doc_no, other.vendor_code, other.vendor_name = "5100000777", "V900", "Saiprasad Industrial"
    db.add(other)
    db.commit()

    by_doc = tracked_issues.match_rows("5100000777", "", "", 80, ADMIN, db)
    assert [row["docNo"] for row in by_doc["items"]] == ["5100000777"]
    assert by_doc["items"][0]["tdsAmount"] == 300

    by_name = tracked_issues.match_rows("saiprasad", "", "", 80, ADMIN, db)
    assert by_name["total"] == 1 and by_name["items"][0]["vendorId"] == "V900"

    excluded = tracked_issues.match_rows("", "1001", "5100000777", 80, ADMIN, db)
    assert all(row["docNo"] != "5100000777" for row in excluded["items"])
