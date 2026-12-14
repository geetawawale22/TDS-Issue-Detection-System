"""Counting each SAP line and each issue once on every page (2026-12-14)."""

from datetime import date
from types import SimpleNamespace

from api import tracked_issues
from api.issues import drop_repeated_lines
from api.upload_rows import _Filters, upload_rows_summary
from db.models import TrackedIssue, UploadRow
from tests.test_issue_aggregates import ADMIN, db  # noqa: F401 - fixture


def _line(doc="5100000001", line="1", wtax_type="J1", wtax_code="C1", assignment="A", **values):
    return SimpleNamespace(
        company_code="1001", fiscal_year="2025", posting_date=date(2025, 6, 1), doc_number=doc,
        line_item_number=line, withholding_tax_type=wtax_type, withholding_tax_code=wtax_code,
        assignment_number=assignment, **values,
    )


def test_a_line_sap_sends_twice_is_kept_once_as_its_last_copy():
    first, other, repeat = _line(assignment="A"), _line(line="2"), _line(assignment="B")
    unique, repeated = drop_repeated_lines([first, other, repeat])
    # The last copy (as the saved ledger keeps it), in the first copy's place.
    assert unique == [repeat, other]
    assert repeated == 1


def test_lines_that_differ_in_any_key_part_are_all_kept():
    company = _line()
    company.company_code = "1079"
    year = _line()
    year.fiscal_year = "2026"
    rows = [_line(), _line(line="2"), _line(doc="5100000002"), _line(wtax_type="J2"), _line(wtax_code="C2"), company, year]
    unique, repeated = drop_repeated_lines(rows)
    assert len(unique) == 7 and repeated == 0


def test_rows_without_document_or_line_item_are_never_merged():
    rows = [_line(line=""), _line(line=""), _line(doc=""), _line(doc="")]
    unique, repeated = drop_repeated_lines(rows)
    assert len(unique) == 4 and repeated == 0


def test_summary_counts_the_open_issues_a_run_raised(db):  # noqa: F811
    for issue in db.query(TrackedIssue).filter(TrackedIssue.issue_key.in_(["k1", "k2", "k3", "k4"])):
        issue.last_seen_run_id = 1  # k4 is resolved (every 4th), the rest open
    db.commit()
    bar = tracked_issues._BarFilters([], [], [], [], [], [], None, None, "")
    cards = tracked_issues.tracked_issue_summary("", "", bar, ADMIN, db, seen_in_run=1)
    assert cards["openSeenInRun"] == 3
    assert tracked_issues.tracked_issue_summary("", "", bar, ADMIN, db)["openSeenInRun"] is None


def test_upload_rows_leave_out_undated_rows_under_one_fy_like_saved_issues(db):  # noqa: F811
    for seq, posted in enumerate([date(2025, 6, 1), date(2024, 6, 1), None]):
        db.add(UploadRow(
            run_id=1, seq=seq, company_code="1001", posting_date=posted, status="issue", tds_deducted=False,
            section_keys="", has_section=False, issue_severities="", issue_statuses="", data="{}",
        ))
    db.commit()

    def total(financial_year):
        filters = _Filters(1, financial_year=financial_year, vendor=[], section=[], doc_type=[], profit_center=[], severity=[], status=[], issue_type=[])
        return upload_rows_summary(filters=filters, current_user=ADMIN, db=db)["totalRows"]

    assert total("FY 2025-26") == 1
    assert total("") == 3  # All years
