"""Stored totals over the saved ledger lines (GL Ledger, filter dropdowns, counts).

``ledger_lines`` grows by lakhs of wide rows a day, so adding them up on every
page load took minutes. Lines are summed here per company, posting month and
GL Ledger key (``ledger_totals``) and per vendor (``ledger_vendor_totals``)
after each run and manual correction; pages then add up a few thousand rows.

The totals are the same sums the pages worked out before, taken from the same
expressions (``line_measures``), so both ways give the same numbers. A filter
the totals do not hold (vendor, search, issue filters) is still answered from
the lines, and so are the days of a month only partly in the date range.
"""

from __future__ import annotations

import logging
import threading
from calendar import monthrange
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Iterable

from sqlalchemy import Integer, and_, case, cast, extract, func, insert, literal_column, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from db.models import LedgerGroup, LedgerLine, LedgerTotal, LedgerVendorTotal, StoredTotalsState

logger = logging.getLogger(__name__)

# GL Ledger row: company + GL + section + SAP rate + LDC certificate and rates.
GL_KEYS = ("company_code", "gl_account", "section_label", "sap_rate", "ldc_certificate", "ldc_rate", "ldc_expected_rate")
MEASURES = (
    "row_count", "local_amount", "base_amount", "tds_amount", "deducted_rows", "matched_rows",
    "mismatched_rows", "checked_base", "checked_tds", "issue_rows",
)
_DIMENSIONS = ("company_code", "gl_account", "section", "section_label", "sap_rate", "ldc_certificate", "ldc_rate", "ldc_expected_rate", "profit_center")


def line_measures() -> dict[str, Any]:
    """The GL Ledger sums over ledger lines, by column name of LedgerTotal."""
    base = func.abs(func.coalesce(LedgerLine.base_amount, 0))
    tds = func.coalesce(LedgerLine.tds_amount, 0)
    skipped = or_(LedgerLine.rate_check_na.is_(True), and_(tds == 0, LedgerLine.has_open_issue.is_(False)))
    target = case((LedgerLine.ldc_certificate.isnot(None), LedgerLine.ldc_expected_rate), else_=LedgerLine.sap_rate)
    off_by = func.abs(base * target / 100 - tds)
    checked = and_(~skipped, tds > 0, target.isnot(None), base > 0)
    matched = and_(checked, off_by <= 1)
    mismatched = and_(~skipped, or_(tds == 0, and_(checked, off_by > 1)))
    return {
        "row_count": func.count(LedgerLine.id),
        "local_amount": func.sum(func.coalesce(LedgerLine.local_amount, 0)),
        "base_amount": func.sum(base),
        "tds_amount": func.sum(tds),
        "deducted_rows": func.sum(case((tds > 0, 1), else_=0)),
        "matched_rows": func.sum(case((matched, 1), else_=0)),
        "mismatched_rows": func.sum(case((mismatched, 1), else_=0)),
        "checked_base": func.sum(case((~skipped, base), else_=0)),
        "checked_tds": func.sum(case((~skipped, tds), else_=0)),
        "issue_rows": func.sum(case((LedgerLine.has_open_issue.is_(True), 1), else_=0)),
    }


def total_measures() -> dict[str, Any]:
    """The same sums over stored totals."""
    return {name: func.sum(getattr(LedgerTotal, name)) for name in MEASURES}


# ---------------------------------------------------------------- periods

def month_number(day: date) -> int:
    return day.year * 100 + day.month


def _line_month():
    """A line's posting month as YYYYMM (NULL without a posting date)."""
    return cast(
        extract("year", LedgerLine.posting_date) * literal_column("100") + extract("month", LedgerLine.posting_date),
        Integer,
    )


@dataclass
class Period:
    """A date range as whole months (from the totals) plus the odd days at its ends (from the lines)."""

    start: date | None
    end: date | None
    month_from: int | None = None
    month_to: int | None = None
    has_months: bool = True
    edges: list[tuple[date, date]] = field(default_factory=list)

    def month_conditions(self, column) -> list[Any]:
        conditions = []
        if self.month_from is not None:
            conditions.append(column >= self.month_from)
        if self.month_to is not None:
            conditions.append(column <= self.month_to)
        return conditions


def _month_end(day: date) -> date:
    return day.replace(day=monthrange(day.year, day.month)[1])


def month_range(month: str) -> tuple[date, date] | None:
    """'2026-07' -> (2026-07-01, 2026-07-31)."""
    try:
        year, number = (int(part) for part in month.strip().split("-")[:2])
        start = date(year, number, 1)
    except (TypeError, ValueError):
        return None
    return start, _month_end(start)


def _shift_month(number: int, step: int) -> int:
    year, month = divmod(number, 100)
    index = year * 12 + month - 1 + step
    return (index // 12) * 100 + index % 12 + 1


def split_period(starts: Iterable[date | None], ends: Iterable[date | None]) -> Period:
    """The part of every range in common, split into whole months and edge days."""
    start = max((day for day in starts if day), default=None)
    end = min((day for day in ends if day), default=None)
    period = Period(start, end)
    if start and end and start > end:
        period.has_months = False
        return period
    if start:
        period.month_from = month_number(start)
        if start.day != 1:
            period.month_from = _shift_month(period.month_from, 1)
            period.edges.append((start, min(_month_end(start), end) if end else _month_end(start)))
    if end:
        period.month_to = month_number(end)
        if end != _month_end(end):
            period.month_to = _shift_month(period.month_to, -1)
            first = end.replace(day=1)
            if not (start and start.day != 1 and month_number(start) == month_number(end)):
                period.edges.append((max(first, start) if start else first, end))
    if period.month_from is not None and period.month_to is not None and period.month_from > period.month_to:
        period.has_months = False
    return period


# ---------------------------------------------------------------- upkeep

# One rebuild at a time in this process. Waiting here, not on database row
# locks, means a wait can be long without the database giving up on it.
TOTALS_LOCK = threading.RLock()


def _ensure_state(db: Session, companies: list[str]) -> None:
    """A state row for every company (two runs may both be the first to need it)."""
    known = {row[0] for row in db.query(StoredTotalsState.company_code).filter(StoredTotalsState.company_code.in_(companies))}
    for company in companies:
        if company in known:
            continue
        try:
            with db.begin_nested():
                db.add(StoredTotalsState(company_code=company, dirty=True, refreshed_at=None))
        except IntegrityError:
            pass  # another run added it meanwhile


def rebuild_and_commit(db: Session, companies: list[str], months: Iterable[int | None] | None = None, ready: bool = False) -> None:
    """Rebuild the totals in a transaction of their own (``ready``: and note them as up to date).

    The state rows are locked first, so another process cannot add the same
    totals a second time. MySQL reads the lines as READ COMMITTED: in its
    default mode the rebuild would lock every line it adds up, and a correction
    saved meanwhile would wait for it and fail.
    """
    companies = sorted(set(companies))
    if not companies:
        return
    with TOTALS_LOCK:
        db.commit()
        _ensure_state(db, companies)
        db.commit()
        if db.get_bind().dialect.name == "mysql":
            db.connection(execution_options={"isolation_level": "READ COMMITTED"})
        db.query(StoredTotalsState).filter(StoredTotalsState.company_code.in_(companies)).order_by(
            StoredTotalsState.company_code,
        ).with_for_update().populate_existing().all()
        rebuild_totals(db, companies, months)
        if ready:
            mark_ready(db, companies)
        db.commit()


def rebuild_after_correction(db: Session, company: str, months: set[int | None]) -> None:
    """Rebuild the months of one corrected document.

    While a run is finishing its own rebuild (minutes on a large ledger) the
    user does not wait for it: the months are rebuilt right after, in the background.
    """
    bind = db.get_bind()

    def rebuild(session: Session) -> None:
        try:
            rebuild_and_commit(session, [company], months)
        except Exception:  # noqa: BLE001 - the correction itself is saved
            logger.exception("Stored totals of company %s were not updated after a correction", company)
            session.rollback()
            # Rebuilt in full by the company's next run, or at the next start.
            mark_dirty(session, [company])

    def later() -> None:
        with Session(bind=bind, autoflush=False) as session:
            rebuild(session)

    if TOTALS_LOCK.acquire(blocking=False):
        try:
            rebuild(db)
        finally:
            TOTALS_LOCK.release()
    else:
        threading.Thread(target=later, name="totals-after-correction", daemon=True).start()


def mark_dirty(db: Session, companies: Iterable[str]) -> list[str]:
    """Note that these companies' totals will no longer match their lines. Commits.

    Returns the companies that were not up to date even before this change:
    their totals have to be rebuilt in full, not only for the changed months.
    """
    companies = sorted(set(companies))
    if not companies:
        return []
    up_to_date = {
        row[0] for row in db.query(StoredTotalsState.company_code)
        .filter(StoredTotalsState.company_code.in_(companies), StoredTotalsState.dirty.is_(False))
    }
    _ensure_state(db, companies)
    db.query(StoredTotalsState).filter(StoredTotalsState.company_code.in_(companies)).update(
        {StoredTotalsState.dirty: True}, synchronize_session=False,
    )
    # Committed before the lines change: the run's transaction then holds no
    # lock on these rows, and a run cut off later still counts as unfinished.
    db.commit()
    return [company for company in companies if company not in up_to_date]


def mark_ready(db: Session, companies: Iterable[str]) -> None:
    companies = sorted(set(companies))
    _ensure_state(db, companies)
    db.query(StoredTotalsState).filter(StoredTotalsState.company_code.in_(companies)).update(
        {StoredTotalsState.dirty: False, StoredTotalsState.refreshed_at: datetime.now(timezone.utc)},
        synchronize_session=False,
    )


def companies_with_lines(db: Session) -> list[str]:
    return sorted(row[0] for row in db.query(LedgerGroup.company_code).distinct())


def companies_to_rebuild(db: Session) -> list[str]:
    """Companies whose totals were never built, or whose last run stopped before rebuilding them."""
    ready = {
        row.company_code
        for row in db.query(StoredTotalsState).filter(StoredTotalsState.dirty.is_(False), StoredTotalsState.refreshed_at.isnot(None))
    }
    dirty = {row.company_code for row in db.query(StoredTotalsState).filter(StoredTotalsState.dirty.is_(True))}
    return sorted((set(companies_with_lines(db)) - ready) | dirty)


def totals_ready(db: Session, companies: Iterable[str] | None, company_code: str = "") -> bool:
    """Whether every company in scope has had its totals built (else pages add up the lines).

    While a run is being saved its companies are dirty; the totals then still
    show the state before the run, and are rebuilt when it finishes.
    """
    built = {row[0] for row in db.query(StoredTotalsState.company_code).filter(StoredTotalsState.refreshed_at.isnot(None))}
    if company_code:
        scope = {company_code}
    elif companies is not None:
        scope = set(companies)
    else:
        return set(companies_with_lines(db)) <= built
    if scope <= built:
        return True
    return (scope & set(companies_with_lines(db))) <= built


def rebuild_totals(db: Session, companies: list[str], months: Iterable[int | None] | None = None) -> None:
    """Work out the stored totals of the companies again (only ``months`` when given). Does not commit."""
    companies = sorted(set(companies))
    if not companies:
        return
    line_filter: list[Any] = [LedgerLine.company_code.in_(companies)]
    total_filters: dict[Any, list[Any]] = {
        model: [model.company_code.in_(companies)] for model in (LedgerTotal, LedgerVendorTotal)
    }
    if months is not None:
        months = set(months)
        dated = sorted(month for month in months if month is not None)
        line_options = [
            LedgerLine.posting_date.between(date(month // 100, month % 100, 1), _month_end(date(month // 100, month % 100, 1)))
            for month in dated
        ]
        if None in months:
            line_options.append(LedgerLine.posting_date.is_(None))
        if not line_options:
            return
        line_filter.append(or_(*line_options))
        for model, conditions in total_filters.items():
            options = [model.month.in_(dated)] if dated else []
            if None in months:
                options.append(model.month.is_(None))
            conditions.append(or_(*options))

    for model, conditions in total_filters.items():
        db.query(model).filter(*conditions).delete(synchronize_session=False)

    month = _line_month()
    doc_type = func.upper(LedgerLine.doc_type)
    dimensions = [getattr(LedgerLine, name) for name in _DIMENSIONS]
    measures = line_measures()
    db.execute(
        insert(LedgerTotal).from_select(
            [*_DIMENSIONS, "month", "doc_type", *measures],
            select(*dimensions, month, doc_type, *measures.values()).where(*line_filter).group_by(*dimensions, month, doc_type),
        ),
        execution_options={"synchronize_session": False},
    )
    tds = func.coalesce(LedgerLine.tds_amount, 0)
    vendor = (LedgerLine.company_code, LedgerLine.vendor_code, LedgerLine.vendor_name)
    db.execute(
        insert(LedgerVendorTotal).from_select(
            ["company_code", "vendor_code", "vendor_name", "month", "row_count", "deducted_rows"],
            select(*vendor, month, func.count(LedgerLine.id), func.sum(case((tds != 0, 1), else_=0)))
            .where(*line_filter).group_by(*vendor, month),
        ),
        execution_options={"synchronize_session": False},
    )
    db.flush()


def rebuild_pending() -> None:
    """Build totals that are missing or were left behind by a stopped run (backend start)."""
    from db.database import SessionLocal
    from services.ledger_store import refresh_issue_state

    try:
        with SessionLocal() as db:
            pending = companies_to_rebuild(db)
        for company in pending:
            started = datetime.now()
            with SessionLocal() as db:
                refresh_issue_state(db, [company])
            logger.warning("Stored totals for company %s rebuilt in %s", company or "(blank)", datetime.now() - started)
    except Exception:  # noqa: BLE001 - pages still work from the lines
        logger.exception("Rebuilding stored totals failed; pages use the saved lines until the next run")
