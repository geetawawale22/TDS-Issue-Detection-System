"""Open Issues & Correction Status report over ``tracked_issues``, summed and paged in the database.

Same figures as buildIssueStatusReport in utils/issueStatusReport.js, which
still names the columns and sheets. Age runs from the posting date to today
for an open issue and to the resolution date for a resolved one.
"""
from __future__ import annotations

from datetime import date
from typing import Any

from sqlalchemy import Date, and_, case, cast, func, literal, or_
from sqlalchemy.orm import Session

from db.models import TrackedIssue
from services.category_report import ReportFilters, _like, months_with_rows
from services.issue_tracker import tracked_issue_to_dict

AGE_BUCKETS = (("0-30", 30), ("31-60", 60), ("61-90", 90), ("91-180", 180), ("180+", None))
STATUS_GROUPS = ("open", "partial", "resolved")

SORT_COLUMNS = {
    "companyCode": TrackedIssue.company_code, "vendorCode": TrackedIssue.vendor_code, "vendorName": TrackedIssue.vendor_name,
    "pan": TrackedIssue.vendor_pan, "docNo": TrackedIssue.doc_no, "lineItem": TrackedIssue.line_item,
    "docType": TrackedIssue.doc_type, "userName": TrackedIssue.user_name, "postingDate": TrackedIssue.posting_date, "section": TrackedIssue.section,
    "reportCategory": TrackedIssue.report_category, "issue": TrackedIssue.category, "severity": TrackedIssue.severity,
    "baseAmount": func.abs(TrackedIssue.base_amount), "tdsAmount": func.abs(TrackedIssue.tds_amount),
    "expectedRate": TrackedIssue.expected_rate, "taxImpact": TrackedIssue.tax_impact,
    "remainingShortfall": TrackedIssue.remaining_shortfall, "firstSeen": TrackedIssue.first_seen_at,
    "resolution": TrackedIssue.resolution_type, "correctedTds": TrackedIssue.corrected_tds,
    "resolvedOn": TrackedIssue.resolved_at,
}


def _status_group():
    has_docs = and_(TrackedIssue.correction_docs.isnot(None), TrackedIssue.correction_docs.notin_(("", "[]", "null")))
    return case(
        (TrackedIssue.status == "resolved", "resolved"),
        (or_(has_docs, TrackedIssue.remaining_shortfall.isnot(None)), "partial"),
        else_="open",
    )


def age_days(db: Session):
    """Days from the posting date to today (open) or the resolution date (resolved); NULL without a posting date."""
    today = literal(date.today(), Date)
    end = case(
        (and_(TrackedIssue.status == "resolved", TrackedIssue.resolved_at.isnot(None)), cast(TrackedIssue.resolved_at, Date)),
        else_=today,
    )
    dialect = db.get_bind().dialect.name
    if dialect == "mysql":
        days = func.datediff(end, TrackedIssue.posting_date)
    elif dialect == "sqlite":
        end = case(
            (and_(TrackedIssue.status == "resolved", TrackedIssue.resolved_at.isnot(None)), func.date(TrackedIssue.resolved_at)),
            else_=date.today().isoformat(),
        )
        days = func.julianday(end) - func.julianday(TrackedIssue.posting_date)
    else:
        days = end - TrackedIssue.posting_date
    return days


def _age_bucket(db: Session):
    days = age_days(db)
    return case(
        (TrackedIssue.posting_date.is_(None), None),
        *((days <= limit, bucket) for bucket, limit in AGE_BUCKETS if limit is not None),
        else_=AGE_BUCKETS[-1][0],
    )


def _conditions(db: Session, filters: ReportFilters, tab: str = "all", age: str = "", search: str = "") -> list[Any]:
    conditions = filters.conditions(TrackedIssue)
    if tab in STATUS_GROUPS:
        conditions.append(_status_group() == tab)
    if age:
        conditions.append(_age_bucket(db) == age)
    # The page's search box and the viewer's own search both apply.
    for text in (filters.search, search):
        term = text.strip().lower()
        if term:
            like = f"%{_like(term)}%"
            conditions.append(or_(*(func.lower(column).like(like, escape="!") for column in (
                TrackedIssue.doc_no, TrackedIssue.vendor_name, TrackedIssue.vendor_code, TrackedIssue.vendor_pan,
                TrackedIssue.category, TrackedIssue.other_categories, TrackedIssue.section, TrackedIssue.resolution_note, TrackedIssue.correction_docs,
            ))))
    return conditions


def _measures(db: Session) -> dict[str, Any]:
    group = _status_group()
    impact = func.abs(func.coalesce(TrackedIssue.tax_impact, 0))
    pending = case(
        (TrackedIssue.status == "resolved", 0),
        (TrackedIssue.remaining_shortfall.isnot(None), func.abs(TrackedIssue.remaining_shortfall)),
        else_=impact,
    )
    return {
        "row_total": func.count(TrackedIssue.id),
        **{name: func.sum(case((group == name, 1), else_=0)) for name in STATUS_GROUPS},
        "taxImpact": func.sum(impact),
        "pendingImpact": func.sum(pending),
        "oldestOpen": func.max(case((TrackedIssue.status != "resolved", age_days(db)))),
    }


def _totals(row) -> dict[str, Any]:
    return {
        "count": int(row.row_total or 0),
        **{name: int(getattr(row, name) or 0) for name in STATUS_GROUPS},
        "taxImpact": float(row.taxImpact or 0),
        "pendingImpact": float(row.pendingImpact or 0),
        "oldestOpen": max(0, int(row.oldestOpen)) if row.oldestOpen is not None else None,
    }


def issue_status_summary(db: Session, filters: ReportFilters) -> dict[str, Any]:
    """Totals, and the same by age."""
    conditions = _conditions(db, filters)
    measures = [value.label(name) for name, value in _measures(db).items()]
    rows = db.query(
        _age_bucket(db).label("age_bucket"), *measures,
        func.min(TrackedIssue.posting_date).label("date_from"), func.max(TrackedIssue.posting_date).label("date_to"),
    ).filter(*conditions).group_by("age_bucket").all()
    by_age = {row.age_bucket: _totals(row) for row in rows}
    dates = [day for row in rows for day in (row.date_from, row.date_to) if day]
    names = ("count", *STATUS_GROUPS, "taxImpact", "pendingImpact")
    totals = {name: sum(group[name] for group in by_age.values()) for name in names}
    totals["oldestOpen"] = max((group["oldestOpen"] for group in by_age.values() if group["oldestOpen"] is not None), default=None)
    empty = {**dict.fromkeys(names, 0), "oldestOpen": None}
    return {
        "totals": totals,
        "ageRows": [{"id": bucket, **by_age.get(bucket, empty)} for bucket, _ in AGE_BUCKETS],
        "dateFrom": min(dates).isoformat() if dates else None,
        "dateTo": max(dates).isoformat() if dates else None,
    }


def issue_status_rows(
    db: Session,
    filters: ReportFilters,
    tab: str = "all",
    age: str = "",
    search: str = "",
    sort: str = "",
    descending: bool = False,
    page: int = 1,
    page_size: int = 200,
    totals: bool = True,
) -> dict[str, Any]:
    conditions = _conditions(db, filters, tab, age, search)
    result: dict[str, Any] = {"page": page, "pageSize": page_size}
    if totals:
        measures = _measures(db)
        total, pending = db.query(measures["row_total"], measures["pendingImpact"]).filter(*conditions).one()
        result.update({"total": int(total or 0), "pendingImpact": float(pending or 0)})
    order: tuple = (TrackedIssue.posting_date, TrackedIssue.doc_no, TrackedIssue.line_item, TrackedIssue.id)
    column = SORT_COLUMNS.get(sort)
    if column is not None:
        order = (column.is_(None), column.desc() if descending else column, *order)
    offset = (page - 1) * page_size
    # Ids first: the rows are wide and only this page's are needed.
    ids = [row[0] for row in db.query(TrackedIssue.id).filter(*conditions).order_by(*order).offset(offset).limit(page_size)]
    found = {}
    for start in range(0, len(ids), 500):
        found.update({row.id: row for row in db.query(TrackedIssue).filter(TrackedIssue.id.in_(ids[start:start + 500]))})
    items = [tracked_issue_to_dict(found[issue_id]) for issue_id in ids if issue_id in found]
    for position, item in enumerate(items, start=offset + 1):
        item["serial"] = position
    result["items"] = items
    return result


def issue_status_months(db: Session, filters: ReportFilters, tab: str, age: str, search: str) -> list[dict[str, Any]]:
    if filters.basis == "billDate":
        return []  # issues carry no bill date
    return months_with_rows(db, _conditions(db, filters, tab, age, search), TrackedIssue.posting_date)


def section_options(db: Session, filters: ReportFilters) -> list[str]:
    scope = ReportFilters(companies=filters.companies, fy_range=filters.fy_range)
    rows = db.query(TrackedIssue.section).filter(*scope.conditions(TrackedIssue), TrackedIssue.section.isnot(None)).distinct()
    return sorted(row[0] for row in rows if row[0] not in ("", "—"))
