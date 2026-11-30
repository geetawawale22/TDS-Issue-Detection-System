"""Fetching a large SAP pull page by page (services/sap_analysis_job._fetch_pages), no network."""
from services import sap_analysis_job
from services.sap_analysis_job import AnalysisJob, _fetch_pages
from services.sap_data_api import SapPage


def _job():
    return AnalysisJob(id="test", user_id=1, table="T", other_conditions="", company_code="", include_informational=False)


def _serve(monkeypatch, pages, total):
    monkeypatch.setattr(sap_analysis_job, "MAX_PAGE_SIZE", 2)
    monkeypatch.setattr(
        sap_analysis_job, "_query_with_retry",
        lambda job, page_no: SapPage(rows=pages.get(page_no, []), meta={"totalCount": total}),
    )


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


def test_a_complete_pull_has_no_warning(monkeypatch):
    _serve(monkeypatch, {1: [{"n": 1}, {"n": 2}], 2: [{"n": 3}]}, total=3)
    job = _job()
    list(_fetch_pages(job))
    assert job.warning is None
