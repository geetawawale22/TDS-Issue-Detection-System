"""TDS Category Report state, kept per ledger line (``report_lines``).

The report used to load every saved line's JSON on each visit, work out where
the line stands now (an issue resolved by a correction moves to Resolved
Issues) and send all of it to the browser. With lakhs of lines that ran out of
memory. Here each line's category, status and amounts *as they stand now* are
stored in narrow columns when the line is saved and after its issues change,
so services/category_report.py can count, total and page them in the database.

The rules are unchanged: services/report_category.py still decides how a
resolved row is filed; this module only remembers the outcome.
"""

from __future__ import annotations

import json
import threading
from collections import defaultdict
from datetime import date
from typing import Any, Iterable

from sqlalchemy import case, func, tuple_, update
from sqlalchemy.orm import Session

from db.bulk import insert_rows
from db.models import LedgerLine, ReportLine, TrackedIssue
from services.report_category import RESOLVED, apply_resolutions, refile_correct_ldc_row

_CHUNK = 500
# Lines looked at per backfill step.
_BACKFILL_CHUNK = 2_000

# A run storing its report rows and the fill of older lines (backend start)
# must not add the same line at once.
REPORT_ROWS_LOCK = threading.RLock()

# Report tabs, in workbook order (REPORT_CATEGORIES in utils/reportBuilders.js).
CATEGORIES = (
    "properly_deducted", "not_applicable", "short", "excess", "ldc", "not_deducted",
    "advance_full", "advance_partial", "resolved", "other",
)
_SEARCH_KEYS = ("docNo", "vendor", "vendorId", "vendorPan", "billNo", "glAccount", "glDescription", "txnDescription", "remark")

IssueKey = tuple[str, str, str, str]


def _chunks(values: list, size: int = _CHUNK) -> Iterable[list]:
    for start in range(0, len(values), size):
        yield values[start:start + size]


def _number(value: Any) -> float | None:
    try:
        return round(float(value), 2) if value not in (None, "") else None
    except (TypeError, ValueError):
        return None


def _day(value: Any) -> date | None:
    try:
        return date.fromisoformat(str(value)[:10]) if value else None
    except ValueError:
        return None


def _category(value: Any) -> str:
    return value if value in CATEGORIES else "other"


def _deducted(row: dict[str, Any]) -> float:
    """TDS deducted as the report shows it (deductedAmount in reportBuilders.js)."""
    value = row.get("reportTdsAmount")
    return abs(_number(value if value is not None else row.get("tdsAmount")) or 0.0)


def _state_of(row: dict[str, Any]) -> dict[str, Any]:
    return {
        "category": _category(row.get("reportCategory")),
        "status": (str(row.get("status") or "")[:20] or None),
        "applicable_amount": _number(row.get("applicableAmount")),
        "deducted_amount": _deducted(row),
    }


def search_text(row: dict[str, Any]) -> str:
    return "\n".join(str(row.get(key) or "") for key in _SEARCH_KEYS).lower()


def build_report_line(line: dict[str, Any], report: dict[str, Any]) -> dict[str, Any]:
    """report_lines values for one ledger line as analysed (no resolution applied yet)."""
    raw = dict(report)
    if raw.get("status") in ("issue", "corrected"):
        # Saved before resolutions; the issue history decides (refresh_report_state).
        raw["status"] = "issue"
    refile_correct_ldc_row(raw)
    state = _state_of(raw)
    is_correction = report.get("rowKind") == "correction"
    return {
        "company_code": line["company_code"],
        "fiscal_year": line["fiscal_year"],
        "doc_no": line["doc_no"],
        "line_item": line["line_item"],
        "posting_date": line["posting_date"],
        "bill_date": _day(report.get("documentDate")),
        "vendor_code": (str(report.get("vendorId") or "")[:50] or None),
        "vendor_name": (str(report.get("vendor") or "")[:255] or None),
        "section": (str(report.get("section") or "")[:100] or None),
        "raw_category": state["category"],
        "raw_status": state["status"],
        "raw_applicable_amount": state["applicable_amount"],
        "raw_deducted_amount": state["deducted_amount"],
        "correction_of": (str(report.get("correctionOf") or "").strip()[:50] or None) if is_correction else None,
        "base_amount": abs(_number(report.get("baseAmount")) or 0.0),
        "counted": True,
        "search_text": search_text(raw),
        **state,
    }


def replace_report_lines(db: Session, lines: list[tuple[int, dict[str, Any]]], removed: Iterable[int] = ()) -> None:
    """Store these ledger lines' report rows again (``(line_id, saved line)``, with its report JSON)."""
    for chunk in _chunks([line_id for line_id, _ in lines] + list(removed)):
        db.query(ReportLine).filter(ReportLine.line_id.in_(chunk)).delete(synchronize_session=False)
    rows = []
    for line_id, line in lines:
        report = line.get("report")
        if not report:
            continue
        rows.append({"line_id": line_id, **build_report_line(line, json.loads(report))})
    insert_rows(db, ReportLine, rows)
    db.flush()


def backfill_report_lines(db: Session, companies: list[str]) -> int:
    """Store report rows of lines saved before report_lines existed. Commits as it goes."""
    columns = (
        LedgerLine.id, LedgerLine.company_code, LedgerLine.fiscal_year, LedgerLine.doc_no,
        LedgerLine.line_item, LedgerLine.posting_date, LedgerLine.report,
    )
    last_id = added = 0
    while companies:
        with REPORT_ROWS_LOCK:
            db.commit()  # see what was stored while waiting
            ids = [row[0] for row in (
                db.query(LedgerLine.id).filter(LedgerLine.id > last_id, LedgerLine.company_code.in_(companies))
                .order_by(LedgerLine.id).limit(_BACKFILL_CHUNK)
            )]
            if not ids:
                break
            last_id = ids[-1]
            present = {row[0] for row in db.query(ReportLine.line_id).filter(ReportLine.line_id.in_(ids))}
            missing = [line_id for line_id in ids if line_id not in present]
            rows = []
            if missing:
                for row in db.query(*columns).filter(LedgerLine.id.in_(missing), LedgerLine.report.isnot(None)):
                    line = row._asdict()
                    rows.append({"line_id": row.id, **build_report_line(line, json.loads(row.report))})
            if rows:
                insert_rows(db, ReportLine, rows)
                added += len(rows)
            db.commit()
    return added


# ---------------------------------------------------------------- resolutions

def saved_issues_of(db: Session, keys: Iterable[IssueKey]) -> dict[IssueKey, list[Any]]:
    """Saved issues of each SAP line (company, fiscal year, document, line item)."""
    found: dict[IssueKey, list[Any]] = defaultdict(list)
    identity = (TrackedIssue.company_code, TrackedIssue.fiscal_year, TrackedIssue.doc_no, TrackedIssue.line_item)
    for chunk in _chunks(sorted(set(keys))):
        rows = db.query(
            *identity, TrackedIssue.id, TrackedIssue.status, TrackedIssue.severity, TrackedIssue.resolution_type,
            TrackedIssue.resolution_note, TrackedIssue.correction_docs,
        ).filter(tuple_(*identity).in_(chunk)).order_by(TrackedIssue.id)
        for row in rows:
            found[(row.company_code, row.fiscal_year, row.doc_no, row.line_item)].append(row)
    return found


def apply_issue_state(row: dict[str, Any], issues: list[Any]) -> None:
    """Issue row -> 'corrected' when every saved issue on its line is resolved now."""
    if not issues or any(issue.status != "resolved" for issue in issues):
        return
    first = issues[0]
    try:
        docs = json.loads(first.correction_docs) if first.correction_docs else []
    except ValueError:
        docs = []
    row["status"] = "corrected"
    row["originalReason"] = row.get("reason")
    row["originalSeverity"] = first.severity
    row["reason"] = first.resolution_note or "Resolved in the issue history."
    row["resolutionType"] = first.resolution_type
    row["correctionDocs"] = docs


def current_row(report: dict[str, Any], issues: list[Any], counted: bool = True) -> dict[str, Any]:
    """One line's report row as it stands now (what the report shows)."""
    row = dict(report)
    refile_correct_ldc_row(row)
    if row.get("status") in ("issue", "corrected"):
        row["status"] = "issue"
        apply_issue_state(row, issues)
    apply_resolutions([row])
    if not counted:
        mark_correction_entry(row)
    return row


def mark_correction_entry(row: dict[str, Any]) -> None:
    from services.report_category import file_correction_entry

    file_correction_entry(row, str(row.get("correctionOf") or "").strip())


def _financial_year(day: date | None) -> int | None:
    return None if day is None else day.year if day.month >= 4 else day.year - 1


def _values_differ(saved: Any, new: Any) -> bool:
    if isinstance(new, float) or (saved is not None and hasattr(saved, "quantize")):
        if saved is None or new is None:
            return saved is not new
        return abs(float(saved) - float(new)) > 0.004
    return saved != new


_STATE_COLUMNS = ("category", "status", "applicable_amount", "deducted_amount")


def refresh_report_state(db: Session, companies: list[str], docs: Iterable[tuple[str, str]] | None = None) -> None:
    """Bring category, status and amounts in line with the issue history.

    ``docs`` ((company, document) pairs) limits it to those documents and the
    entries correcting them, after a manual correction; else the companies are
    gone through in full. Does not commit.
    """
    if not companies:
        return
    docs = sorted(set(docs)) if docs is not None else None
    if docs is not None and not docs:
        return
    scope: list[Any] = [ReportLine.company_code.in_(companies)]
    if docs is not None:
        scope.append(tuple_(ReportLine.company_code, ReportLine.doc_no).in_(docs))

    # 1. Which issue lines have every saved issue resolved.
    open_issues = func.sum(case((TrackedIssue.status == "resolved", 0), else_=1))
    on_line = (
        (TrackedIssue.company_code == ReportLine.company_code)
        & (TrackedIssue.fiscal_year == ReportLine.fiscal_year)
        & (TrackedIssue.doc_no == ReportLine.doc_no)
        & (TrackedIssue.line_item == ReportLine.line_item)
    )
    resolved_ids = [row[0] for row in (
        db.query(ReportLine.line_id).join(TrackedIssue, on_line)
        .filter(*scope, ReportLine.raw_status == "issue")
        .group_by(ReportLine.line_id).having(open_issues == 0)
    )]

    changes: list[dict[str, Any]] = []
    # 2. Lines counted as resolved before that are open again.
    resolved_set = set(resolved_ids)
    for row in db.query(
        ReportLine.line_id, ReportLine.raw_category, ReportLine.raw_status,
        ReportLine.raw_applicable_amount, ReportLine.raw_deducted_amount,
    ).filter(*scope, ReportLine.raw_status == "issue", ReportLine.status == "corrected"):
        if row.line_id not in resolved_set:
            changes.append({
                "line_id": row.line_id, "category": row.raw_category, "status": row.raw_status,
                "applicable_amount": row.raw_applicable_amount, "deducted_amount": row.raw_deducted_amount,
            })
    # 3. Resolved lines, filed as services/report_category.py decides.
    for chunk in _chunks(resolved_ids):
        rows = db.query(
            ReportLine.line_id, ReportLine.company_code, ReportLine.fiscal_year, ReportLine.doc_no, ReportLine.line_item,
            ReportLine.category, ReportLine.status, ReportLine.applicable_amount, ReportLine.deducted_amount,
            LedgerLine.report,
        ).join(LedgerLine, LedgerLine.id == ReportLine.line_id).filter(ReportLine.line_id.in_(chunk)).all()
        issues = saved_issues_of(db, [(row.company_code, row.fiscal_year, row.doc_no, row.line_item) for row in rows])
        for row in rows:
            state = _state_of(current_row(
                json.loads(row.report), issues.get((row.company_code, row.fiscal_year, row.doc_no, row.line_item), []),
            ))
            if any(_values_differ(getattr(row, key), state[key]) for key in _STATE_COLUMNS):
                changes.append({"line_id": row.line_id, **state})
    _write(db, changes)

    # 4. Correction entries of a resolved document: filed with it and not counted twice.
    entry_columns = (
        ReportLine.line_id, ReportLine.company_code, ReportLine.posting_date, ReportLine.correction_of,
        ReportLine.raw_category, ReportLine.category, ReportLine.status, ReportLine.counted,
    )
    in_companies = db.query(*entry_columns).filter(
        ReportLine.company_code.in_(companies), ReportLine.correction_of.isnot(None),
    )
    if docs is None:
        entries = in_companies.all()
    else:
        # Two lookups (one OR would read every entry): entries of these documents, and these documents' own lines.
        found = [
            *in_companies.filter(ReportLine.correction_of.in_(sorted({doc for _, doc in docs}))),
            *in_companies.filter(tuple_(ReportLine.company_code, ReportLine.doc_no).in_(docs)),
        ]
        entries = list({row.line_id: row for row in found}.values())
    resolved_docs: set[tuple[str, str, int | None]] = set()
    for chunk in _chunks(sorted({(row.company_code, row.correction_of) for row in entries})):
        for row in db.query(ReportLine.company_code, ReportLine.doc_no, ReportLine.posting_date).filter(
            tuple_(ReportLine.company_code, ReportLine.doc_no).in_(chunk), ReportLine.status == "corrected",
        ):
            resolved_docs.add((row.company_code, row.doc_no, _financial_year(row.posting_date)))
    changes = []
    for row in entries:
        # Same financial year: a SAP document number starts again every year.
        counted = (row.company_code, row.correction_of, _financial_year(row.posting_date)) not in resolved_docs
        category = RESOLVED if not counted or row.status == "corrected" else row.raw_category
        if counted != row.counted or category != row.category:
            changes.append({"line_id": row.line_id, "counted": counted, "category": category})
    _write(db, changes)


def _write(db: Session, changes: list[dict[str, Any]]) -> None:
    """Update the rows; rows with the same new values go out in one UPDATE."""
    same: dict[tuple, list[int]] = defaultdict(list)
    for change in changes:
        same[tuple(sorted((key, value) for key, value in change.items() if key != "line_id"))].append(change["line_id"])
    single = []
    for values, line_ids in same.items():
        if len(line_ids) == 1:
            single.append({"line_id": line_ids[0], **dict(values)})
            continue
        for chunk in _chunks(line_ids):
            db.execute(
                update(ReportLine).where(ReportLine.line_id.in_(chunk)).values(**dict(values))
                .execution_options(synchronize_session=False)
            )
    by_columns: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for change in single:
        by_columns[tuple(change)].append(change)
    for rows in by_columns.values():
        db.bulk_update_mappings(ReportLine, rows)
    db.flush()
