"""SAP data API — read rows straight from Mahindra's SAP query service.

Admins and accountants. The vendor line item and exemption views are always
limited to the user's company codes (an admin's: the configured ones), both in
the condition sent to SAP and by checking every returned row. Accountants may
only read those two views; an admin may also preview any other view, unlimited.

/query previews one page; /export downloads every matching row as CSV;
/duplicates lists the rows repeated in full across every matching row. /analyse runs the TDS analysis on every matching
vendor line item, exactly like an Excel upload (the run is saved, so every
page shows it), and /import-ldc saves exemption rows into LDC Master like the
certificate upload. See services/sap_data_api.py.
"""

from __future__ import annotations

import shutil
import tempfile
import threading
import time
from typing import Any

import pandas as pd
from fastapi import APIRouter, Depends, HTTPException, Response, status
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from api.issues import analyse_frame
from api.ldc import _normalise_columns, import_certificate_frame
from core.dependencies import get_current_user, get_user_company_codes, require_admin
from db.database import get_db
from db.models import User
from services import sap_analysis_job, sap_data_api
from services.sap_data_api import MAX_PAGE_SIZE, SapDataApiError

router = APIRouter(prefix="/sap-data", tags=["SAP Data API"])


TABLE_PATTERN = r"^[A-Za-z0-9_/]+$"  # SAP table / view names
# Room for long pasted lists of document / vendor numbers (IN (...)).
CONDITIONS_MAX = 20000


VENDOR_ITEMS_VIEW = "ZAPI_TDS_VENDOR_ITEMS"
EXEMPTION_VIEW = "ZAPI_TDS_EXEMPTION"
# Views with a Company_Code column, limited to the user's company codes.
COMPANY_VIEWS = (VENDOR_ITEMS_VIEW, EXEMPTION_VIEW)


def _company_scope(
    user: User, db: Session, table: str, company_code: str = "", views: tuple[str, ...] = COMPANY_VIEWS,
) -> list[str] | None:
    """Company codes a pull from ``table`` is limited to: ``company_code`` when
    one is picked, otherwise all of the user's. None for an admin reading a
    view outside COMPANY_VIEWS. ``views``: the views an accountant may use here."""
    if table not in COMPANY_VIEWS:
        if user.role == "admin":
            return None
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your account can only read the vendor line item and exemption views.")
    if user.role != "admin" and table not in views:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Your account cannot use this view here.")
    codes = list(get_user_company_codes(user, db))
    code = company_code.strip()
    if code:
        if code not in codes:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=f"You do not have access to company code {code}.")
        return [code]
    if not codes:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="No company codes are assigned to your account.")
    return codes


def _conditions(other_conditions: str, codes: list[str] | None) -> str:
    other_conditions = other_conditions.strip()
    return other_conditions if codes is None else sap_data_api.scoped_conditions(other_conditions, codes)


class QueryRequest(BaseModel):
    table: str = Field(..., min_length=1, max_length=60, pattern=TABLE_PATTERN)
    page_no: int = Field(1, ge=1)
    page_size: int = Field(1000, ge=1, le=MAX_PAGE_SIZE)
    other_conditions: str = Field("", max_length=CONDITIONS_MAX)


class FetchAllRequest(BaseModel):
    table: str = Field(..., min_length=1, max_length=60, pattern=TABLE_PATTERN)
    other_conditions: str = Field("", max_length=CONDITIONS_MAX)
    # Company the filter is for ("" = all); stamped on rows without one.
    company_code: str = Field("", max_length=20)
    # Also save "correct" rule results (e.g. TDS Deducted as per LDC) as
    # issues. Off, as for a file upload: they are not problems.
    include_informational: bool = False


def _fetch_frame(request: FetchAllRequest, codes: list[str] | None) -> pd.DataFrame:
    try:
        rows = sap_data_api.fetch_all(request.table.strip(), _conditions(request.other_conditions, codes))
    except SapDataApiError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=exc.message) from exc
    if codes is not None:
        rows = sap_data_api.rows_in_companies(rows, codes)
    if not rows:
        raise HTTPException(status_code=422, detail="No rows match these filters, so there is nothing to process.")
    frame = pd.DataFrame(rows)
    frame.columns = [str(column).strip() for column in frame.columns]
    # Blank strings from the API count as empty, like empty Excel cells.
    return frame.replace(r"^\s*$", None, regex=True)


@router.get("/config")
def get_config(current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    config = sap_data_api.config()
    # The service address is for admins only.
    return config if current_user.role == "admin" else {**config, "url": None}


@router.post("/query")
def run_query(request: QueryRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    table = request.table.strip()
    codes = _company_scope(current_user, db, table)
    try:
        page = sap_data_api.query(table, request.page_no, request.page_size, _conditions(request.other_conditions, codes))
    except SapDataApiError as exc:
        # 502: the upstream API failed, not this request.
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail=exc.message) from exc
    rows = page.rows if codes is None else sap_data_api.rows_in_companies(page.rows, codes)
    return {
        "table": table,
        "pageNo": request.page_no,
        "pageSize": request.page_size,
        "rowCount": len(rows),
        "rows": rows,
        "meta": page.meta,
        "elapsedMs": page.elapsed_ms,
    }


class ExportRequest(BaseModel):
    table: str = Field(..., min_length=1, max_length=60, pattern=TABLE_PATTERN)
    other_conditions: str = Field("", max_length=CONDITIONS_MAX)


@router.post("/export")
def export_rows(request: ExportRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> FileResponse:
    """Every row matching the filters as one CSV (the preview's "Download all")."""
    table = request.table.strip()
    codes = _company_scope(current_user, db, table)
    workdir = tempfile.mkdtemp(prefix="tds-sap-export-")
    try:
        path, rows, warning = sap_analysis_job.export_csv(table, _conditions(request.other_conditions, codes), workdir, codes)
    except SapDataApiError as exc:
        shutil.rmtree(workdir, ignore_errors=True)
        code = status.HTTP_422_UNPROCESSABLE_ENTITY if exc.status_code == 422 else status.HTTP_502_BAD_GATEWAY
        raise HTTPException(status_code=code, detail=exc.message) from exc
    except BaseException:
        shutil.rmtree(workdir, ignore_errors=True)
        raise
    headers = {"X-Row-Count": str(rows), "Access-Control-Expose-Headers": "X-Row-Count, X-Export-Warning"}
    if warning:
        # Header values must be latin-1; the warning is plain text but drop anything else.
        headers["X-Export-Warning"] = warning.encode("latin-1", "ignore").decode("latin-1")
    return FileResponse(
        path,
        media_type="text/csv",
        filename=f"{table}-all.csv",
        headers=headers,
        background=BackgroundTask(shutil.rmtree, workdir, ignore_errors=True),
    )


class DuplicatesRequest(BaseModel):
    table: str = Field(..., min_length=1, max_length=60, pattern=TABLE_PATTERN)
    other_conditions: str = Field("", max_length=CONDITIONS_MAX)
    page_no: int = Field(1, ge=1)
    page_size: int = Field(500, ge=1, le=MAX_PAGE_SIZE)
    # True on a new preview: pull from SAP again instead of the cached result.
    refresh: bool = False


# Duplicate scans by (user, table, conditions): paging through the duplicate
# rows does not pull every row from SAP again. Per backend process.
_DUPLICATES_TTL_SECONDS = 10 * 60
_DUPLICATES_MAX_ENTRIES = 8
_duplicates_cache: dict[tuple[int, str, str], tuple[float, dict[str, Any]]] = {}
_duplicates_lock = threading.Lock()


def _cached_duplicates(key: tuple[int, str, str]) -> dict[str, Any] | None:
    with _duplicates_lock:
        entry = _duplicates_cache.get(key)
        if entry and time.monotonic() - entry[0] < _DUPLICATES_TTL_SECONDS:
            return entry[1]
        _duplicates_cache.pop(key, None)
        return None


def _cache_duplicates(key: tuple[int, str, str], found: dict[str, Any]) -> None:
    with _duplicates_lock:
        _duplicates_cache[key] = (time.monotonic(), found)
        while len(_duplicates_cache) > _DUPLICATES_MAX_ENTRIES:
            _duplicates_cache.pop(min(_duplicates_cache, key=lambda k: _duplicates_cache[k][0]))


@router.post("/duplicates")
def duplicate_rows(
    request: DuplicatesRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """One page of the rows identical in every column to another row, among
    every row matching the filters (not just one preview page)."""
    table = request.table.strip()
    codes = _company_scope(current_user, db, table)
    conditions = _conditions(request.other_conditions, codes)
    key = (current_user.id, table, conditions)
    found = None if request.refresh else _cached_duplicates(key)
    if found is None:
        workdir = tempfile.mkdtemp(prefix="tds-sap-duplicates-")
        try:
            found = sap_analysis_job.find_duplicate_rows(table, conditions, workdir, codes)
        except SapDataApiError as exc:
            code = status.HTTP_422_UNPROCESSABLE_ENTITY if exc.status_code == 422 else status.HTTP_502_BAD_GATEWAY
            raise HTTPException(status_code=code, detail=exc.message) from exc
        finally:
            shutil.rmtree(workdir, ignore_errors=True)
        _cache_duplicates(key, found)
    items = found["items"]
    start = (request.page_no - 1) * request.page_size
    return {
        "table": table,
        "pageNo": request.page_no,
        "pageSize": request.page_size,
        "total": len(items),
        "groups": found["groups"],
        "scannedRows": found["scannedRows"],
        "items": items[start:start + request.page_size],
        "warning": found["warning"],
    }


@router.post("/analyse")
def analyse(request: FetchAllRequest, current_user: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Run the TDS analysis on every vendor line item matching the filters (like an Excel upload)."""
    codes = _company_scope(current_user, db, request.table.strip(), request.company_code)
    frame = _fetch_frame(request, codes)
    label = f"SAP API · {request.table.strip()}"
    return analyse_frame(
        frame,
        filename=label,
        filenames=[label],
        company_code=request.company_code,
        include_informational=request.include_informational,
        current_user=current_user,
        db=db,
        source="sap_api",
    )


@router.post("/analyse-jobs", status_code=status.HTTP_202_ACCEPTED)
def start_analyse_job(
    request: FetchAllRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db),
) -> dict[str, Any]:
    """Start the TDS analysis of every matching vendor line item in the
    background (any size; see services/sap_analysis_job.py). Poll the job."""
    table = request.table.strip()
    codes = _company_scope(current_user, db, table, request.company_code, views=(VENDOR_ITEMS_VIEW,))
    try:
        job = sap_analysis_job.start_job(
            current_user,
            table=table,
            other_conditions=_conditions(request.other_conditions, codes),
            company_code=request.company_code,
            include_informational=request.include_informational,
            allowed_codes=codes,
        )
    except sap_analysis_job.JobBusy as busy:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"A SAP analysis is already running ({busy.job.stage}). Wait for it to finish or stop it first.",
        ) from busy
    return job.public()


@router.get("/analyse-jobs/latest")
def latest_analyse_job(current_user: User = Depends(get_current_user)) -> dict[str, Any] | None:
    job = sap_analysis_job.latest_job(current_user)
    return job.public() if job else None


def _job_or_404(job_id: str, user: User):
    # Another user's job reads as unknown (an admin sees every job).
    job = sap_analysis_job.get_job(job_id, user)
    if job is None:
        # Jobs live in the backend process: a restart forgets them.
        raise HTTPException(status_code=404, detail="This analysis is no longer known to the backend (it was restarted).")
    return job


@router.get("/analyse-jobs/{job_id}")
def get_analyse_job(job_id: str, current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    return _job_or_404(job_id, current_user).public()


@router.get("/analyse-jobs/{job_id}/result")
def get_analyse_job_result(job_id: str, current_user: User = Depends(get_current_user)) -> Response:
    """Full result (rows for every page) of a pull small enough for one batch."""
    job = _job_or_404(job_id, current_user)
    if job.result is None:
        raise HTTPException(status_code=404, detail="This analysis has no full result to load (large pulls are only saved).")
    return Response(content=job.result, media_type="application/json")


@router.post("/analyse-jobs/{job_id}/stop")
def stop_analyse_job(job_id: str, current_user: User = Depends(get_current_user)) -> dict[str, Any]:
    _job_or_404(job_id, current_user)
    return sap_analysis_job.stop_job(job_id).public()


@router.post("/import-ldc")
def import_ldc(request: FetchAllRequest, current_user: User = Depends(get_current_user), db: Session = Depends(get_db)) -> dict[str, Any]:
    """Save every exemption row matching the filters into LDC Master (like the certificate upload)."""
    codes = _company_scope(current_user, db, request.table.strip(), request.company_code, views=(EXEMPTION_VIEW,))
    return import_certificate_frame(_normalise_columns(_fetch_frame(request, codes)), db)
