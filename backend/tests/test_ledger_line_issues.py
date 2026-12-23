from db.models import LedgerLine, TrackedIssue
from api.ledger import _line_issues


def _issue(issue_id: int, line_item: str) -> TrackedIssue:
    return TrackedIssue(
        id=issue_id, issue_key=f"K{issue_id}", company_code="1001", fiscal_year="2025",
        doc_no="2610654216", line_item=line_item, category="TDS Not Deducted as per LDC",
        severity="high", status="open", times_seen=1, reopened_count=0,
    )


def _line(line_item: str) -> LedgerLine:
    return LedgerLine(company_code="1001", fiscal_year="2025", doc_no="2610654216", line_item=line_item)


def test_preview_shows_only_the_issue_raised_on_that_line():
    by_document = {("1001", "2025", "2610654216"): [_issue(1, "1"), _issue(2, "002")]}
    assert [issue["id"] for issue in _line_issues(_line("001"), by_document)] == [1]
    assert [issue["id"] for issue in _line_issues(_line("2"), by_document)] == [2]
    assert _line_issues(_line("3"), by_document) == []


def test_issue_without_line_item_shows_on_every_line_of_its_document():
    by_document = {("1001", "2025", "2610654216"): [_issue(3, "")]}
    assert [issue["id"] for issue in _line_issues(_line("1"), by_document)] == [3]
    assert [issue["id"] for issue in _line_issues(_line("7"), by_document)] == [3]
