"""Reports built from saved data (every run), not from one uploaded file.

Counts, totals and pages come from the database; the browser never loads every
row. Exports read the pages of the chosen period one after the other.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from api.issues import _FastJSONResponse
from core.dependencies import get_current_user, get_user_company_codes
from db.database import get_db
from db.models import User
from services import category_report, issue_status_report
from services.category_report import ReportFilters
from services.ledger_store import financial_year_range
from services.ledger_totals import month_range, totals_ready


router = APIRouter(prefix="/reports", tags=["Reports"])


def _filters(
    financial_year: str = "",
    company: list[str] = Query(default=[]),
    date_from: date | None = None,
    date_to: date | None = None,
    month: str = "",
    vendor_code: str = "",
    section: str = "",
    data_search: str = "",
    basis: str = "postingDate",
    period_from: date | None = None,
    period_to: date | None = None,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ReportFilters:
    return ReportFilters(
        companies=None if current_user.role == "admin" else list(get_user_company_codes(current_user, db)),
        company_codes=[code for code in company if code],
        fy_range=financial_year_range(financial_year),
        date_from=date_from,
        date_to=date_to,
        month_range=month_range(month) if month.strip() else None,
        vendor_code=vendor_code.strip(),
        section=section.strip(),
        search=data_search.strip(),
        basis=basis,
        period_from=period_from,
        period_to=period_to,
    )


@router.get("/options")
def report_options(filters: ReportFilters = Depends(_filters), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Dropdowns of the Reports page (vendors follow the companies picked)."""
    sections = {*category_report.section_options(db, filters), *issue_status_report.section_options(db, filters)}
    return {
        "companies": category_report.company_options(db, filters),
        "vendors": category_report.vendor_options(db, filters),
        "sections": sorted(sections),
    }


@router.get("/category/summary")
def category_summary(filters: ReportFilters = Depends(_filters), db: Session = Depends(get_db)) -> dict[str, Any]:
    """TDS Category Report: counts and totals per category.

    ``linesWithoutReport`` counts lines saved before report rows were kept;
    analysing their file again adds them. ``preparing``: the report rows of
    lines saved by an older version are still being worked out.
    """
    preparing = not totals_ready(db, filters.companies)
    return {
        **category_report.category_summary(db, filters),
        "preparing": preparing,
        "linesWithoutReport": 0 if preparing else category_report.lines_without_report(db, filters),
    }


@router.get("/category/rows", response_class=_FastJSONResponse)
def category_rows(
    tab: str = "all",
    status: str = "all",
    search: str = "",
    sort: str = "",
    descending: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=5000),
    totals: bool = True,
    filters: ReportFilters = Depends(_filters),
    db: Session = Depends(get_db),
):
    """One page of the TDS Category Report (a tab, its status filter and search)."""
    return _FastJSONResponse(category_report.category_rows(
        db, filters, tab, status, search, sort, descending, page, page_size, totals,
    ))


@router.get("/category/months")
def category_months(
    tab: str = "all",
    status: str = "all",
    search: str = "",
    filters: ReportFilters = Depends(_filters),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Months with rows and how many, for the export dialog."""
    return {"months": category_report.category_months(db, filters, tab, status, search)}


@router.get("/issue-status/summary")
def issue_status_summary(
    filters: ReportFilters = Depends(_filters),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Open Issues & Correction Status: totals, and by age."""
    return issue_status_report.issue_status_summary(db, filters)


@router.get("/issue-status/rows", response_class=_FastJSONResponse)
def issue_status_rows(
    tab: str = "all",
    age: str = "",
    search: str = "",
    sort: str = "",
    descending: bool = False,
    page: int = Query(1, ge=1),
    page_size: int = Query(200, ge=1, le=5000),
    totals: bool = True,
    filters: ReportFilters = Depends(_filters),
    db: Session = Depends(get_db),
):
    """One page of saved issues (open and resolved, all runs, each once)."""
    return _FastJSONResponse(issue_status_report.issue_status_rows(
        db, filters, tab, age, search, sort, descending, page, page_size, totals,
    ))


@router.get("/issue-status/months")
def issue_status_months(
    tab: str = "all",
    age: str = "",
    search: str = "",
    filters: ReportFilters = Depends(_filters),
    db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Months with issues and how many, for the export dialog."""
    return {"months": issue_status_report.issue_status_months(db, filters, tab, age, search)}
