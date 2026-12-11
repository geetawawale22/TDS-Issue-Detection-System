"""The latest analysis from the server: each run's summary, scoped to the user's companies."""

import json
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import tracked_issues
from db.database import Base
from db.models import CompanyCodeAccess, RuleRun, UploadRow, User
from services import upload_rows
from services.run_summary import financial_year_of, save_run_summary

ADMIN = User(id=1, role="admin")
ACCOUNTANT = User(id=2, role="accountant")

RESULT = {
    "fileName": "june.xlsx", "fileNames": ["june.xlsx"], "stats": {"transactionsBuilt": 12, "issuesFound": 3},
    "vendors": ["Vendor A", "Vendor B"], "sections": ["194C"],
    "ldcUtilization": [{"certificateNumber": "C1", "companyCode": "1001"}, {"certificateNumber": "C2", "companyCode": "1079"}],
    "tracking": {"runId": 1, "newIssues": 3}, "validationRows": [{"too": "big to keep"}],
}


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(CompanyCodeAccess(user_id=2, company_code="1001"))
    session.commit()
    yield session
    session.close()


def _run(db, run_id, codes, summary=True):
    db.add(RuleRun(id=run_id, source="upload", file_name="june.xlsx", company_codes=codes))
    db.commit()
    if summary:
        save_run_summary(db, run_id, RESULT, "FY 2026-27")


def _latest(db, user):
    return tracked_issues.latest_analysis(current_user=user, db=db)["analysis"]


def test_financial_year_of():
    assert financial_year_of([date(2026, 3, 31), date(2026, 4, 1), date(2026, 6, 1), None]) == "FY 2026-27"
    assert financial_year_of([]) is None


def test_summary_keeps_totals_not_rows(db):
    _run(db, 1, "1001")
    saved = json.loads(db.get(RuleRun, 1).summary)
    assert "validationRows" not in saved
    analysis = _latest(db, ADMIN)
    assert analysis["serverOnly"] is True
    assert analysis["tracking"]["runId"] == 1
    assert analysis["stats"] == RESULT["stats"]
    assert analysis["financialYear"] == "FY 2026-27"
    assert analysis["validationRows"] == [] and analysis["issues"] == []
    assert analysis["rowsAvailable"] is False


def test_accountant_sees_his_companies_only(db):
    _run(db, 1, "1001,1079")
    mine = _latest(db, ACCOUNTANT)
    # The run also covered 1079: its totals are left out, LDC is split by company.
    assert mine["stats"] == {} and mine["vendors"] == [] and mine["sections"] == []
    assert [row["certificateNumber"] for row in mine["ldcUtilization"]] == ["C1"]
    everything = _latest(db, ADMIN)
    assert len(everything["ldcUtilization"]) == 2 and everything["stats"]


def test_latest_run_of_the_users_companies(db):
    _run(db, 1, "1001")
    _run(db, 2, "1079")
    assert _latest(db, ADMIN)["tracking"]["runId"] == 2
    assert _latest(db, ACCOUNTANT)["tracking"]["runId"] == 1  # 1079 isn't his
    assert _latest(db, ACCOUNTANT)["stats"] == RESULT["stats"]  # the run was his companies only


def test_newest_run_without_summary_shows_nothing(db):
    _run(db, 1, "1001")
    _run(db, 2, "1001", summary=False)
    assert _latest(db, ADMIN) is None


def test_each_companys_newest_run_keeps_its_rows(db):
    for run_id, codes in [(1, "1001"), (2, "1079"), (3, "1079"), (4, "1079")]:
        _run(db, run_id, codes, summary=False)
    assert upload_rows.runs_to_keep(db) == [4, 3, 1]
    db.add(UploadRow(run_id=1, seq=1, status="issue", data="{}"))
    db.commit()
    _run(db, 5, "1001", summary=True)
    assert _latest(db, ACCOUNTANT)["rowsAvailable"] is False
    _run(db, 6, "1001", summary=True)
    db.add(UploadRow(run_id=6, seq=1, status="issue", data="{}"))
    db.commit()
    assert _latest(db, ACCOUNTANT)["rowsAvailable"] is True
