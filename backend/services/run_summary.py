"""The latest analysis, loaded from the server instead of the browser's copy.

The browser keeps a copy of the last analysis, but it is gone after a sign-out,
on another machine, and never has a scheduled SAP pull. So each run also keeps
what the browser shows of it without its rows (totals, LDC utilization, FY,
vendor / section lists) in rule_runs.summary; its rows are in upload_rows. The
browser then opens it like a large SAP pull ("serverOnly"): every page reads
its rows from the server.
"""

from __future__ import annotations

import json
import logging
from collections import Counter
from typing import Any, Iterable

from sqlalchemy.orm import Session

from db.models import RuleRun, UploadRow

logger = logging.getLogger(__name__)

_KEPT = ("fileName", "fileNames", "stats", "vendors", "sections", "ldcUtilization")


def financial_year_of(posting_dates: Iterable[Any]) -> str | None:
    """The Indian FY most rows fall in ('FY 2025-26'), as the browser's dominantFinancialYear picks it."""
    counts: Counter[str] = Counter()
    for posted in posting_dates:
        if posted:
            start = posted.year if posted.month >= 4 else posted.year - 1
            counts[f"FY {start}-{str(start + 1)[-2:]}"] += 1
    return counts.most_common(1)[0][0] if counts else None


def save_run_summary(db: Session, run_id: int, result: dict[str, Any], financial_year: str | None) -> None:
    """Keep the run's summary. Never blocks the analysis: a failure is only logged."""
    try:
        run = db.get(RuleRun, run_id)
        if run is None:
            return
        summary = {key: result.get(key) for key in _KEPT}
        summary["financialYear"] = financial_year
        summary["tracking"] = result.get("tracking") or {}
        run.summary = json.dumps(summary, default=str)
        db.commit()
    except Exception:  # noqa: BLE001
        db.rollback()
        logger.exception("Saving the summary of run %s failed", run_id)


def run_companies(run: RuleRun) -> set[str]:
    return {code for code in (run.company_codes or "").split(",") if code and code != "—"}


def latest_analysis(db: Session, run: RuleRun, codes: list[str] | None) -> dict[str, Any] | None:
    """The run as the browser loads an analysis result, for a user who sees ``codes`` (None = all).

    A run that also covered companies the user does not see keeps only what
    can be split by company (LDC utilization); its totals and vendor / section
    lists are left out, and the pages count the user's own rows on the server.
    """
    if not run.summary:
        return None
    summary = json.loads(run.summary)
    stats = summary.get("stats") or {}
    vendors = summary.get("vendors") or []
    sections = summary.get("sections") or []
    ldc = summary.get("ldcUtilization") or []
    if codes is not None and not run_companies(run) <= set(codes):
        allowed = set(codes)
        ldc = [row for row in ldc if row.get("companyCode") in allowed]
        stats, vendors, sections = {}, [], []
    tracking = {**(summary.get("tracking") or {}), "runId": run.id}
    return {
        "uploadId": f"run-{run.id}",
        "fileName": summary.get("fileName") or run.file_name,
        "fileNames": summary.get("fileNames") or [],
        "companyCode": None,
        "serverOnly": True,
        # False when the run's rows were cleared (only the newest runs keep them).
        "rowsAvailable": db.query(UploadRow.id).filter(UploadRow.run_id == run.id).first() is not None,
        "financialYear": summary.get("financialYear"),
        "createdAt": run.created_at.isoformat() if run.created_at else None,
        "issues": [],
        "stats": stats,
        "vendors": vendors,
        "sections": sections,
        "thresholdVendors": [],
        "ldcUtilization": ldc,
        "tdsCases": [],
        "caseStats": {},
        "caseLedger": [],
        "validationRows": [],
        "unrecognizedColumns": [],
        "errors": [],
        "tracking": tracking,
    }
