"""Fetching a large SAP pull (services/sap_analysis_job._fetch_pages), no network."""
import re

import pytest

from services import sap_analysis_job
from services.sap_analysis_job import AnalysisJob, _fetch_pages, _slice_condition
from services.sap_data_api import SapDataApiError, SapPage


def _job(other_conditions=""):
    return AnalysisJob(id="test", user_id=1, table="T", other_conditions=other_conditions, company_code="", include_informational=False)


def _serve(monkeypatch, pages, total):
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 2)
    monkeypatch.setattr(
        sap_analysis_job, "_query_with_retry",
        lambda job, page_no, conditions=None: SapPage(rows=pages.get(page_no, []), meta={"totalCount": total}),
    )


# --- page-by-page fallback (rows without a document number column) ---------

def test_a_row_sent_on_two_pages_is_analysed_once(monkeypatch):
    _serve(monkeypatch, {1: [{"n": 1}, {"n": 2}], 2: [{"n": 2}, {"n": 3}], 3: [{"n": 4}, {"n": 5}]}, total=5)
    job = _job()
    rows = [row["n"] for page in _fetch_pages(job) for row in page]
    assert rows == [1, 2, 3, 4, 5]
    assert (job.rows_fetched, job.duplicate_rows) == (5, 1)


def test_a_pull_short_of_the_api_total_is_analysed_with_a_warning(monkeypatch):
    # Paging stops after page 3 although the count query says 8 rows.
    _serve(monkeypatch, {1: [{"n": 1}, {"n": 2}], 2: [{"n": 3}, {"n": 4}], 3: [{"n": 5}, {"n": 6}]}, total=8)
    job = _job()
    rows = [row["n"] for page in _fetch_pages(job) for row in page]
    assert rows == [1, 2, 3, 4, 5, 6]
    assert "only 6 of 8 rows" in job.warning
    assert "the other 2 were not analysed" in job.warning
    assert "page 4 was empty" in job.warning
    assert "no document number column" in job.warning


def test_a_complete_pull_has_no_warning(monkeypatch):
    _serve(monkeypatch, {1: [{"n": 1}, {"n": 2}], 2: [{"n": 3}]}, total=3)
    job = _job()
    list(_fetch_pages(job))
    assert job.warning is None


# --- sliced fetch ------------------------------------------------------------

_SLICE = re.compile(r"ABS\(MOD\(FARM_FINGERPRINT\(.*\), (\d+)\)\) = (\d+)$")


class _ShuffledApi:
    """Fake SAP API over ``rows``: each query returns its rows in a different
    order (like BigQuery without ORDER BY), honours the slice condition with
    the document number standing in for the fingerprint, and reports the
    query's total."""

    def __init__(self, rows, page_size, reject_slices=False):
        self.rows = rows
        self.page_size = page_size
        self.reject_slices = reject_slices
        self.calls = 0
        self.conditions = []

    def __call__(self, job, page_no, conditions=None):
        conditions = job.other_conditions if conditions is None else conditions
        self.conditions.append(conditions)
        match = _SLICE.search(conditions)
        if match and self.reject_slices:
            raise SapDataApiError("Page 1: The API returned 400: bad condition", 400)
        rows = self.rows
        if match:
            modulus, index = int(match.group(1)), int(match.group(2))
            rows = [row for row in rows if row["Document_No"] % modulus == index]
        self.calls += 1
        shift = self.calls % max(len(rows), 1)
        shuffled = rows[shift:] + rows[:shift]
        start = (page_no - 1) * self.page_size
        return SapPage(rows=shuffled[start:start + self.page_size], meta={"totalCount": len(rows)})


def _sap_rows(count):
    return [{"Company_Code": "1001", "Fiscal_Year": "2026", "Document_No": n, "Line_Item": 1} for n in range(count)]


def test_a_pull_larger_than_a_page_is_fetched_in_slices_with_every_row_once(monkeypatch):
    rows = _sap_rows(23)
    # Two rows identical in every field are both real rows of the view: both kept.
    rows.append(dict(rows[5]))
    api = _ShuffledApi(rows, page_size=4)
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 4)
    monkeypatch.setattr(sap_analysis_job, "_query_with_retry", api)
    job = _job("Company_Code = '1001'")

    fetched = [row for page in _fetch_pages(job) for row in page]

    assert sorted(row["Document_No"] for row in fetched) == sorted(row["Document_No"] for row in rows)
    assert job.rows_fetched == job.expected_rows == 24
    assert job.duplicate_rows == 0
    assert job.warning is None
    # The user's filter is kept, in brackets, on every slice query.
    assert all(c.startswith("(Company_Code = '1001') AND ABS(MOD(") for c in api.conditions[1:])


def test_a_pull_that_fits_one_page_is_one_query(monkeypatch):
    api = _ShuffledApi(_sap_rows(3), page_size=4)
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 4)
    monkeypatch.setattr(sap_analysis_job, "_query_with_retry", api)
    job = _job()
    assert len([row for page in _fetch_pages(job) for row in page]) == 3
    assert api.calls == 1


def test_a_refused_slice_condition_falls_back_to_page_by_page(monkeypatch):
    api = _ShuffledApi(_sap_rows(6), page_size=4, reject_slices=True)
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 4)
    monkeypatch.setattr(sap_analysis_job, "_query_with_retry", api)
    job = _job()
    list(_fetch_pages(job))
    assert job.pages_fetched == 2  # pages 1 and 2, not slices
    if job.warning:
        assert "refused the condition" in job.warning


def test_slice_condition_shape():
    condition = _slice_condition("A = 1 OR B = 2", ["Company_Code", "Document_No"], 8, 3)
    assert condition == (
        "(A = 1 OR B = 2) AND ABS(MOD(FARM_FINGERPRINT(CONCAT("
        "COALESCE(CAST(Company_Code AS STRING), ''), '|', COALESCE(CAST(Document_No AS STRING), ''))), 8)) = 3"
    )
    assert _slice_condition("", ["Document_No"], 2, 0).startswith("ABS(MOD(")


@pytest.mark.parametrize("modulus,index", [(2, 0), (2, 1), (3, 2)])
def test_slices_split_exactly(modulus, index):
    # Slice k of m is the union of slices k + j*m of m*f (ABS after MOD, as in SQL).
    def slice_of(h, m):
        return abs(int(abs(h) % m))  # MOD sign follows the dividend; ABS makes it |h| mod m
    hashes = list(range(-50, 50))
    parent = {h for h in hashes if slice_of(h, modulus) == index}
    children = {h for j in range(3) for h in hashes if slice_of(h, modulus * 3) == index + j * modulus}
    assert parent == children


# --- "Download all" CSV export ------------------------------------------------

def test_export_csv_writes_every_row_of_a_sliced_pull(monkeypatch, tmp_path):
    import csv

    rows = _sap_rows(23)
    rows[3]["Extra"] = {"a": 1}  # a field only some rows have; nested values as JSON
    api = _ShuffledApi(rows, page_size=4)
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 4)
    monkeypatch.setattr(sap_analysis_job, "_query_with_retry", api)

    path, count, warning = sap_analysis_job.export_csv("T", "Company_Code = '1001'", str(tmp_path))

    with open(path, newline="", encoding="utf-8-sig") as source:
        written = list(csv.DictReader(source))
    assert (count, warning) == (23, None)
    assert sorted(int(row["Document_No"]) for row in written) == list(range(23))
    assert list(written[0]) == ["Company_Code", "Fiscal_Year", "Document_No", "Line_Item", "Extra"]
    assert {row["Extra"] for row in written} == {"", '{"a": 1}'}
    assert not (tmp_path / "pages.pkl").exists()


# --- "Duplicate rows" across every matching row --------------------------------

def test_find_duplicate_rows_sees_copies_on_different_pages_of_a_sliced_pull(monkeypatch, tmp_path):
    rows = _sap_rows(23)
    rows.append(dict(rows[5]))   # two copies of row 5
    rows.append(dict(rows[17]))  # three copies of row 17
    rows.append(dict(rows[17]))
    api = _ShuffledApi(rows, page_size=4)
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 4)
    monkeypatch.setattr(sap_analysis_job, "_query_with_retry", api)

    found = sap_analysis_job.find_duplicate_rows("T", "Company_Code = '1001'", str(tmp_path))

    assert found["scannedRows"] == 26
    assert found["groups"] == 2
    assert found["warning"] is None
    docs = [item["row"]["Document_No"] for item in found["items"]]
    assert sorted(docs) == [5, 5, 17, 17, 17]
    # Copies of one row are next to each other.
    assert docs in ([5, 5, 17, 17, 17], [17, 17, 17, 5, 5])
    assert {item["row"]["Document_No"]: item["copies"] for item in found["items"]} == {5: 2, 17: 3}
    assert not (tmp_path / "pages.pkl").exists()


def test_find_duplicate_rows_with_no_repeats_is_empty(monkeypatch, tmp_path):
    api = _ShuffledApi(_sap_rows(10), page_size=4)
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 4)
    monkeypatch.setattr(sap_analysis_job, "_query_with_retry", api)
    found = sap_analysis_job.find_duplicate_rows("T", "", str(tmp_path))
    assert (found["items"], found["groups"], found["scannedRows"]) == ([], 0, 10)
