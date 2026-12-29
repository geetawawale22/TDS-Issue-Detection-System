"""Document Ledger and GL Ledger over every saved line (all runs / daily feed).

Filtering, counting and paging run in the database, so this stays usable for a
whole year of daily files. Counts and sums come from the stored totals
(services/ledger_totals.py) whenever the filters allow. Row shapes match the per-upload ledger so the TDS
Analysis tables render them unchanged. See services/ledger_store.py.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from types import SimpleNamespace
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy import and_, case, exists, func, or_, select, tuple_
from sqlalchemy.orm import Session

from core.dependencies import get_current_user, get_user_company_codes
from db.database import get_db
from db.models import GLAccountDescription, LedgerGroup, LedgerLine, LedgerTotal, LedgerVendorTotal, TrackedIssue, User
from services.issue_tracker import tracked_issue_to_dict
from services.ledger_store import NO_SECTION, financial_year_range
from services.line_issues import raised_as, unpack_categories
from services.ledger_totals import (
    GL_KEYS, MEASURES, Period, line_measures, month_range, split_period, total_measures, totals_ready,
)

router = APIRouter(prefix="/ledger", tags=["Ledger (all runs)"])

_MAX_GL_LINES = 5000


class _Filters:
    """The TDS Analysis filter bar, as query parameters."""

    def __init__(
        self,
        company_code: str = "",
        financial_year: str = "",
        vendor: list[str] = Query(default=[]),
        section: list[str] = Query(default=[]),
        doc_type: list[str] = Query(default=[]),
        profit_center: list[str] = Query(default=[]),
        severity: list[str] = Query(default=[]),
        issue_type: list[str] = Query(default=[]),
        issue_status: list[str] = Query(default=[]),
        date_from: date | None = None,
        date_to: date | None = None,
        search: str = "",
    ) -> None:
        self.company_code = company_code.strip()
        self.fy_range = financial_year_range(financial_year)
        self.vendor = [v for v in vendor if v]
        self.section = [v for v in section if v]
        self.doc_type = [v.upper() for v in doc_type if v]
        self.profit_center = [v for v in profit_center if v]
        self.severity = [v.lower() for v in severity if v]
        # An issue-type option can stand for several categories joined with '||'.
        self.issue_type = [part for value in issue_type for part in value.split("||") if part]
        self.issue_status = [v for v in issue_status if v]
        self.date_from = date_from
        self.date_to = date_to
        self.search = search.strip()


def _allowed_companies(user: User, db: Session) -> list[str] | None:
    return None if user.role == "admin" else list(get_user_company_codes(user, db))


def _vendor_is(model, names: list[str]):
    """coalesce(vendor_name, vendor_code) is one of the names, written so an index can be used."""
    return or_(model.vendor_name.in_(names), and_(model.vendor_name.is_(None), model.vendor_code.in_(names)))


def _scope_conditions(model, filters: _Filters, companies: list[str] | None) -> list[Any]:
    """Company scope on a ledger table."""
    conditions: list[Any] = []
    if companies is not None:
        conditions.append(model.company_code.in_(companies))
    if filters.company_code:
        conditions.append(model.company_code == filters.company_code)
    return conditions


def _attribute_conditions(model, filters: _Filters) -> list[Any]:
    """Section, document type and profit center (held by the lines and by the stored totals)."""
    conditions: list[Any] = []
    if filters.section:
        options = []
        for value in filters.section:
            if value == NO_SECTION:
                options.append(model.section.is_(None))
            else:
                options.append(model.section == value)
                options.append(model.section_label.ilike(f"%{value}%"))
        conditions.append(or_(*options))
    if filters.doc_type:
        conditions.append(func.upper(model.doc_type).in_(filters.doc_type))
    if filters.profit_center:
        conditions.append(model.profit_center.in_(filters.profit_center))
    return conditions


def _period(filters: _Filters) -> Period:
    fy_start, fy_end = filters.fy_range or (None, None)
    return split_period([fy_start, filters.date_from], [fy_end, filters.date_to])


def _date_conditions(filters: _Filters, column) -> list[Any]:
    # One range on the date, so the index is read once.
    period = _period(filters)
    conditions: list[Any] = []
    if period.start:
        conditions.append(column >= period.start)
    if period.end:
        conditions.append(column <= period.end)
    return conditions


def _has_issue_filter(filters: _Filters) -> bool:
    return bool(filters.severity or filters.issue_type or filters.issue_status)


def _line_conditions(filters: _Filters, companies: list[str] | None, include_vendor: bool) -> list[Any]:
    """Conditions on LedgerLine for the filter bar (company, FY, line attributes, issues)."""
    conditions = _scope_conditions(LedgerLine, filters, companies)
    conditions += _date_conditions(filters, LedgerLine.posting_date)
    if include_vendor and filters.vendor:
        conditions.append(_vendor_is(LedgerLine, filters.vendor))
    conditions += _attribute_conditions(LedgerLine, filters)
    if _has_issue_filter(filters):
        issue = [
            TrackedIssue.company_code == LedgerLine.company_code,
            TrackedIssue.fiscal_year == LedgerLine.fiscal_year,
            TrackedIssue.doc_no == LedgerLine.doc_no,
        ]
        if filters.severity:
            issue.append(TrackedIssue.severity.in_(filters.severity))
        if filters.issue_type:
            issue.append(raised_as(filters.issue_type))
        if filters.issue_status:
            issue.append(TrackedIssue.status.in_(filters.issue_status))
        else:
            issue.append(TrackedIssue.status == "open")
        conditions.append(exists().where(*issue))
    return conditions


def _from_totals(db: Session, filters: _Filters, companies: list[str] | None) -> bool:
    """Whether the stored totals can answer these filters (else the lines are added up)."""
    return (
        not filters.vendor and not filters.search and not _has_issue_filter(filters)
        and totals_ready(db, companies, filters.company_code)
    )


def _total_conditions(filters: _Filters, companies: list[str] | None, period: Period) -> list[Any]:
    return [
        *_scope_conditions(LedgerTotal, filters, companies),
        *period.month_conditions(LedgerTotal.month),
        *_attribute_conditions(LedgerTotal, filters),
    ]


def _edge_conditions(filters: _Filters, companies: list[str] | None, period: Period) -> list[Any]:
    """Lines on the days of months only partly in the date range."""
    return [
        *_scope_conditions(LedgerLine, filters, companies),
        or_(*(LedgerLine.posting_date.between(*edge) for edge in period.edges)),
        *_attribute_conditions(LedgerLine, filters),
    ]


def _transaction_total(db: Session, filters: _Filters, companies: list[str] | None) -> int:
    """Lines matching the filter bar."""
    if not _from_totals(db, filters, companies):
        return db.query(func.count(LedgerLine.id)).filter(
            *_line_conditions(filters, companies, include_vendor=True),
            *([_line_search(filters.search)] if filters.search else []),
        ).scalar() or 0
    period = _period(filters)
    total = 0
    if period.has_months:
        total += int(db.query(func.coalesce(func.sum(LedgerTotal.row_count), 0)).filter(
            *_total_conditions(filters, companies, period),
        ).scalar() or 0)
    if period.edges:
        total += db.query(func.count(LedgerLine.id)).filter(*_edge_conditions(filters, companies, period)).scalar() or 0
    return total


def _line_search(term: str) -> Any:
    like = f"%{term}%"
    return or_(
        LedgerLine.doc_no.ilike(like), LedgerLine.assignment_number.ilike(like),
        LedgerLine.reference_document.ilike(like), LedgerLine.gl_account.ilike(like),
        LedgerLine.section_label.ilike(like), LedgerLine.vendor_name.ilike(like),
        LedgerLine.vendor_code.ilike(like), LedgerLine.vendor_pan.ilike(like),
        LedgerLine.doc_type.ilike(like), LedgerLine.event_type.ilike(like),
    )


def _open_issue_categories(db: Session, lines: list[LedgerLine]) -> dict[tuple[str, str, str], list[str]]:
    keys = list({(line.company_code, line.fiscal_year, line.doc_no) for line in lines})
    found: dict[tuple[str, str, str], list[str]] = defaultdict(list)
    for start in range(0, len(keys), 500):
        chunk = keys[start:start + 500]
        rows = db.query(TrackedIssue.company_code, TrackedIssue.fiscal_year, TrackedIssue.doc_no, TrackedIssue.category).filter(
            TrackedIssue.status == "open",
            tuple_(TrackedIssue.company_code, TrackedIssue.fiscal_year, TrackedIssue.doc_no).in_(chunk),
        )
        for row in rows:
            found[(row.company_code, row.fiscal_year, row.doc_no)].append(row.category)
    return found


def _open_issues_by_document(db: Session, lines: list[LedgerLine]) -> dict[tuple[str, str, str], list[TrackedIssue]]:
    """Open saved issues on these lines' documents, keyed by company + FY + doc."""
    keys = list({(line.company_code, line.fiscal_year, line.doc_no) for line in lines})
    found: dict[tuple[str, str, str], list[TrackedIssue]] = defaultdict(list)
    for start in range(0, len(keys), 500):
        rows = db.query(TrackedIssue).filter(
            TrackedIssue.status == "open",
            tuple_(TrackedIssue.company_code, TrackedIssue.fiscal_year, TrackedIssue.doc_no).in_(keys[start:start + 500]),
        ).order_by(TrackedIssue.id)
        for row in rows:
            found[(row.company_code, row.fiscal_year, row.doc_no)].append(row)
    return found


def _same_line_item(a: str | None, b: str | None) -> bool:
    """'1' and '001' are the same SAP line item."""
    a, b = (a or "").strip(), (b or "").strip()
    return (a.lstrip("0") or "0") == (b.lstrip("0") or "0") if a and b else a == b


def _line_issues(line: LedgerLine, by_document: dict[tuple[str, str, str], list[TrackedIssue]]) -> list[dict[str, Any]]:
    """Open issues raised on this SAP line (or on its whole document when the
    issue has no line item), for the Document Ledger's Preview button."""
    return [
        tracked_issue_to_dict(row)
        for row in by_document.get((line.company_code, line.fiscal_year, line.doc_no), [])
        if not (row.line_item or "").strip() or _same_line_item(row.line_item, line.line_item)
    ]


def _event(
    line: LedgerLine,
    issues: dict[tuple[str, str, str], list[str]],
    issues_by_document: dict[tuple[str, str, str], list[TrackedIssue]] | None = None,
) -> dict[str, Any]:
    event = json.loads(line.event)
    event["issues"] = issues.get((line.company_code, line.fiscal_year, line.doc_no), [])
    if issues_by_document is not None:
        event["lineIssues"] = _line_issues(line, issues_by_document)
    event["withholdingTaxType"] = line.withholding_tax_type or None
    event["withholdingTaxCode"] = line.withholding_tax_code or None
    # Second withholding tax of the same SAP line: its base and TDS are its own,
    # its amount is the line's amount already shown on the first row.
    event["additionalWithholding"] = not line.is_primary_entry
    return event


def _num(value: Any) -> float:
    return float(value or 0)


def _group_row(group: LedgerGroup, events: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "id": f"LEDGER-{group.group_key}",
        "caseId": f"LEDGER-{group.group_key}",
        "groupType": group.group_type,
        "openItem": group.open_item,
        "anchorDocNo": group.anchor_doc or "—",
        "clearingDocument": group.clearing_document or "—",
        "assignmentNumber": group.assignment_number or "—",
        "companyCode": group.company_code or None,
        "financialYear": group.fiscal_year or None,
        "vendor": group.vendor_name or "Unknown vendor",
        "vendorId": group.vendor_code or "—",
        "pan": group.vendor_pan or "—",
        "section": group.section or "—",
        "invoiceAmount": _num(group.invoice_amount),
        "advanceAmount": _num(group.advance_amount),
        "paymentAmount": _num(group.payment_amount),
        "baseAmount": _num(group.base_amount),
        "adjustmentAmount": _num(group.adjustment_amount),
        "debitAmount": _num(group.debit_amount),
        "creditAmount": _num(group.credit_amount),
        "netAmount": _num(group.net_amount),
        "openAmount": _num(group.open_amount),
        "tdsAmount": _num(group.tds_amount),
        "eventCount": group.event_count,
        "issueCount": group.issue_count,
        "status": group.status,
        "events": events,
    }


_GROUP_STATUS = {"balanced": "BALANCED", "issue": "ISSUE", "clearing_only": "CLEARING_ONLY"}


def _group_date_conditions(filters: _Filters, line_conditions: list[Any]) -> list[Any]:
    """Groups with a line in the date range, from the group's first and last posting date.

    Only a group that starts before the range and ends after it has to have its
    lines looked up: they may all lie outside the range.
    """
    period = _period(filters)
    first, last = LedgerGroup.min_posting_date, LedgerGroup.max_posting_date
    if period.start and period.end:
        return [or_(
            first.between(period.start, period.end),
            last.between(period.start, period.end),
            and_(
                first < period.start, last > period.end,
                exists().where(LedgerLine.group_key == LedgerGroup.group_key, *line_conditions),
            ),
        )]
    if period.start:
        return [last >= period.start]
    if period.end:
        return [first <= period.end]
    return []


# Search hits kept as a list; more than this and the search runs inside the group query.
_MAX_SEARCHED_LINES = 20_000


def _searched_lines(db: Session, filters: _Filters, companies: list[str] | None, conditions: list[Any]):
    """(groups of the lines matching the search, number of matching lines if known).

    Searching the text of every line is the slow part, so it is done once and
    its hits reused for the cards, the page and the transaction count.
    """
    search = _line_search(filters.search)
    hits = (
        db.query(LedgerLine.group_key, LedgerLine.vendor_name, LedgerLine.vendor_code)
        .filter(*conditions, search).limit(_MAX_SEARCHED_LINES + 1).all()
    )
    if len(hits) > _MAX_SEARCHED_LINES:
        return select(LedgerLine.group_key).where(*conditions, search), None
    # The transaction count follows the vendor filter line by line.
    vendors = set(filters.vendor)
    total = sum(1 for hit in hits if not vendors or (hit.vendor_name if hit.vendor_name is not None else hit.vendor_code) in vendors)
    return sorted({hit.group_key for hit in hits}), total


@router.get("/groups")
def ledger_groups(
    status: str = "all",
    page: int = Query(1, ge=1),
    page_size: int = Query(100, ge=1, le=5000),
    filters: _Filters = Depends(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Document Ledger groups over all saved lines: one page, plus the card counts."""
    companies = _allowed_companies(current_user, db)
    conditions = _line_conditions(filters, companies, include_vendor=False)
    matches = _scope_conditions(LedgerGroup, filters, companies)
    if filters.vendor:
        matches.append(LedgerGroup.vendor_name.in_(filters.vendor))
    search_total: int | None = None
    if filters.search:
        like = f"%{filters.search}%"
        searched_keys, search_total = _searched_lines(db, filters, companies, conditions)
        # A matching group: by its own header, or by any of its lines in the filters.
        matches.append(or_(
            LedgerGroup.anchor_doc.ilike(like), LedgerGroup.vendor_name.ilike(like),
            LedgerGroup.vendor_code.ilike(like), LedgerGroup.vendor_pan.ilike(like),
            LedgerGroup.assignment_number.ilike(like), LedgerGroup.clearing_document.ilike(like),
            LedgerGroup.status.ilike(like), LedgerGroup.section.ilike(like),
            LedgerGroup.group_key.in_(searched_keys),
        ))
    if _attribute_conditions(LedgerLine, filters) or _has_issue_filter(filters):
        matches.append(LedgerGroup.group_key.in_(select(LedgerLine.group_key).where(*conditions)))
    else:
        matches += _group_date_conditions(filters, conditions)

    # Card counts, and with them the total of the status picked.
    counts = {"BALANCED": 0, "OPEN": 0, "ISSUE": 0, "CLEARING_ONLY": 0}
    group_total = open_items = 0
    for group_status, open_item, count in db.query(
        LedgerGroup.status, LedgerGroup.open_item, func.count(LedgerGroup.id),
    ).filter(*matches).group_by(LedgerGroup.status, LedgerGroup.open_item):
        counts[group_status] = counts.get(group_status, 0) + count
        group_total += count
        if open_item or group_status == "OPEN":
            open_items += count

    picked = list(matches)
    total = group_total
    if status == "open":
        picked.append(or_(LedgerGroup.open_item.is_(True), LedgerGroup.status == "OPEN"))
        total = open_items
    elif status in _GROUP_STATUS:
        picked.append(LedgerGroup.status == _GROUP_STATUS[status])
        total = counts.get(_GROUP_STATUS[status], 0)
    # Ids first (from the index), then only this page's groups.
    page_ids = [row[0] for row in (
        db.query(LedgerGroup.id).filter(*picked)
        .order_by(case((LedgerGroup.status == "ISSUE", 0), else_=1), LedgerGroup.anchor_doc, LedgerGroup.id)
        .offset((page - 1) * page_size).limit(page_size)
    )]
    by_id = {group.id: group for group in db.query(LedgerGroup).filter(LedgerGroup.id.in_(page_ids))} if page_ids else {}
    groups = [by_id[group_id] for group_id in page_ids if group_id in by_id]

    lines_by_group: dict[str, list[LedgerLine]] = defaultdict(list)
    keys = [group.group_key for group in groups]
    if keys:
        lines = (
            db.query(LedgerLine).filter(LedgerLine.group_key.in_(keys))
            .order_by(LedgerLine.posting_date, LedgerLine.doc_no, LedgerLine.line_item, LedgerLine.is_primary_entry.desc()).all()
        )
        issues_by_document = _open_issues_by_document(db, lines)
        issues = {key: [row.category for row in rows] for key, rows in issues_by_document.items()}
        for line in lines:
            lines_by_group[line.group_key].append(_event(line, issues, issues_by_document))

    return {
        "items": [_group_row(group, lines_by_group[group.group_key]) for group in groups],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "counts": {
            "groups": group_total,
            "balanced": counts["BALANCED"],
            "open": open_items,
            "issue": counts["ISSUE"],
            "clearingOnly": counts["CLEARING_ONLY"],
            "transactions": search_total if search_total is not None else _transaction_total(db, filters, companies),
        },
    }


def _gl_totals(db: Session, filters: _Filters, companies: list[str] | None) -> tuple[list[Any], list[tuple]]:
    """(GL Ledger sums per key, (key..., profit center) pairs) for the filters."""
    line_keys = [getattr(LedgerLine, name) for name in GL_KEYS]
    line_sums = [value.label(name) for name, value in line_measures().items()]

    def from_lines(conditions):
        return (
            db.query(*line_keys, *line_sums).filter(*conditions).group_by(*line_keys).all(),
            db.query(*line_keys, LedgerLine.profit_center).filter(*conditions, LedgerLine.profit_center.isnot(None))
            .group_by(*line_keys, LedgerLine.profit_center).all(),
        )

    if not _from_totals(db, filters, companies):
        conditions = _line_conditions(filters, companies, include_vendor=True)
        if filters.search:
            conditions.append(_line_search(filters.search))
        return from_lines(conditions)

    period = _period(filters)
    rows: list[Any] = []
    centers: list[tuple] = []
    if period.has_months:
        conditions = _total_conditions(filters, companies, period)
        total_keys = [getattr(LedgerTotal, name) for name in GL_KEYS]
        total_sums = [value.label(name) for name, value in total_measures().items()]
        rows += db.query(*total_keys, *total_sums).filter(*conditions).group_by(*total_keys)
        centers += db.query(*total_keys, LedgerTotal.profit_center).filter(
            *conditions, LedgerTotal.profit_center.isnot(None),
        ).distinct()
    if period.edges:
        edge_rows, edge_centers = from_lines(_edge_conditions(filters, companies, period))
        rows += edge_rows
        centers += edge_centers
    if not (period.has_months and period.edges):
        return rows, centers
    # The same GL row can be in both parts: add them up.
    merged: dict[tuple, dict[str, Any]] = {}
    for row in rows:
        target = merged.setdefault(tuple(row[:len(GL_KEYS)]), {**dict(zip(GL_KEYS, row)), **dict.fromkeys(MEASURES, 0)})
        for name in MEASURES:
            target[name] += getattr(row, name) or 0
    return [SimpleNamespace(**values) for values in merged.values()], list(dict.fromkeys(tuple(row) for row in centers))


def _gl_key(row) -> dict[str, Any]:
    return {
        "companyCode": row.company_code or "",
        "glAccount": row.gl_account or "",
        "section": row.section_label or NO_SECTION,
        "rate": float(row.sap_rate) if row.sap_rate is not None else None,
        "ldcCertificate": row.ldc_certificate,
        "ldcRate": float(row.ldc_rate) if row.ldc_rate is not None else None,
        "ldcExpectedRate": float(row.ldc_expected_rate) if row.ldc_expected_rate is not None else None,
    }


@router.get("/gl")
def gl_ledger(
    filters: _Filters = Depends(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """GL Ledger rows (company + GL + section + SAP rate + LDC) over all saved lines."""
    rows, center_rows = _gl_totals(db, filters, _allowed_companies(current_user, db))
    profit_centers: dict[tuple, list[str]] = defaultdict(list)
    for row in center_rows:
        profit_centers[tuple(row[:len(GL_KEYS)])].append(row[-1])

    # One row per GL, so the whole table is small. Matched without leading
    # zeros: one file sends 0016060001, another 16060001 for the same GL.
    descriptions = {
        (gl or "").lstrip("0"): description
        for gl, description in db.query(GLAccountDescription.gl_account, GLAccountDescription.description)
    } if rows else {}

    items = []
    for row in rows:
        key = _gl_key(row)
        ldc = None
        if key["ldcCertificate"] and key["ldcRate"] is not None:
            ldc = {"certificate": key["ldcCertificate"], "exemptionRate": key["ldcRate"], "expectedRate": key["ldcExpectedRate"]}
        checked_base = _num(row.checked_base)
        status = "mismatched" if row.mismatched_rows else "matched" if row.matched_rows else None
        centers = sorted(profit_centers.get(tuple(getattr(row, name) for name in GL_KEYS), []))
        row_count = int(row.row_count)
        items.append({
            "id": "GL-" + json.dumps(key, sort_keys=True),
            "glKey": json.dumps(key, sort_keys=True),
            "keyParts": key,
            "companyCode": key["companyCode"] or "—",
            "glAccount": key["glAccount"] or "No GL",
            "glAccountDescription": descriptions.get(key["glAccount"].lstrip("0")) if key["glAccount"] else None,
            "section": key["section"],
            "rate": key["rate"],
            "ldc": ldc,
            "rowCount": row_count,
            "localAmount": _num(row.local_amount),
            "baseAmount": _num(row.base_amount),
            "tdsAmount": _num(row.tds_amount),
            "calculatedRate": (_num(row.checked_tds) / checked_base * 100) if checked_base > 0 else None,
            "rateStatus": status,
            "deductedRows": int(row.deducted_rows or 0),
            "notDeductedRows": row_count - int(row.deducted_rows or 0),
            "issueRows": int(row.issue_rows or 0),
            "profitCenterLabel": (", ".join(centers[:3]) + (f" +{len(centers) - 3}" if len(centers) > 3 else "")) if centers else "—",
            "events": [],
            "issues": [],
        })
    items.sort(key=lambda item: (
        item["companyCode"], item["glAccount"], item["section"] == NO_SECTION, item["section"],
        item["rate"] is None, item["rate"] or 0, item["ldc"] is not None,
        (item["ldc"] or {}).get("certificate") or "", (item["ldc"] or {}).get("exemptionRate") or 0,
    ))
    return {"items": items}


def _nullable_equal(column, value):
    return column.is_(None) if value is None or value == "" else column == value


@router.get("/gl/lines")
def gl_ledger_lines(
    gl_key: str,
    filters: _Filters = Depends(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transactions and open issues behind one GL Ledger row."""
    key = json.loads(gl_key)
    companies = _allowed_companies(current_user, db)
    conditions = _line_conditions(filters, companies, include_vendor=True)
    if filters.search:
        conditions.append(_line_search(filters.search))
    conditions += [
        LedgerLine.company_code == key.get("companyCode", ""),
        _nullable_equal(LedgerLine.gl_account, key.get("glAccount")),
        LedgerLine.section_label == key.get("section") if key.get("section") != NO_SECTION
        else or_(LedgerLine.section_label == NO_SECTION, LedgerLine.section_label.is_(None)),
        _nullable_equal(LedgerLine.sap_rate, key.get("rate")),
        _nullable_equal(LedgerLine.ldc_certificate, key.get("ldcCertificate")),
        _nullable_equal(LedgerLine.ldc_rate, key.get("ldcRate")),
        _nullable_equal(LedgerLine.ldc_expected_rate, key.get("ldcExpectedRate")),
    ]
    lines = (
        db.query(LedgerLine).filter(*conditions)
        .order_by(LedgerLine.posting_date, LedgerLine.doc_no, LedgerLine.line_item, LedgerLine.is_primary_entry.desc())
        .limit(_MAX_GL_LINES + 1).all()
    )
    truncated = len(lines) > _MAX_GL_LINES
    lines = lines[:_MAX_GL_LINES]
    issue_categories = _open_issue_categories(db, lines)
    events = []
    for index, line in enumerate(lines):
        event = _event(line, issue_categories)
        event.update({
            "id": f"{line.id}-{index}",
            "vendor": line.vendor_name or line.vendor_code or "Unknown vendor",
            "vendorId": line.vendor_code or "—",
            "pan": line.vendor_pan or "—",
        })
        events.append(event)

    issues = []
    doc_list = sorted({(line.company_code, line.fiscal_year, line.doc_no) for line in lines})
    for start in range(0, len(doc_list), 500):
        rows = db.query(TrackedIssue).filter(
            TrackedIssue.status == "open",
            tuple_(TrackedIssue.company_code, TrackedIssue.fiscal_year, TrackedIssue.doc_no).in_(doc_list[start:start + 500]),
        )
        issues.extend(tracked_issue_to_dict(row) for row in rows)
    return {"events": events, "issues": issues, "truncated": truncated}


@router.get("/options")
def ledger_filter_options(
    company_code: str = "",
    financial_year: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Values for the filter dropdowns, from every saved line in scope."""
    companies = _allowed_companies(current_user, db)
    filters = _Filters(
        company_code=company_code, financial_year=financial_year, vendor=[], section=[], doc_type=[],
        profit_center=[], severity=[], issue_type=[], issue_status=[], date_from=None, date_to=None, search="",
    )
    if totals_ready(db, companies, filters.company_code):
        period = _period(filters)
        conditions = [*_scope_conditions(LedgerTotal, filters, companies), *period.month_conditions(LedgerTotal.month)]
        vendor_conditions = [*_scope_conditions(LedgerVendorTotal, filters, companies), *period.month_conditions(LedgerVendorTotal.month)]
        source, vendor_source = LedgerTotal, LedgerVendorTotal
    else:
        conditions = vendor_conditions = _line_conditions(filters, companies, include_vendor=False)
        source = vendor_source = LedgerLine

    def distinct(column, where, limit: int = 5000) -> list[str]:
        rows = db.query(column).filter(*where, column.isnot(None)).distinct().limit(limit).all()
        return sorted(str(row[0]) for row in rows if str(row[0]).strip())

    has_lines = db.query(source.id).filter(*conditions).first() is not None
    # Issue types of the saved issues in the same scope, so the Issue Type filter
    # has its options when the rows are not in the browser (large SAP pull).
    issue_query = db.query(TrackedIssue.category, TrackedIssue.other_categories)
    if companies is not None:
        issue_query = issue_query.filter(TrackedIssue.company_code.in_(companies))
    if company_code.strip():
        issue_query = issue_query.filter(TrackedIssue.company_code == company_code.strip())
    period = financial_year_range(financial_year)
    if period:
        issue_query = issue_query.filter(TrackedIssue.posting_date.between(*period))
    issue_categories = sorted({
        name for row in issue_query.distinct().limit(500)
        for name in (row.category, *unpack_categories(row.other_categories)) if name and name.strip()
    })
    return {
        "issueCategories": issue_categories,
        "hasData": has_lines,
        "vendors": distinct(func.coalesce(vendor_source.vendor_name, vendor_source.vendor_code), vendor_conditions),
        # "194C / 393(1)6(i)": the old and the new section together, as the lines keep it.
        "sections": distinct(func.coalesce(source.section_label, source.section), [*conditions, source.section.isnot(None)]),
        "profitCenters": distinct(source.profit_center, conditions),
        "docTypes": distinct(func.upper(source.doc_type), conditions),
    }


def _section_condition(model, section: str):
    """Issues name a section either way (194C or 393(1)6(i)); lines keep both in section_label."""
    if section in {"—", "-", NO_SECTION}:
        return model.section.is_(None)
    return or_(
        model.section == section,
        model.section_label == section,
        model.section_label.like(f"{section} / %"),
        model.section_label.like(f"% / {section}"),
    )


@router.get("/transaction-counts")
def transaction_counts(
    company_code: str = "",
    financial_year: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    month: str = "",
    vendor_code: str = "",
    vendor_name: str = "",
    section: str = "",
    search: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Transactions saved across every run (each SAP line once), for the Dashboard cards.

    Same scope as the Dashboard filters: company, financial year, date range or
    month, vendor and section. Split by whether TDS was deducted on the line.
    """
    companies = _allowed_companies(current_user, db)
    ranges = [r for r in (financial_year_range(financial_year), month_range(month) if month.strip() else None) if r]
    period = split_period([*(r[0] for r in ranges), date_from], [*(r[1] for r in ranges), date_to])
    vendor_code, vendor_name, section, search = vendor_code.strip(), vendor_name.strip(), section.strip(), search.strip()

    def scope(model) -> list[Any]:
        conditions: list[Any] = []
        if companies is not None:
            conditions.append(model.company_code.in_(companies))
        if company_code.strip():
            conditions.append(model.company_code == company_code.strip())
        if model is not LedgerTotal:  # the per-GL totals hold no vendor
            if vendor_code:
                conditions.append(model.vendor_code == vendor_code)
            if vendor_name:
                conditions.append(_vendor_is(model, [vendor_name]))
        if section and model is not LedgerVendorTotal:  # the per-vendor totals hold no section
            conditions.append(_section_condition(model, section))
        return conditions

    def from_lines(dates: list[Any]) -> tuple[int, int]:
        row = db.query(
            func.count(LedgerLine.id),
            func.coalesce(func.sum(case((LedgerLine.tds_amount != 0, 1), else_=0)), 0),
        ).filter(*scope(LedgerLine), *searched, *dates).one()
        return int(row[0] or 0), int(row[1] or 0)

    # Dashboard search box: the line's doc no, vendor, PAN or section. The stored
    # totals can't answer it, so a search counts the lines themselves.
    searched: list[Any] = []
    if search:
        like = f"%{search}%"
        searched.append(or_(
            LedgerLine.doc_no.ilike(like), LedgerLine.vendor_code.ilike(like), LedgerLine.vendor_name.ilike(like),
            LedgerLine.vendor_pan.ilike(like), LedgerLine.section.ilike(like), LedgerLine.section_label.ilike(like),
        ))

    has_vendor = bool(vendor_code or vendor_name)
    if search or (has_vendor and section) or not totals_ready(db, companies, company_code.strip()):
        dates = []
        if period.start:
            dates.append(LedgerLine.posting_date >= period.start)
        if period.end:
            dates.append(LedgerLine.posting_date <= period.end)
        total, deducted = from_lines(dates)
    else:
        total = deducted = 0
        source = LedgerVendorTotal if has_vendor else LedgerTotal
        if period.has_months:
            row = db.query(
                func.coalesce(func.sum(source.row_count), 0), func.coalesce(func.sum(source.deducted_rows), 0),
            ).filter(*scope(source), *period.month_conditions(source.month)).one()
            total, deducted = int(row[0] or 0), int(row[1] or 0)
        if period.edges:
            edge_total, edge_deducted = from_lines([or_(*(LedgerLine.posting_date.between(*edge) for edge in period.edges))])
            total, deducted = total + edge_total, deducted + edge_deducted
    return {"transactions": total, "tdsDeducted": deducted, "tdsNotDeducted": total - deducted}
