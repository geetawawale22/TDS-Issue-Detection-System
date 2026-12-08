"""In-app notifications: what each run raises, de-duplication, company-code visibility and read state."""

from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from db.database import Base
from db.models import CompanyCode, CompanyCodeAccess, LDCCertificateMaster, Notification, RuleRun, TrackedIssue, User
from services import notifications


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    for code in ("1001", "1079", "1081"):
        session.add(CompanyCode(code=code, is_active=True))
    session.commit()
    yield session
    session.close()


def _user(db, role, codes=()):
    user = User(
        full_name=role, username=f"{role}{len(codes)}{''.join(codes)}",
        email=f"{role}{''.join(codes)}@example.test", role=role, is_active=True,
    )
    db.add(user)
    db.commit()
    for code in codes:
        db.add(CompanyCodeAccess(user_id=user.id, company_code=code))
    db.commit()
    return user


def _ldc_row(status, cert="LDC1", company="1079", used=90000, limit=100000):
    return {
        "certificateNumber": cert, "vendor": "Acme Ltd", "pan": "ABCDE1234F", "companyCode": company,
        "validTo": "2027-03-31", "limit": limit, "used": used, "utilization": round(used / limit * 100, 2),
        "status": status,
    }


def _txn(company="1079", pan="ABCDE1234F", pan_status=None, vendor="V1"):
    return SimpleNamespace(company_code=company, vendor_pan=pan, vendor_pan_status=pan_status, vendor_code=vendor, vendor_name=None)


def _titles(db):
    return [row.title for row in db.query(Notification).order_by(Notification.id)]


# ---------------------------------------------------------------- LDC use

def test_ldc_utilization_one_notification_per_level(db):
    assert notifications.notify_ldc_utilization(db, [_ldc_row("safe", used=10000)]) == 0
    assert notifications.notify_ldc_utilization(db, [_ldc_row("high_warning")]) == 1
    # The next night, still at 90%: nothing new.
    assert notifications.notify_ldc_utilization(db, [_ldc_row("high_warning", used=92000)]) == 0
    # Fully used: a new, critical one.
    assert notifications.notify_ldc_utilization(db, [_ldc_row("exhausted", used=100000)]) == 1

    rows = db.query(Notification).order_by(Notification.id).all()
    assert [row.level for row in rows] == ["warning", "critical"]
    assert rows[0].title == "LDC certificate LDC1 is 90% used"
    assert "₹90,000 of ₹1,00,000 used (90.0%)" in rows[0].message
    assert rows[1].company_code == "1079" and rows[1].link == "/threshold-monitoring"


def test_ldc_utilization_without_limit_is_skipped(db):
    assert notifications.notify_ldc_utilization(db, [_ldc_row("warning") | {"limit": None, "utilization": None}]) == 0


# ---------------------------------------------------------------- PAN

def test_pan_problems_classified_like_the_pan_page():
    problems = notifications.pan_problems([
        _txn(pan="ABCDE1234F"),                                  # fine, not checked
        _txn(pan="ABCDE1234G", pan_status="VERIFIED"),           # fine
        _txn(pan="ABCDE1234H", pan_status="INVALID"),
        _txn(pan="ABCDE1234J", pan_status="inoperative"),
        _txn(pan="BAD", vendor="V9"),
        _txn(pan="", vendor="V7"),
        _txn(pan="—", vendor="V8", company="1001"),
        _txn(pan=None, vendor=None),                             # no vendor to name: skipped
    ])
    assert problems == {
        "1079": {"ABCDE1234H": "INVALID", "ABCDE1234J": "INOPERATIVE", "BAD": "INVALID_FORMAT", "missing:V7": "MISSING"},
        "1001": {"missing:V8": "MISSING"},
    }


def test_pan_notification_raised_again_only_when_list_changes(db):
    first = notifications.pan_problems([_txn(pan="", vendor="V7"), _txn(pan="ABCDE1234H", pan_status="INVALID")])
    assert notifications.notify_pan_problems(db, first) == 1
    assert notifications.notify_pan_problems(db, first) == 0
    more = notifications.pan_problems([_txn(pan="", vendor="V7"), _txn(pan="ABCDE1234H", pan_status="INVALID"), _txn(pan="BAD")])
    assert notifications.notify_pan_problems(db, more) == 1

    latest = db.query(Notification).order_by(Notification.id.desc()).first()
    assert latest.title == "3 vendor PANs need attention"
    assert latest.message.startswith("Company 1079 · latest run: 1 invalid, 1 missing, 1 badly formatted.")


def test_batches_merge_pan_problems():
    total = {}
    notifications.merge_pan_problems(total, {"1079": {"A": "MISSING"}})
    notifications.merge_pan_problems(total, {"1079": {"B": "INVALID"}, "1001": {"C": "MISSING"}})
    assert total == {"1079": {"A": "MISSING", "B": "INVALID"}, "1001": {"C": "MISSING"}}


# ---------------------------------------------------------------- LDC expiry

def _cert(db, number, valid_to, company="1079", status="ACTIVE", vendor_code="V1"):
    db.add(LDCCertificateMaster(
        certificate_number=number, certificate_type="LDC", vendor_pan="ABCDE1234F", vendor_code=vendor_code,
        company_code=company, applicable_tds_section="194C", approved_tds_rate=Decimal("1"),
        valid_from=date(2026, 4, 1), valid_to=valid_to, status=status,
    ))
    db.commit()


def test_ldc_expiry_lists_certificates_within_30_days(db):
    today = date(2026, 12, 8)
    _cert(db, "C1", date(2026, 12, 20))
    _cert(db, "C1", date(2026, 12, 20), vendor_code="V2")  # same certificate, other vendor code
    _cert(db, "C2", date(2027, 1, 5))
    _cert(db, "C3", date(2027, 3, 31))                     # too far away
    _cert(db, "C4", date(2026, 12, 1))                     # already expired
    _cert(db, "C5", date(2026, 12, 10), status="INACTIVE")
    _cert(db, "C6", date(2026, 12, 15), company=None)

    assert notifications.notify_ldc_expiring(db, today) == 2
    assert notifications.notify_ldc_expiring(db, today) == 0

    by_company = {row.company_code: row for row in db.query(Notification)}
    assert by_company["1079"].title == "2 LDC certificates expire within 30 days"
    assert by_company["1079"].message.startswith("Company 1079: C1 (20 Dec 2026), C2 (05 Jan 2027).")
    assert by_company[None].title == "LDC certificate C6 expires on 15 Dec 2026"


# ---------------------------------------------------------------- run summary

def _issue(db, key, company, first_run, last_run):
    db.add(TrackedIssue(
        issue_key=key, company_code=company, doc_no=key, category="Wrong TDS rate",
        first_seen_run_id=first_run, last_seen_run_id=last_run, status="open",
    ))


def test_run_summary_per_company(db):
    old = RuleRun(source="upload", company_codes="1001")
    run = RuleRun(source="sap_api", company_codes="1001,1079,1081")
    db.add_all([old, run])
    db.commit()
    _issue(db, "A", "1001", old.id, run.id)   # recurring
    _issue(db, "B", "1001", run.id, run.id)   # new
    _issue(db, "C", "1079", run.id, run.id)
    _issue(db, "D", "1079", old.id, old.id)   # not seen in this run
    db.commit()

    assert notifications.notify_run_summary(db, run.id) == 3
    assert notifications.notify_run_summary(db, run.id) == 0
    by_company = {row.company_code: row for row in db.query(Notification)}
    assert by_company["1001"].title == "2 issues found for company 1001"
    assert "SAP data pull on" in by_company["1001"].message and "2 issues found (1 new)." in by_company["1001"].message
    assert by_company["1079"].title == "1 issue found for company 1079"
    assert by_company["1081"].title == "No issues found for company 1081"


def test_after_run_never_raises(db, monkeypatch):
    def boom(*args, **kwargs):
        raise RuntimeError("database down")

    monkeypatch.setattr(notifications, "notify_run_summary", boom)
    notifications.after_run(db, 1, {"1079": {"X": "MISSING"}})
    # The other steps still ran.
    assert _titles(db) == ["1 vendor PAN needs attention"]


# ---------------------------------------------------------------- reading

def test_visibility_and_read_state(db):
    for company, key in (("1001", "a"), ("1079", "b"), (None, "c")):
        notifications._add(db, type="run_summary", level="info", title=key, message=key, link="/issues", company_code=company, dedupe_key=key)
    db.commit()
    admin = _user(db, "admin")
    accountant = _user(db, "accountant", ["1079"])

    assert notifications.unread_count(db, admin) == 3
    listed = notifications.list_for_user(db, accountant)
    assert [item["title"] for item in listed["items"]] == ["b"]
    assert listed["unreadCount"] == 1

    # An accountant cannot mark another company's notification.
    other = db.query(Notification).filter(Notification.company_code == "1001").one()
    assert notifications.mark_read(db, accountant, [other.id]) == 0
    assert notifications.mark_read(db, accountant, [listed["items"][0]["id"]]) == 1
    assert notifications.list_for_user(db, accountant)["items"][0]["read"] is True
    assert notifications.unread_count(db, accountant) == 0
    # Read state is per user.
    assert notifications.unread_count(db, admin) == 3
    assert notifications.mark_all_read(db, admin) == 3
    assert notifications.unread_count(db, admin) == 0


def test_inr_grouping():
    assert notifications._inr(12345678.9) == "₹1,23,45,679"
    assert notifications._inr(999) == "₹999"
    assert notifications._inr(-100000) == "-₹1,00,000"
