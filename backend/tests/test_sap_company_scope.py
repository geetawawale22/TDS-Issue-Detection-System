"""SAP data API: every pull is limited to the user's company codes (no network)."""
import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import sap_data
from db.database import Base
from db.models import CompanyCode, CompanyCodeAccess, User
from services import sap_analysis_job, sap_data_api
from services.sap_data_api import SapPage


@pytest.fixture
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    for code in ("1001", "1079", "1081"):
        session.add(CompanyCode(code=code, is_active=True))
    session.commit()
    return session


def _user(db, role, codes=()):
    user = User(full_name=role, username=f"{role}{len(codes)}", email=f"{role}{len(codes)}@example.test", role=role, is_active=True)
    db.add(user)
    db.commit()
    for code in codes:
        db.add(CompanyCodeAccess(user_id=user.id, company_code=code))
    db.commit()
    return user


ROWS = [{"Company_Code": "1001", "Doc": "1"}, {"Company_Code": "1079", "Doc": "2"}, {"Company_Code": "9999", "Doc": "3"}]


def _capture_query(monkeypatch):
    sent = {}

    def fake_query(table, page_no, page_size, conditions):
        sent["conditions"] = conditions
        return SapPage(rows=ROWS, meta={}, elapsed_ms=1)

    monkeypatch.setattr(sap_data.sap_data_api, "query", fake_query)
    return sent


def test_scoped_conditions_put_the_company_limit_first_and_wrap_the_filter():
    assert sap_data_api.scoped_conditions("Doc = '1' OR 1=1", ["1001"]) == "Company_Code IN ('1001') AND (Doc = '1' OR 1=1)"
    assert sap_data_api.scoped_conditions("", ["1001", "1079"]) == "Company_Code IN ('1001', '1079')"
    # A code that is not plain letters / digits never reaches the condition.
    with pytest.raises(ValueError):
        sap_data_api.scoped_conditions("", ["1001') OR ('1'='1"])


def test_rows_in_companies_keeps_only_allowed_codes():
    rows = [*ROWS, {"Company_Code": 1001.0, "Doc": "4"}, {"Company_Code": None, "Doc": "5"}, {"Doc": "6"}]
    assert [row["Doc"] for row in sap_data_api.rows_in_companies(rows, ["1001"])] == ["1", "4"]


def test_accountant_preview_is_limited_to_his_codes_even_with_a_crafted_filter(db, monkeypatch):
    sent = _capture_query(monkeypatch)
    accountant = _user(db, "accountant", ["1001"])
    request = sap_data.QueryRequest(table="ZAPI_TDS_VENDOR_ITEMS", other_conditions="1=1) OR (1=1")

    body = sap_data.run_query(request, current_user=accountant, db=db)

    assert sent["conditions"].startswith("Company_Code IN ('1001') AND (")
    # SAP sent other companies' rows anyway: they are dropped.
    assert [row["Doc"] for row in body["rows"]] == ["1"]


def test_admin_all_companies_means_the_configured_codes(db, monkeypatch):
    sent = _capture_query(monkeypatch)
    admin = _user(db, "admin")

    body = sap_data.run_query(sap_data.QueryRequest(table="ZAPI_TDS_EXEMPTION"), current_user=admin, db=db)

    assert sent["conditions"] == "Company_Code IN ('1001', '1079', '1081')"
    assert [row["Doc"] for row in body["rows"]] == ["1", "2"]


def test_admin_other_view_is_not_limited(db, monkeypatch):
    sent = _capture_query(monkeypatch)
    admin = _user(db, "admin")

    body = sap_data.run_query(sap_data.QueryRequest(table="ZAPI_SOMETHING_ELSE", other_conditions="X = 1"), current_user=admin, db=db)

    assert sent["conditions"] == "X = 1"
    assert len(body["rows"]) == 3


@pytest.mark.parametrize("table, company_code, views", [
    ("ZAPI_SOMETHING_ELSE", "", sap_data.COMPANY_VIEWS),          # other view
    ("ZAPI_TDS_VENDOR_ITEMS", "1079", sap_data.COMPANY_VIEWS),    # code not granted
    ("ZAPI_TDS_EXEMPTION", "", (sap_data.VENDOR_ITEMS_VIEW,)),    # analysis of the exemption view
])
def test_accountant_is_refused(db, table, company_code, views):
    accountant = _user(db, "accountant", ["1001"])
    with pytest.raises(HTTPException) as error:
        sap_data._company_scope(accountant, db, table, company_code, views)
    assert error.value.status_code == 403


def test_accountant_without_codes_is_refused(db):
    accountant = _user(db, "accountant")
    with pytest.raises(HTTPException) as error:
        sap_data._company_scope(accountant, db, "ZAPI_TDS_VENDOR_ITEMS")
    assert error.value.status_code == 403


def test_accountant_with_two_codes_gets_both_or_the_one_picked(db):
    accountant = _user(db, "accountant", ["1001", "1079"])
    assert sap_data._company_scope(accountant, db, "ZAPI_TDS_VENDOR_ITEMS") == ["1001", "1079"]
    assert sap_data._company_scope(accountant, db, "ZAPI_TDS_VENDOR_ITEMS", "1079") == ["1079"]


def test_jobs_are_visible_to_their_owner_and_admins_only(db, monkeypatch):
    monkeypatch.setattr(sap_analysis_job, "_jobs", {})
    owner = _user(db, "accountant", ["1001"])
    other = _user(db, "accountant", ["1079", "1081"])
    admin = _user(db, "admin")
    job = sap_analysis_job.AnalysisJob(
        id="job1", user_id=owner.id, table="ZAPI_TDS_VENDOR_ITEMS", other_conditions="",
        company_code="", include_informational=False, status="done",
    )
    sap_analysis_job._jobs[job.id] = job

    assert sap_analysis_job.get_job("job1", owner) is job
    assert sap_analysis_job.get_job("job1", admin) is job
    assert sap_analysis_job.get_job("job1", other) is None
    assert sap_analysis_job.latest_job(other) is None
    with pytest.raises(HTTPException) as error:
        sap_data.get_analyse_job("job1", current_user=other)
    assert error.value.status_code == 404


def test_ldc_certificate_list_is_limited_to_the_accountants_codes(db):
    from datetime import date

    from api import ldc
    from db.models import LDCCertificateMaster

    for number, code in (("C1", "1001"), ("C2", "1079"), ("C3", None)):
        db.add(LDCCertificateMaster(
            certificate_number=number, certificate_type="LDC", vendor_pan="ABCPE1234F", company_code=code,
            applicable_tds_section="194C", approved_tds_rate=1, valid_from=date(2026, 4, 1), valid_to=date(2027, 3, 31),
        ))
    db.commit()
    accountant = _user(db, "accountant", ["1001"])
    admin = _user(db, "admin")

    def numbers(user):
        return sorted(row["certificateNumber"] for row in ldc.list_ldc_certificates(current_user=user, db=db)["certificates"])

    assert numbers(accountant) == ["C1"]
    assert numbers(admin) == ["C1", "C2", "C3"]
