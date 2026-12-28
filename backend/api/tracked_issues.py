"""Issue history across rule-engine runs (see services/issue_tracker.py)."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date
from typing import Any, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel
from sqlalchemy import and_, case, extract, func, or_
from sqlalchemy.orm import Session

from core.dependencies import get_current_user, get_user_company_codes
from db.database import get_db
from db.models import LDCCertificateMaster, LedgerLine, RuleRun, TrackedIssue, User
from services import run_summary
from services.issue_tracker import manual_resolve, tracked_issue_to_dict
from services.ledger_store import NO_SECTION, financial_year_range, refresh_document_state
from services.ledger_totals import month_range
from services.upload_rows import section_aliases


router = APIRouter(prefix="/tracked-issues", tags=["Issue History"])


def _in_selection(query, company_code: str = "", financial_year: str = ""):
    """The company code and financial year picked in the app header (empty = all)."""
    if company_code.strip():
        query = query.filter(TrackedIssue.company_code == company_code.strip())
    period = financial_year_range(financial_year)
    if period:
        query = query.filter(TrackedIssue.posting_date.between(*period))
    return query


def _search_condition(text: str):
    """Free-text search (TDS Analysis bar, Dashboard): doc no, vendor, PAN, section, issue type."""
    like = f"%{text.strip()}%"
    return or_(
        TrackedIssue.doc_no.ilike(like), TrackedIssue.vendor_name.ilike(like),
        TrackedIssue.vendor_code.ilike(like), TrackedIssue.vendor_pan.ilike(like),
        TrackedIssue.section.ilike(like), TrackedIssue.category.ilike(like),
    )


class _BarFilters:
    """The TDS Analysis filter bar (vendor, section, doc type, ...), as query parameters."""

    def __init__(
        self,
        vendor: list[str] = Query(default=[]),
        section: list[str] = Query(default=[]),
        doc_type: list[str] = Query(default=[]),
        profit_center: list[str] = Query(default=[]),
        severity_in: list[str] = Query(default=[]),
        issue_type: list[str] = Query(default=[]),
        date_from: date | None = None,
        date_to: date | None = None,
        bar_search: str = "",
    ) -> None:
        self.search = bar_search.strip()
        self.vendor = [v for v in vendor if v]
        self.section = [v for v in section if v]
        self.doc_type = [v.upper() for v in doc_type if v]
        self.profit_center = [v for v in profit_center if v]
        self.severity = [v.lower() for v in severity_in if v]
        # An issue-type option can stand for several categories joined with '||'.
        self.issue_type = [part for value in issue_type for part in value.split("||") if part]
        self.date_from = date_from
        self.date_to = date_to

    def apply(self, query):
        if self.search:
            query = query.filter(_search_condition(self.search))
        if self.vendor:
            query = query.filter(func.coalesce(TrackedIssue.vendor_name, TrackedIssue.vendor_code).in_(self.vendor))
        if self.section:
            # Issues keep one section; a filter value can be the old one, the new
            # one or both ("194C / 393(1)6(i)"), so match either name.
            options = [
                TrackedIssue.section.is_(None) if value == NO_SECTION
                else TrackedIssue.section.in_(sorted(section_aliases(value) | {value}))
                for value in self.section
            ]
            query = query.filter(or_(*options))
        if self.doc_type:
            query = query.filter(func.upper(TrackedIssue.doc_type).in_(self.doc_type))
        if self.profit_center:
            query = query.filter(TrackedIssue.profit_center.in_(self.profit_center))
        if self.severity:
            query = query.filter(TrackedIssue.severity.in_(self.severity))
        if self.issue_type:
            query = query.filter(or_(TrackedIssue.category.in_(self.issue_type), TrackedIssue.issue_type.in_(self.issue_type)))
        if self.date_from:
            query = query.filter(TrackedIssue.posting_date >= self.date_from)
        if self.date_to:
            query = query.filter(TrackedIssue.posting_date <= self.date_to)
        return query


# Open Issues tabs (as on the Issues tab), each a set of report categories
# (services/report_category.py). "other" takes every open issue no tab above takes.
ISSUE_TABS: dict[str, tuple[str, ...]] = {
    "short": ("short",),
    "excess": ("excess",),
    "not_deducted": ("not_deducted",),
    "ldc": ("ldc",),
    "advance": ("advance_full", "advance_partial"),
    "not_applicable": ("not_applicable",),
}
_TABBED_CATEGORIES = tuple(category for categories in ISSUE_TABS.values() for category in categories)


def _issue_tab_filter(query, issue_tab: str):
    if issue_tab in ISSUE_TABS:
        return query.filter(TrackedIssue.report_category.in_(ISSUE_TABS[issue_tab]))
    if issue_tab == "other":
        return query.filter(or_(
            TrackedIssue.report_category.is_(None),
            TrackedIssue.report_category.notin_(_TABBED_CATEGORIES),
        ))
    return query


def _scoped(query, user: User, db: Session):
    """Accountants see only their company codes; admins see everything."""
    if user.role == "admin":
        return query
    codes = get_user_company_codes(user, db)
    return query.filter(TrackedIssue.company_code.in_(codes))


def _desc_nulls_last(column):
    """Newest first, empty values last. `NULLS LAST` is PostgreSQL-only (MySQL
    rejects it), so sort on "is empty" first: false (0) before true (1)."""
    return column.is_(None), column.desc()

@router.get("")
def list_tracked_issues(
    status: Literal["open", "resolved", "all"] = "open",
    search: str = "",
    resolution_type: str = "",
    company_code: str = "",
    financial_year: str = "",
    run: Literal["", "latest"] = "",
    seen_in_run: int | None = None,
    tds: Literal["", "deducted", "not_deducted"] = "",
    severity: str = "",
    partial: bool = False,
    issue_tab: str = "",
    page: int = Query(1, ge=1),
    # Up to 5000: the Open Issues card downloads read every page.
    page_size: int = Query(50, ge=1, le=5000),
    bar: _BarFilters = Depends(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """One page of saved issues; filtering and paging happen in the database."""
    base = bar.apply(_in_selection(_scoped(db.query(TrackedIssue), current_user, db), company_code, financial_year))
    term = search.strip()
    if term:
        like = f"%{term}%"
        base = base.filter(or_(
            TrackedIssue.doc_no.ilike(like),
            TrackedIssue.vendor_name.ilike(like),
            TrackedIssue.vendor_code.ilike(like),
            TrackedIssue.vendor_pan.ilike(like),
            TrackedIssue.correction_docs.ilike(like),
        ))

    counts = dict(
        base.with_entities(TrackedIssue.status, func.count(TrackedIssue.id))
        .group_by(TrackedIssue.status)
        .all()
    )

    query = base
    if status != "all":
        query = query.filter(TrackedIssue.status == status)
    if run == "latest":
        # Open: raised for the first time in the latest run. Resolved: resolved by it.
        latest = _latest_run(db, _codes_in_view(current_user, db, company_code))
        latest_id = latest.id if latest else -1
        column = TrackedIssue.resolved_run_id if status == "resolved" else TrackedIssue.first_seen_run_id
        query = query.filter(column == latest_id)
    if seen_in_run is not None:
        # Raised by that run (new or again): "This Upload" for a pull too large for the browser.
        query = query.filter(TrackedIssue.last_seen_run_id == seen_in_run)
    query = _card_filters(query, tds, severity, partial)
    query = _issue_tab_filter(query, issue_tab.strip())
    if resolution_type.strip():
        query = query.filter(TrackedIssue.resolution_type == resolution_type.strip().upper())
    total = query.count()
    order = _desc_nulls_last(TrackedIssue.resolved_at) if status == "resolved" else (TrackedIssue.last_seen_at.desc(),)
    # Ids first: the rows are wide, and only this page's are needed.
    ids = [row[0] for row in (
        query.with_entities(TrackedIssue.id).order_by(*order, TrackedIssue.id.desc())
        .offset((page - 1) * page_size).limit(page_size)
    )]
    found = {row.id: row for row in db.query(TrackedIssue).filter(TrackedIssue.id.in_(ids))} if ids else {}
    rows = [found[issue_id] for issue_id in ids if issue_id in found]
    return {
        "items": [tracked_issue_to_dict(row) for row in rows],
        "total": total,
        "page": page,
        "pageSize": page_size,
        "counts": {"open": counts.get("open", 0), "resolved": counts.get("resolved", 0)},
    }


def _tds_deducted():
    return func.abs(func.coalesce(TrackedIssue.tds_amount, 0)) > 0


def _card_filters(query, tds: str = "", severity: str = "", partial: bool = False):
    """Filters behind the summary cards (TDS deducted or not, severity, partly corrected)."""
    if tds == "deducted":
        query = query.filter(_tds_deducted())
    elif tds == "not_deducted":
        query = query.filter(~_tds_deducted())
    if severity.strip():
        query = query.filter(TrackedIssue.severity == severity.strip().lower())
    if partial:
        query = query.filter(TrackedIssue.remaining_shortfall.isnot(None))
    return query


def _codes_in_view(user: User, db: Session, company_code: str = "") -> list[str] | None:
    """Company codes the screen shows: the header's company, limited to the
    user's own codes for an accountant. None = every company (admin, "All")."""
    picked = company_code.strip()
    if user.role == "admin":
        return [picked] if picked else None
    own = get_user_company_codes(user, db)
    return [picked] if picked in own else ([] if picked else own)


def _run_has_code(code: str):
    """rule_runs.company_codes is a comma-separated list, e.g. "1001,1079"."""
    column = RuleRun.company_codes
    return or_(column == code, column.like(f"{code},%"), column.like(f"%,{code}"), column.like(f"%,{code},%"))


def _latest_run(db: Session, codes: list[str] | None) -> RuleRun | None:
    """Newest run that covered one of these company codes (None = any run)."""
    query = db.query(RuleRun)
    if codes is not None:
        if not codes:
            return None
        query = query.filter(or_(*(_run_has_code(code) for code in codes)))
    return query.order_by(RuleRun.id.desc()).first()


def _run_dict(run: RuleRun) -> dict[str, Any]:
    return {
        "id": run.id,
        "source": run.source,
        "fileName": run.file_name,
        "companyCodes": run.company_codes,
        "periodFrom": run.period_from.isoformat() if run.period_from else None,
        "periodTo": run.period_to.isoformat() if run.period_to else None,
        "transactions": run.transactions,
        "issuesFound": run.issues_found,
        "newIssues": run.new_issues,
        "recurringIssues": run.recurring_issues,
        "reopenedIssues": run.reopened_issues,
        "resolvedIssues": run.resolved_issues,
        "partiallyCorrected": run.partially_corrected,
        "createdAt": run.created_at.isoformat() if run.created_at else None,
    }


@router.get("/summary")
def tracked_issue_summary(
    company_code: str = "",
    financial_year: str = "",
    bar: _BarFilters = Depends(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
    seen_in_run: int | None = None,
) -> dict[str, Any]:
    """Issue book across every run: each issue once, however many files raised it.

    With ``seen_in_run``, ``openSeenInRun`` is how many of the open issues that
    run raised (new or again): the "Issues · Latest Analysis" tab count.
    """
    base = bar.apply(_in_selection(_scoped(db.query(TrackedIssue), current_user, db), company_code, financial_year))
    codes = _codes_in_view(current_user, db, company_code)
    latest = _latest_run(db, codes)
    # One pass over the issues instead of one per card.
    is_open = TrackedIssue.status == "open"
    open_count = partly = deducted = new_in_latest = resolved = 0
    open_impact = 0.0
    severity_counts: dict[str | None, int] = defaultdict(int)
    by_category: dict[str | None, int] = defaultdict(int)
    open_seen = 0
    new_in_run = case((TrackedIssue.first_seen_run_id == (latest.id if latest else -1), 1), else_=0)
    # Raised (new or again) by that run: "Issues · Latest Analysis" counts its open ones.
    seen_in = case((TrackedIssue.last_seen_run_id == (seen_in_run if seen_in_run is not None else -1), 1), else_=0)
    for status, severity, category, count, impact, partly_count, deducted_count, new_count, seen_count in base.with_entities(
        TrackedIssue.status, TrackedIssue.severity, TrackedIssue.report_category,
        func.count(TrackedIssue.id),
        func.sum(case((is_open, func.coalesce(TrackedIssue.tax_impact, 0)), else_=0)),
        func.sum(case((TrackedIssue.remaining_shortfall.isnot(None), 1), else_=0)),
        func.sum(case((_tds_deducted(), 1), else_=0)),
        func.sum(new_in_run),
        func.sum(seen_in),
    ).group_by(TrackedIssue.status, TrackedIssue.severity, TrackedIssue.report_category):
        if status == "resolved":
            resolved += count
        if status != "open":
            continue
        open_count += count
        open_impact += float(impact or 0)
        partly += int(partly_count or 0)
        deducted += int(deducted_count or 0)
        new_in_latest += int(new_count or 0)
        open_seen += int(seen_count or 0)
        severity_counts[severity] += count
        by_category[category] += count
    by_tab = {tab: sum(by_category.get(category, 0) for category in categories) for tab, categories in ISSUE_TABS.items()}
    by_tab["other"] = open_count - sum(by_tab.values())
    return {
        "open": open_count,
        "openTaxImpact": round(open_impact, 2),
        "partlyCorrected": partly,
        "openTdsDeducted": deducted,
        "openTdsNotDeducted": open_count - deducted,
        "openHigh": severity_counts.get("high", 0),
        "openMedium": severity_counts.get("medium", 0),
        "openLow": severity_counts.get("low", 0),
        "openNewInLatestRun": new_in_latest,
        "openSeenInRun": open_seen if seen_in_run is not None else None,
        "resolved": resolved,
        "openByIssueTab": by_tab,
        "latestRun": _visible_run_dict(latest, current_user, codes) if latest else None,
    }


def _visible_run_dict(run: RuleRun, user: User, codes: list[str] | None) -> dict[str, Any]:
    """The run as an accountant may see it: when it also covered other
    companies, its totals (all companies together) are left out."""
    result = _run_dict(run)
    if user.role == "admin":
        return result
    run_codes = [code for code in (run.company_codes or "").split(",") if code]
    result["companyCodes"] = ",".join(code for code in run_codes if code in (codes or []))
    if any(code not in (codes or []) for code in run_codes):
        for key in ("transactions", "issuesFound", "newIssues", "recurringIssues",
                    "reopenedIssues", "resolvedIssues", "partiallyCorrected"):
            result[key] = None
    return result


def _dashboard_scope(user: User, db: Session, company_code: str, financial_year: str) -> list[Any]:
    """Issues the Dashboard counts: the header's company / FY.

    Same rule as the Issues list and Reports (_in_selection): with a financial
    year picked, an issue without a posting date is left out (it belongs to no year).
    """
    conditions: list[Any] = []
    if user.role != "admin":
        conditions.append(TrackedIssue.company_code.in_(get_user_company_codes(user, db)))
    if company_code.strip():
        conditions.append(TrackedIssue.company_code == company_code.strip())
    period = financial_year_range(financial_year)
    if period:
        conditions.append(TrackedIssue.posting_date.between(*period))
    return conditions


_UNKNOWN_VENDOR = "Unknown vendor"
_TOP_VENDORS = 6


def _vendor_label():
    return func.coalesce(
        func.nullif(TrackedIssue.vendor_name, ""), func.nullif(TrackedIssue.vendor_code, ""), _UNKNOWN_VENDOR,
    )


@router.get("/dashboard-options")
def dashboard_options(
    company_code: str = "",
    financial_year: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dashboard filter dropdowns and the open issue count of the header badge."""
    scope = _dashboard_scope(current_user, db, company_code, financial_year)
    names: dict[str, set[str]] = defaultdict(set)
    for code, name in db.query(TrackedIssue.vendor_code, _vendor_label()).filter(
        *scope, TrackedIssue.vendor_code.isnot(None), TrackedIssue.vendor_code != "",
    ).distinct():
        names[code].add(name)
    sections = db.query(TrackedIssue.section).filter(
        *scope, TrackedIssue.section.isnot(None), TrackedIssue.section != "",
    ).distinct()
    return {
        "vendors": [{"vendorCode": code, "supplierNames": sorted(names[code])} for code in sorted(names)],
        "sections": sorted(row[0] for row in sections),
        "open": db.query(func.count(TrackedIssue.id)).filter(*scope, TrackedIssue.status != "resolved").scalar() or 0,
    }


@router.get("/dashboard")
def dashboard(
    company_code: str = "",
    financial_year: str = "",
    date_from: date | None = None,
    date_to: date | None = None,
    month: str = "",
    vendor_code: str = "",
    vendor_name: str = "",
    section: str = "",
    issue_type: str = "",
    tds: Literal["", "deducted", "not_deducted"] = "",
    search: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Dashboard cards and charts over every saved issue (each once, however many runs raised it).

    ``cells`` are issue counts by posting month, section, issue type, severity
    and status; every card and chart adds up the same cells. The browser used to
    load every issue instead (over 100 MB at 2.5 lakh issues).
    """
    conditions = _dashboard_scope(current_user, db, company_code, financial_year)
    month_days = month_range(month) if month.strip() else None
    if month_days:
        conditions.append(TrackedIssue.posting_date.between(*month_days))
    if date_from:
        conditions.append(TrackedIssue.posting_date >= date_from)
    if date_to:
        conditions.append(TrackedIssue.posting_date <= date_to)
    if vendor_code.strip():
        conditions.append(TrackedIssue.vendor_code == vendor_code.strip())
    if vendor_name.strip():
        conditions.append(_vendor_label() == vendor_name.strip())
    if section.strip():
        conditions.append(TrackedIssue.section == section.strip())
    if issue_type.strip():
        conditions.append(or_(TrackedIssue.category == issue_type.strip(), TrackedIssue.issue_type == issue_type.strip()))
    if tds:
        conditions.append(_tds_deducted() if tds == "deducted" else ~_tds_deducted())
    if search.strip():
        conditions.append(_search_condition(search))

    year, month_of_year = extract("year", TrackedIssue.posting_date), extract("month", TrackedIssue.posting_date)
    partly = case((and_(TrackedIssue.status == "open", TrackedIssue.remaining_shortfall.isnot(None)), 1), else_=0)
    keys = (TrackedIssue.section, TrackedIssue.category, TrackedIssue.severity, TrackedIssue.status)
    cells = [{
        "month": f"{int(y):04d}-{int(m):02d}" if y is not None else None,
        "section": cell_section,
        "category": category,
        "severity": severity,
        "status": status,
        "count": count,
        "partlyCorrected": int(partly_count or 0),
    } for y, m, cell_section, category, severity, status, count, partly_count in db.query(
        year, month_of_year, *keys, func.count(TrackedIssue.id), func.sum(partly),
    ).filter(*conditions).group_by(year, month_of_year, *keys)]

    # Grouped by the saved names (an index holds them); names that show alike are added up here.
    vendors: dict[str, int] = defaultdict(int)
    for name, code, count in db.query(
        TrackedIssue.vendor_name, TrackedIssue.vendor_code, func.count(TrackedIssue.id),
    ).filter(*conditions).group_by(TrackedIssue.vendor_name, TrackedIssue.vendor_code):
        vendors[name or code or _UNKNOWN_VENDOR] += count
    top = sorted(vendors.items(), key=lambda item: (-item[1], item[0]))[:_TOP_VENDORS]
    return {"cells": cells, "topVendors": [{"vendor": name, "count": count} for name, count in top]}


class ManualResolveRequest(BaseModel):
    issueKey: str
    note: str | None = None
    correctionDocs: list[dict[str, Any]] | None = None


@router.post("/resolve")
def resolve_tracked_issue(
    body: ManualResolveRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Mark one saved issue resolved by hand (Match SAP Rows). Later runs keep it resolved."""
    row = _scoped(db.query(TrackedIssue), current_user, db).filter(TrackedIssue.issue_key == body.issueKey).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Issue not found in the issue history.")
    row = manual_resolve(db, body.issueKey, current_user.id, body.note, body.correctionDocs)
    refresh_document_state(db, row.company_code, row.fiscal_year, row.doc_no)
    return tracked_issue_to_dict(row)


def _ledger_line_for(db: Session, row: TrackedIssue) -> LedgerLine | None:
    """The stored SAP line the issue was raised on. A line with two withholding
    taxes has two rows: prefer the one whose TDS matches the issue, then the primary."""
    lines = db.query(LedgerLine).filter(
        LedgerLine.company_code == (row.company_code or ""),
        LedgerLine.fiscal_year == (row.fiscal_year or ""),
        LedgerLine.doc_no == row.doc_no,
        LedgerLine.line_item == (row.line_item or ""),
    ).all()
    if not lines:
        return None
    issue_tds = abs(float(row.tds_amount or 0))
    return min(lines, key=lambda line: (
        abs(abs(float(line.tds_amount or 0)) - issue_tds) > 0.01,
        not line.is_primary_entry,
    ))


def _ldc_validity(db: Session, certificate: str, pan: str | None, posting_date: date | None) -> LDCCertificateMaster | None:
    query = db.query(LDCCertificateMaster).filter(LDCCertificateMaster.certificate_number == certificate)
    if pan:
        query = query.filter(LDCCertificateMaster.vendor_pan == pan)
    rows = query.order_by(LDCCertificateMaster.valid_from.desc()).limit(20).all()
    if posting_date:
        covering = [r for r in rows if r.valid_from <= posting_date <= r.valid_to]
        if covering:
            return covering[0]
    return rows[0] if rows else None


def _match_row(line: LedgerLine) -> dict[str, Any]:
    """A saved SAP line as the Match SAP Rows list shows it (like an analysed row)."""
    base = float(line.base_amount) if line.base_amount is not None else None
    tds = abs(float(line.tds_amount or 0))
    rate = round(tds / abs(base) * 100, 4) if base else (float(line.sap_rate) if line.sap_rate is not None else None)
    return {
        "id": f"L{line.id}",
        "docNo": line.doc_no,
        "companyCode": line.company_code or None,
        "fiscalYear": line.fiscal_year or None,
        "lineItem": line.line_item or None,
        "docType": line.doc_type,
        "postingDate": line.posting_date.isoformat() if line.posting_date else None,
        "vendor": line.vendor_name or line.vendor_code,
        "vendorId": line.vendor_code,
        "vendorPan": line.vendor_pan,
        "section": line.section_label or line.section,
        "baseAmount": base,
        "appliedRate": rate,
        "tdsAmount": tds,
    }


@router.get("/match-rows")
def match_rows(
    q: str = "",
    company_code: str = "",
    exclude_doc: str = "",
    limit: int = Query(80, ge=1, le=500),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """SAP lines saved from every run, for Match SAP Rows on Open Issues.

    Searched by document no., vendor no., vendor name, PAN or section, newest
    first. Exact document / vendor / PAN hits come from indexes; only when
    there are none is the slower "contains" search run.
    """
    query = db.query(LedgerLine)
    if current_user.role != "admin":
        query = query.filter(LedgerLine.company_code.in_(get_user_company_codes(current_user, db)))
    if company_code.strip():
        query = query.filter(LedgerLine.company_code == company_code.strip())
    if exclude_doc.strip():
        query = query.filter(LedgerLine.doc_no != exclude_doc.strip())
    text = q.strip()
    order = (LedgerLine.posting_date.desc(), LedgerLine.id.desc())
    if not text:
        rows = query.order_by(*order).limit(limit).all()
        return {"items": [_match_row(row) for row in rows], "total": len(rows)}

    exact = query.filter(or_(
        LedgerLine.doc_no == text, LedgerLine.doc_no == (text.lstrip("0") or text),
        LedgerLine.vendor_code == text, LedgerLine.vendor_pan == text.upper(),
    ))
    total = exact.count()
    if not total:
        like = f"%{text.lower()}%"
        exact = query.filter(or_(
            LedgerLine.doc_no.like(f"%{text.lstrip('0') or text}%"),
            func.lower(LedgerLine.vendor_code).like(like), func.lower(LedgerLine.vendor_name).like(like),
            func.lower(LedgerLine.vendor_pan).like(like), func.lower(LedgerLine.section).like(like),
            func.lower(LedgerLine.section_label).like(like),
        ))
        total = exact.count()
    rows = exact.order_by(*order).limit(limit).all()
    return {"items": [_match_row(row) for row in rows], "total": total}


@router.get("/{issue_id}/details")
def tracked_issue_details(
    issue_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Line details the Review drawer shows on the Issues tab but the issue
    history does not keep: LDC certificate, exemption and validity, withholding
    tax type/code, new-law and legacy sections, GL account. Read from the stored
    SAP line (ledger_lines) and the LDC master."""
    row = _scoped(db.query(TrackedIssue), current_user, db).filter(TrackedIssue.id == issue_id).first()
    if row is None:
        raise HTTPException(status_code=404, detail="Issue not found in the issue history.")
    line = _ledger_line_for(db, row)
    if line is None:
        return {}
    try:
        event = json.loads(line.event) if line.event else {}
    except ValueError:
        event = {}

    def text(value):
        value = (str(value).strip() if value is not None else "")
        return value if value and value != "—" else None

    certificate = text(line.ldc_certificate) or text(event.get("ldcCertificate"))
    exemption = line.ldc_rate if line.ldc_rate is not None else event.get("ldcRate")
    details: dict[str, Any] = {
        "withholdingTaxType": text(line.withholding_tax_type),
        "withholdingTaxCode": text(line.withholding_tax_code),
        "newSection": text(event.get("newSection")),
        "legacySection": text(event.get("legacySection")),
        "glAccount": text(line.gl_account),
        "assignmentNumber": text(line.assignment_number),
        "ldcCertificate": certificate,
        "ldcExemptionPercent": float(exemption) if exemption is not None else None,
        "ldcValidFrom": None,
        "ldcValidTo": None,
    }
    if certificate:
        master = _ldc_validity(db, certificate, text(row.vendor_pan) or text(line.vendor_pan), row.posting_date or line.posting_date)
        if master is not None:
            details["ldcValidFrom"] = master.valid_from.isoformat()
            details["ldcValidTo"] = master.valid_to.isoformat()
    return details


@router.get("/runs")
def list_rule_runs(
    limit: int = Query(20, ge=1, le=200),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict[str, Any]]:
    """Most recent rule-engine runs with their new / resolved counts."""
    query = db.query(RuleRun)
    if current_user.role != "admin":
        query = query.filter(RuleRun.run_by == current_user.id)
    rows = query.order_by(RuleRun.created_at.desc(), RuleRun.id.desc()).limit(limit).all()
    return [_run_dict(run) for run in rows]


@router.get("/last-run")
def last_rule_run(
    company_code: str = "",
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """When the newest analysis ran (upload, SAP API or scheduled) for the
    companies on screen — the header's "Last analysed" time."""
    latest = _latest_run(db, _codes_in_view(current_user, db, company_code))
    if latest is None:
        return {"createdAt": None, "source": None}
    return {
        "createdAt": latest.created_at.isoformat() if latest.created_at else None,
        "source": latest.source,
    }


@router.get("/latest-analysis")
def latest_analysis(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """The newest analysis of any of the user's companies, as the browser loads
    an analysis result (services/run_summary.py), for when the browser has no
    copy of it: after a sign-in, on another machine, after a scheduled pull.
    ``analysis`` is None with no run, or when the newest run was saved before
    runs kept their summary."""
    codes = _codes_in_view(current_user, db)
    latest = _latest_run(db, codes)
    return {"analysis": run_summary.latest_analysis(db, latest, codes) if latest else None}


@router.get("/runs/{run_id}/exists")
def rule_run_exists(
    run_id: int,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict[str, bool]:
    """Whether a run is still saved. The browser keeps a copy of the last
    upload; once its run is gone (clear_analysis.py) that copy is dropped."""
    return {"exists": db.query(RuleRun.id).filter(RuleRun.id == run_id).first() is not None}
