"""TDS Category Report from the saved ledger lines (every run), a page at a time.

Counts, totals and page order come from ``report_lines`` (services/report_lines.py:
each line's category and amounts as they stand now); only the rows of the page
asked for are built from the lines' saved report JSON.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from sqlalchemy import and_, case, extract, func, or_
from sqlalchemy.orm import Session

from db.models import LedgerLine, LedgerTotal, LedgerVendorTotal, ReportLine
from services.ledger_totals import month_number, split_period
from services.report_category import add_report_details
from services.report_lines import CATEGORIES, current_row, saved_issues_of

_CHUNK = 500

# Columns the page can be sorted by (ids of CATEGORY_REPORT_COLUMNS).
SORT_COLUMNS = {
    "category": ReportLine.category,
    "companyCode": ReportLine.company_code,
    "vendorCode": ReportLine.vendor_code,
    "vendorName": ReportLine.vendor_name,
    "billDate": ReportLine.bill_date,
    "basicAmount": ReportLine.base_amount,
    "postingDate": ReportLine.posting_date,
    "docNo": ReportLine.doc_no,
    "lineItem": ReportLine.line_item,
    "applicableAmount": ReportLine.applicable_amount,
    "deductedAmount": ReportLine.deducted_amount,
    "status": ReportLine.status,
}


@dataclass
class ReportFilters:
    """Report page filters; ``companies`` limits a non-admin to their company codes."""

    companies: list[str] | None = None
    company_codes: list[str] = field(default_factory=list)
    fy_range: tuple[date, date] | None = None
    date_from: date | None = None
    date_to: date | None = None
    month_range: tuple[date, date] | None = None
    vendor_code: str = ""
    section: str = ""
    # Reports page search box (doc no, vendor, PAN, section, ...): every report, viewer and export.
    search: str = ""
    # Second date range (viewer / export): on the posting date or the bill date.
    basis: str = "postingDate"
    period_from: date | None = None
    period_to: date | None = None

    @property
    def starts(self) -> list[date | None]:
        ranges = [r[0] for r in (self.fy_range, self.month_range) if r]
        return [*ranges, self.date_from, *([self.period_from] if self.basis != "billDate" else [])]

    @property
    def ends(self) -> list[date | None]:
        ranges = [r[1] for r in (self.fy_range, self.month_range) if r]
        return [*ranges, self.date_to, *([self.period_to] if self.basis != "billDate" else [])]

    def conditions(self, model, date_column=None) -> list[Any]:
        """Conditions on a table with company_code, posting_date, vendor_code and section."""
        conditions: list[Any] = []
        if self.companies is not None:
            conditions.append(model.company_code.in_(self.companies))
        if self.company_codes:
            conditions.append(model.company_code.in_(self.company_codes))
        # One range on the posting date, so the index is read once.
        start = max((day for day in self.starts if day), default=None)
        end = min((day for day in self.ends if day), default=None)
        if start:
            conditions.append(model.posting_date >= start)
        if end:
            conditions.append(model.posting_date <= end)
        if self.vendor_code:
            conditions.append(model.vendor_code == self.vendor_code)
        if self.section:
            conditions.append(model.section == self.section)
        if self.basis == "billDate" and (self.period_from or self.period_to):
            if date_column is None:
                conditions.append(model.id.is_(None))  # no bill date on this table: nothing matches
            else:
                if self.period_from:
                    conditions.append(date_column >= self.period_from)
                if self.period_to:
                    conditions.append(date_column <= self.period_to)
        return conditions


def line_conditions(filters: ReportFilters) -> list[Any]:
    conditions = filters.conditions(ReportLine, ReportLine.bill_date)
    term = filters.search.lower()
    if term:
        # The page's search box: the viewer's search fields, and the section too.
        like = f"%{_like(term)}%"
        conditions.append(or_(ReportLine.search_text.like(like, escape="!"), func.lower(ReportLine.section).like(like, escape="!")))
    return conditions


def _view_conditions(status: str, search: str) -> list[Any]:
    conditions: list[Any] = []
    if status == "review":
        conditions.append(ReportLine.status.in_(("insufficient", "skipped")))
    elif status and status != "all":
        conditions.append(ReportLine.status == status)
    term = search.strip().lower()
    if term:
        conditions.append(ReportLine.search_text.like(f"%{_like(term)}%", escape="!"))
    return conditions


def _like(term: str) -> str:
    return term.replace("!", "!!").replace("%", "!%").replace("_", "!_")


def _difference():
    """Short (+) / excess (−): only rows whose applicable TDS is known, each TDS counted once."""
    return func.coalesce(func.sum(case(
        (and_(ReportLine.counted.is_(True), ReportLine.applicable_amount.isnot(None)), ReportLine.applicable_amount - ReportLine.deducted_amount),
        else_=0,
    )), 0)


def category_summary(db: Session, filters: ReportFilters) -> dict[str, Any]:
    """Per category: the counts and sums of summarise() in utils/reportBuilders.js."""
    counted = ReportLine.counted.is_(True)

    def total(value):
        return func.coalesce(func.sum(case((counted, func.coalesce(value, 0)), else_=0)), 0)

    rows = db.query(
        ReportLine.category,
        func.count().label("row_total"),
        func.sum(case((ReportLine.status == "issue", 1), else_=0)).label("issues"),
        func.sum(case((ReportLine.status == "corrected", 1), else_=0)).label("resolved"),
        total(ReportLine.base_amount).label("base"),
        total(ReportLine.applicable_amount).label("applicable"),
        total(ReportLine.deducted_amount).label("deducted"),
        _difference().label("difference"),
        func.sum(case(
            (and_(counted, ReportLine.applicable_amount.is_(None), ReportLine.deducted_amount > 0), 1), else_=0,
        )).label("unverified"),
        func.min(ReportLine.posting_date).label("date_from"),
        func.max(ReportLine.posting_date).label("date_to"),
    ).filter(*line_conditions(filters)).group_by(ReportLine.category).all()
    found = {row.category: row for row in rows}
    dates = [day for row in rows for day in (row.date_from, row.date_to) if day]
    return {
        "categories": [{
            "id": category,
            "count": int(row.row_total) if row else 0,
            "issues": int(row.issues or 0) if row else 0,
            "resolved": int(row.resolved or 0) if row else 0,
            "base": float(row.base or 0) if row else 0.0,
            "applicable": float(row.applicable or 0) if row else 0.0,
            "deducted": float(row.deducted or 0) if row else 0.0,
            "difference": float(row.difference or 0) if row else 0.0,
            "unverified": int(row.unverified or 0) if row else 0,
        } for category in CATEGORIES for row in (found.get(category),)],
        "dateFrom": min(dates).isoformat() if dates else None,
        "dateTo": max(dates).isoformat() if dates else None,
    }


def lines_without_report(db: Session, filters: ReportFilters) -> int:
    """Saved lines in the Company / FY scope that have no report row (saved before it was kept)."""
    scope = ReportFilters(companies=filters.companies, fy_range=filters.fy_range)
    period = split_period(scope.starts, scope.ends)  # a financial year: whole months only
    query = db.query(func.coalesce(func.sum(LedgerTotal.row_count), 0)).filter(*period.month_conditions(LedgerTotal.month))
    if scope.companies is not None:
        query = query.filter(LedgerTotal.company_code.in_(scope.companies))
    with_report = db.query(func.count()).select_from(ReportLine).filter(*line_conditions(scope)).scalar() or 0
    return max(0, int(query.scalar() or 0) - int(with_report))


def category_rows(
    db: Session,
    filters: ReportFilters,
    tab: str = "all",
    status: str = "all",
    search: str = "",
    sort: str = "",
    descending: bool = False,
    page: int = 1,
    page_size: int = 200,
    totals: bool = True,
) -> dict[str, Any]:
    """One page of a tab, in report order (category, posting date, document) or by a column."""
    conditions = [*line_conditions(filters), *_view_conditions(status, search)]
    in_tab = [ReportLine.category == tab] if tab in CATEGORIES else []
    result: dict[str, Any] = {"page": page, "pageSize": page_size}
    offset = (page - 1) * page_size
    sort_column = SORT_COLUMNS.get(sort)
    by_category = tab not in CATEGORIES and sort_column is None

    if search.strip() or filters.search:
        # The text search is the slow part: run it once and work from its hits.
        hits = _search_hits(db, [*conditions, *in_tab])
        if hits is not None:
            return {**result, **_page_of_hits(db, hits, sort, descending, offset, page_size, by_category)}

    counts: dict[str, int] = {}
    if totals or by_category:
        rows = db.query(
            ReportLine.category, func.count(),
            func.sum(case((ReportLine.status == "issue", 1), else_=0)), _difference(),
        ).filter(*conditions, *in_tab).group_by(ReportLine.category).all()
        counts = {row[0]: int(row[1]) for row in rows}
        result.update({
            "total": sum(counts.values()),
            "issues": sum(int(row[2] or 0) for row in rows),
            "difference": round(sum(float(row[3] or 0) for row in rows), 2),
        })

    line_ids: list[int] = []
    if by_category:
        # "All" lists the categories one after the other: take the page's part of each.
        skip, need = offset, page_size
        for category in CATEGORIES:
            size = counts.get(category, 0)
            if need <= 0:
                break
            if skip >= size:
                skip -= size
                continue
            taken = _page_ids(db, [*conditions, ReportLine.category == category], _REPORT_ORDER, skip, need)
            line_ids += taken
            need -= len(taken)
            skip = 0
    else:
        order = _REPORT_ORDER
        if sort_column is not None:
            empty_last = sort_column.is_(None)
            order = (empty_last, sort_column.desc() if descending else sort_column, *_REPORT_ORDER)
        line_ids = _page_ids(db, [*conditions, *in_tab], order, offset, page_size)

    items = build_rows(db, line_ids)
    for position, row in enumerate(items, start=offset + 1):
        row["serial"] = position
    result["items"] = items
    return result


# Search hits sorted and counted here; with more, the database does it.
_MAX_HITS = 20_000


def _search_hits(db: Session, conditions: list[Any]) -> list[Any] | None:
    columns = {column.key: column for column in (
        ReportLine.line_id, ReportLine.counted, ReportLine.applicable_amount, *SORT_COLUMNS.values(),
    )}
    hits = db.query(*columns.values()).filter(*conditions).limit(_MAX_HITS + 1).all()
    return hits if len(hits) <= _MAX_HITS else None


def _page_of_hits(
    db: Session, hits: list[Any], sort: str, descending: bool, offset: int, page_size: int, by_category: bool,
) -> dict[str, Any]:
    rank = {category: index for index, category in enumerate(CATEGORIES)}

    def report_order(hit):
        return (
            rank.get(hit.category, len(rank)) if by_category else 0,
            hit.posting_date or date.min, hit.doc_no, hit.line_item, hit.line_id,
        )

    ordered = sorted(hits, key=report_order)
    column = SORT_COLUMNS.get(sort)
    if column is not None:
        filled = [hit for hit in ordered if getattr(hit, column.key) is not None]
        filled.sort(key=lambda hit: getattr(hit, column.key), reverse=descending)
        ordered = filled + [hit for hit in ordered if getattr(hit, column.key) is None]
    items = build_rows(db, [hit.line_id for hit in ordered[offset:offset + page_size]])
    for position, row in enumerate(items, start=offset + 1):
        row["serial"] = position
    return {
        "items": items,
        "total": len(hits),
        "issues": sum(1 for hit in hits if hit.status == "issue"),
        "difference": round(sum(
            float(hit.applicable_amount - hit.deducted_amount) for hit in hits if hit.counted and hit.applicable_amount is not None
        ), 2),
    }


_REPORT_ORDER = (ReportLine.posting_date, ReportLine.doc_no, ReportLine.line_item, ReportLine.line_id)


def _page_ids(db: Session, conditions: list[Any], order: tuple, offset: int, limit: int) -> list[int]:
    return [row[0] for row in db.query(ReportLine.line_id).filter(*conditions).order_by(*order).offset(offset).limit(limit)]


def build_rows(db: Session, line_ids: list[int]) -> list[dict[str, Any]]:
    """The full report rows of these lines, as they stand now, in the given order."""
    found: dict[int, Any] = {}
    for start in range(0, len(line_ids), _CHUNK):
        for row in db.query(
            LedgerLine.id, LedgerLine.company_code, LedgerLine.fiscal_year, LedgerLine.doc_no, LedgerLine.line_item,
            LedgerLine.report, ReportLine.status, ReportLine.counted,
        ).join(ReportLine, ReportLine.line_id == LedgerLine.id).filter(LedgerLine.id.in_(line_ids[start:start + _CHUNK])):
            found[row.id] = row
    keys = {line_id: (row.company_code, row.fiscal_year, row.doc_no, row.line_item) for line_id, row in found.items()}
    issues = saved_issues_of(db, [keys[line_id] for line_id, row in found.items() if row.status == "corrected"])
    items = []
    for line_id in line_ids:
        row = found.get(line_id)
        if row is None or not row.report:
            continue
        item = current_row(json.loads(row.report), issues.get(keys[line_id], []), row.counted)
        add_report_details(item)
        item["id"] = line_id
        items.append(item)
    return items


def months_with_rows(db: Session, conditions: list[Any], column) -> list[dict[str, Any]]:
    """[{month: 'YYYY-MM', count}], newest first."""
    year, month = extract("year", column), extract("month", column)
    rows = db.query(year, month, func.count()).filter(*conditions, column.isnot(None)).group_by(year, month).all()
    return sorted(
        ({"month": f"{int(y):04d}-{int(m):02d}", "count": int(n)} for y, m, n in rows),
        key=lambda item: item["month"], reverse=True,
    )


def category_months(db: Session, filters: ReportFilters, tab: str, status: str, search: str) -> list[dict[str, Any]]:
    conditions = [*line_conditions(filters), *_view_conditions(status, search)]
    if tab in CATEGORIES:
        conditions.append(ReportLine.category == tab)
    return months_with_rows(db, conditions, ReportLine.bill_date if filters.basis == "billDate" else ReportLine.posting_date)


def company_options(db: Session, filters: ReportFilters) -> list[str]:
    query = db.query(LedgerVendorTotal.company_code).filter(LedgerVendorTotal.company_code != "")
    if filters.companies is not None:
        query = query.filter(LedgerVendorTotal.company_code.in_(filters.companies))
    return sorted(row[0] for row in query.distinct())


def vendor_options(db: Session, filters: ReportFilters) -> list[tuple[str, str]]:
    """(code, name) of every vendor with saved lines in the Company / FY scope."""
    query = db.query(LedgerVendorTotal.vendor_code, func.min(LedgerVendorTotal.vendor_name)).filter(
        LedgerVendorTotal.vendor_code.isnot(None),
    )
    if filters.companies is not None:
        query = query.filter(LedgerVendorTotal.company_code.in_(filters.companies))
    if filters.company_codes:
        query = query.filter(LedgerVendorTotal.company_code.in_(filters.company_codes))
    if filters.fy_range:
        query = query.filter(LedgerVendorTotal.month.between(*(month_number(day) for day in filters.fy_range)))
    return sorted((code, name or code) for code, name in query.group_by(LedgerVendorTotal.vendor_code))


def section_options(db: Session, filters: ReportFilters) -> list[str]:
    scope = ReportFilters(companies=filters.companies, fy_range=filters.fy_range)
    rows = db.query(ReportLine.section).filter(*line_conditions(scope), ReportLine.section.isnot(None)).distinct()
    return sorted(row[0] for row in rows if row[0] not in ("", "—"))
