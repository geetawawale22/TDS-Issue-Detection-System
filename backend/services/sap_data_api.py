"""Mahindra SAP data API (BigQuery query service) — read SAP tables directly.

One endpoint, POST {SAP_DATA_API_URL} with a bearer token, body:

    {"Table_View_Name": "ZAPI_TDS_EXEMPTION", "PageNo": 1, "PageSize": 1000,
     "otherConditions": "Company_Code = '1001'"}

and the rows come back under "data". ``otherConditions`` is the API's own
filter (a SQL-style condition). The URL and token live in backend/.env:

    SAP_DATA_API_URL=https://bigqueryapi.m-devsecops.com/query
    SAP_DATA_API_TOKEN=<bearer token>

The token never leaves the backend. The host is only reachable from
Mahindra's network (VPN); elsewhere its name does not resolve.

For now this only fetches and returns rows so their structure can be
checked (Settings → SAP Data API). Mapping them into LDC Master or the
TDS analysis comes once the structure is confirmed; Excel uploads stay.
"""

from __future__ import annotations

import hashlib
import os
import re
import time
from dataclasses import dataclass, field
from typing import Any

import requests

TIMEOUT_SECONDS = 60
# Largest page we ask the API for; it may cap pages lower itself.
MAX_PAGE_SIZE = 5000
# Error bodies are shown to the admin; keep them short.
_ERROR_BODY_LIMIT = 500


class SapDataApiError(Exception):
    """The call failed; ``message`` says why in plain words for the UI."""

    def __init__(self, message: str, status_code: int | None = None):
        super().__init__(message)
        self.message = message
        self.status_code = status_code


@dataclass
class SapPage:
    rows: list[dict[str, Any]]
    # Top-level response fields other than "data" (e.g. a total count), as sent.
    meta: dict[str, Any] = field(default_factory=dict)
    elapsed_ms: int = 0


def _url() -> str:
    return (os.getenv("SAP_DATA_API_URL") or "").strip()


def _token() -> str:
    token = (os.getenv("SAP_DATA_API_TOKEN") or "").strip()
    # Accept the token pasted with or without its "Bearer " prefix.
    return token[7:].strip() if token.lower().startswith("bearer ") else token


def config() -> dict[str, Any]:
    """What the UI may know about the connection (never the token)."""
    return {"url": _url() or None, "configured": bool(_url() and _token())}


def _reason(exc: Exception) -> str:
    """The underlying cause from a requests error, kept short, never showing the token."""
    text = str(exc).strip()
    if _token():
        text = text.replace(_token(), "***")
    return text[-300:]


def _host() -> str:
    return requests.utils.urlparse(_url()).hostname or _url()


def query(table: str, page_no: int = 1, page_size: int = 1000, other_conditions: str = "") -> SapPage:
    """One page of ``table``. Raises SapDataApiError with a readable reason."""
    if not _url() or not _token():
        raise SapDataApiError("SAP data API is not configured: set SAP_DATA_API_URL and SAP_DATA_API_TOKEN in backend/.env.")
    body = {
        "Table_View_Name": table,
        "PageNo": page_no,
        "PageSize": page_size,
        "otherConditions": other_conditions or "",
    }
    started = time.monotonic()
    try:
        response = requests.post(
            _url(),
            json=body,
            headers={"Authorization": f"Bearer {_token()}", "Accept": "application/json"},
            timeout=TIMEOUT_SECONDS,
        )
    # SSLError and ProxyError are ConnectionErrors too, so they are caught first.
    except requests.exceptions.SSLError as exc:
        raise SapDataApiError(
            f"SSL certificate check failed for {_host()}. The company network re-signs HTTPS traffic: install "
            "pip-system-certs in the backend venv (python -m pip install pip-system-certs) or set "
            f"REQUESTS_CA_BUNDLE in backend/.env to the company root certificate, then restart the backend. ({_reason(exc)})"
        ) from exc
    except requests.exceptions.ProxyError as exc:
        raise SapDataApiError(f"The network proxy refused the call to {_host()}. Check the proxy settings with IT. ({_reason(exc)})") from exc
    except requests.exceptions.ConnectionError as exc:
        text = str(exc).lower()
        if "resolve" in text or "getaddrinfo" in text or "name or service not known" in text:
            raise SapDataApiError(
                f"Cannot find the API server {_host()}. It is only reachable from Mahindra's network — "
                "connect to the Mahindra VPN on the machine running the backend and try again."
            ) from exc
        raise SapDataApiError(f"Cannot connect to the API server {_host()}: the connection was refused or dropped. ({_reason(exc)})") from exc
    except requests.exceptions.Timeout as exc:
        raise SapDataApiError(f"The API did not answer within {TIMEOUT_SECONDS} seconds. Try a smaller page size.") from exc
    except requests.exceptions.RequestException as exc:
        raise SapDataApiError(f"The API call failed: {exc.__class__.__name__}.") from exc
    elapsed_ms = int((time.monotonic() - started) * 1000)

    if response.status_code in (401, 403):
        raise SapDataApiError(
            f"The API rejected the token ({response.status_code}). Check SAP_DATA_API_TOKEN in backend/.env — it may have expired.",
            response.status_code,
        )
    if response.status_code >= 400:
        raise SapDataApiError(
            f"The API returned {response.status_code}: {response.text[:_ERROR_BODY_LIMIT]}",
            response.status_code,
        )
    try:
        payload = response.json()
    except ValueError as exc:
        raise SapDataApiError(f"The API did not return JSON: {response.text[:_ERROR_BODY_LIMIT]}") from exc

    if isinstance(payload, list):
        return SapPage(rows=[row for row in payload if isinstance(row, dict)], elapsed_ms=elapsed_ms)
    if not isinstance(payload, dict):
        raise SapDataApiError("The API returned JSON in an unexpected shape (neither a list nor an object).")
    rows = payload.get("data")
    if rows is None:
        rows = []
    if not isinstance(rows, list):
        raise SapDataApiError('The API response has a "data" field that is not a list.')
    meta = {key: value for key, value in payload.items() if key != "data"}
    return SapPage(rows=[row for row in rows if isinstance(row, dict)], meta=meta, elapsed_ms=elapsed_ms)


# Safety cap for fetch_all: stop instead of pulling an unbounded table.
MAX_FETCH_ROWS = 500_000


class RowDeduplicator:
    """Drops rows already seen in this pull (identical in every field).

    Paging without a fixed sort order can return one row on two pages (and
    leave another out). A view row is one withholding entry of one SAP line,
    so two rows identical in every field are the same entry sent twice.
    Keeps a 16-byte digest per row, not the row.
    """

    def __init__(self) -> None:
        self._seen: set[bytes] = set()
        self.repeated = 0

    @staticmethod
    def _digest(row: dict[str, Any]) -> bytes:
        text = repr(sorted((str(key), repr(value)) for key, value in row.items()))
        return hashlib.blake2b(text.encode("utf-8"), digest_size=16).digest()

    def new_rows(self, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        fresh = []
        for row in rows:
            digest = self._digest(row)
            if digest in self._seen:
                self.repeated += 1
                continue
            self._seen.add(digest)
            fresh.append(row)
        return fresh


def fetch_all(table: str, other_conditions: str = "", page_size: int = MAX_PAGE_SIZE, max_rows: int = MAX_FETCH_ROWS) -> list[dict[str, Any]]:
    """Every row of ``table`` matching ``other_conditions``, page by page.

    Stops at the first short page, or when the API's total (if it sends one)
    is reached. Raises SapDataApiError if more than ``max_rows`` match, so a
    missing filter does not silently analyse a partial table. A row sent
    again on a later page is dropped, and if fewer rows than the API's total
    arrive, SapDataApiError is raised instead of returning part of the data.
    """
    rows: list[dict[str, Any]] = []
    seen = RowDeduplicator()
    received = 0
    total = None
    page_no = 1
    previous_first: dict[str, Any] | None = None
    stop = ""
    while True:
        page = query(table, page_no, page_size, other_conditions)
        page_total = _total(page.meta)
        if page_total is not None:
            total = page_total
        # An API that ignores PageNo would return page 1 forever.
        if page.rows and page_no > 1 and page.rows[0] == previous_first:
            stop = f"page {page_no} started with the same row as page {page_no - 1}"
            break
        received += len(page.rows)
        rows.extend(seen.new_rows(page.rows))
        if len(rows) > max_rows:
            raise SapDataApiError(
                f"More than {max_rows:,} rows match these filters. Narrow them (company code, date range) and try again."
            )
        if not page.rows:
            stop = f"page {page_no} was empty"
            break
        if len(page.rows) < page_size:
            stop = f"page {page_no} had {len(page.rows):,} rows (a full page is {page_size:,})"
            break
        if total is not None and received >= total:
            stop = f"the API's total of {total:,} rows was reached"
            break
        previous_first = page.rows[0]
        page_no += 1
    if total is not None and len(rows) < total:
        repeated = f" {seen.repeated:,} rows came twice." if seen.repeated else ""
        raise SapDataApiError(
            f"SAP returned only {len(rows):,} of {total:,} rows: fetching stopped because {stop}.{repeated} "
            "The SAP API is not giving every row exactly once across pages (its paged query needs a fixed "
            "sort order by a unique key). Narrow the date range, or ask the SAP API team to fix the sort order."
        )
    return rows


def _total(meta: dict[str, Any]) -> int | None:
    for key, value in meta.items():
        if key.lower() in {"total", "totalcount", "total_count", "totalrecords"}:
            try:
                return int(value)
            except (TypeError, ValueError):
                return None
    return None


# ---------------------------------------------------------------- company scope

COMPANY_COLUMN = "Company_Code"
_COMPANY_CODE = re.compile(r"^[A-Za-z0-9]{1,10}$")


def scoped_conditions(other_conditions: str, codes: list[str]) -> str:
    """``other_conditions`` limited to the company codes ``codes``.

    The condition text comes from the browser, so a crafted one could still
    reach other rows: callers also keep only the rows in ``codes`` after
    fetching (rows_in_companies). This clause makes SAP send the right rows
    (and totals) in the first place.
    """
    safe = [code for code in codes if _COMPANY_CODE.match(code)]
    if not safe:
        raise ValueError("No valid company code to limit the pull to.")
    quoted = ", ".join("'" + code + "'" for code in safe)
    clause = f"{COMPANY_COLUMN} IN ({quoted})"
    other_conditions = other_conditions.strip()
    return f"{clause} AND ({other_conditions})" if other_conditions else clause


def _company_text(value: Any) -> str:
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return "" if value is None else str(value).strip()


def rows_in_companies(rows: list[dict[str, Any]], codes: list[str] | tuple[str, ...]) -> list[dict[str, Any]]:
    """The rows whose company code is one of ``codes`` (a row without one is dropped)."""
    from ingestion.sap_translator import _field_lookup_keys

    allowed = set(codes)
    columns_by_layout: dict[tuple, tuple] = {}
    kept = []
    for row in rows:
        layout = tuple(row)
        columns = columns_by_layout.get(layout)
        if columns is None:
            columns = columns_by_layout[layout] = _field_lookup_keys(layout, "company_code")
        code = next((_company_text(row[name]) for name in columns if _company_text(row.get(name))), "")
        if code in allowed:
            kept.append(row)
    return kept
