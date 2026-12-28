"""Stored totals: whole months from the totals, odd days from the lines, same numbers either way."""

import threading
from datetime import date

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from api import ledger
from services import ledger_totals
from db.database import Base
from db.models import LedgerGroup, LedgerLine, LedgerTotal, StoredTotalsState, User
from services.ledger_totals import companies_to_rebuild, mark_dirty, mark_ready, rebuild_totals, split_period, totals_ready

ADMIN = User(id=1, role="admin")


@pytest.mark.parametrize("start, end, months, edges", [
    (date(2026, 4, 1), date(2027, 3, 31), (202604, 202703), []),
    (date(2026, 5, 13), date(2026, 8, 20), (202606, 202607), [(date(2026, 5, 13), date(2026, 5, 31)), (date(2026, 8, 1), date(2026, 8, 20))]),
    (date(2026, 5, 13), date(2026, 5, 20), None, [(date(2026, 5, 13), date(2026, 5, 20))]),
    (date(2026, 5, 1), date(2026, 5, 20), None, [(date(2026, 5, 1), date(2026, 5, 20))]),
    (date(2026, 5, 13), date(2026, 5, 31), None, [(date(2026, 5, 13), date(2026, 5, 31))]),
    (date(2026, 5, 13), None, (202606, None), [(date(2026, 5, 13), date(2026, 5, 31))]),
    (None, date(2026, 12, 15), (None, 202611), [(date(2026, 12, 1), date(2026, 12, 15))]),
    (None, None, (None, None), []),
    (date(2026, 6, 1), date(2026, 5, 1), None, []),
    (date(2026, 12, 20), date(2027, 1, 31), (202701, 202701), [(date(2026, 12, 20), date(2026, 12, 31))]),
])
def test_split_period(start, end, months, edges):
    period = split_period([start], [end])
    assert (period.has_months, period.edges) == (months is not None, edges)
    if months is not None:
        assert (period.month_from, period.month_to) == months


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    days = [date(2026, 3, 31), date(2026, 4, 1), date(2026, 5, 12), date(2026, 5, 13), date(2026, 6, 15), date(2026, 8, 20), date(2026, 8, 21), None]
    for index in range(96):
        session.add(LedgerLine(
            company_code="1001" if (index // 2) % 3 else "1079", fiscal_year="2026", doc_no=f"D{index}", line_item="1",
            group_key=f"G{index // 2}", posting_date=days[index % len(days)], gl_account=f"GL{index % 2}",
            section=["194C", "194J", None][index % 3], section_label=["194C / 393", "194J", None][index % 3],
            sap_rate=2 if index % 4 else None, profit_center=f"PC{index % 5}" if index % 7 else None,
            doc_type=["KR", "re"][index % 2], vendor_code=f"V{index % 4}", vendor_name=f"Vendor {index % 4}" if index % 4 else None,
            local_amount=10 * index - 255, base_amount=100 * index, tds_amount=2 * index if index % 5 else 0,
            has_open_issue=index % 6 == 0, event="{}",
        ))
    for index in range(48):
        dates = sorted(day for day in (days[(2 * index) % 8], days[(2 * index + 1) % 8]) if day)
        session.add(LedgerGroup(
            group_key=f"G{index}", company_code="1001" if index % 3 else "1079", anchor_doc=f"A{index}", group_type="CLEARING",
            status=["ISSUE", "BALANCED", "OPEN"][index % 3], open_item=index % 5 == 0,
            min_posting_date=dates[0], max_posting_date=dates[-1],
        ))
    session.commit()
    yield session
    session.close()


def _filters(**values):
    lists = dict.fromkeys(("vendor", "section", "doc_type", "profit_center", "severity", "issue_type", "issue_status"), [])
    return ledger._Filters(**{"date_from": None, "date_to": None, **lists, **values})


def _answers(db):
    filters = [
        _filters(), _filters(financial_year="FY 2026-27"), _filters(company_code="1079"),
        _filters(date_from=date(2026, 5, 13), date_to=date(2026, 8, 20)), _filters(date_from=date(2026, 5, 1)),
        _filters(section=["194C"], doc_type=["RE"]), _filters(section=["No Section"], profit_center=["PC1", "PC2"]),
        _filters(financial_year="FY 2026-27", date_to=date(2026, 8, 20), doc_type=["KR"]),
    ]
    counts = [
        {}, {"financial_year": "FY 2026-27"}, {"month": "2026-05"}, {"vendor_code": "V1"}, {"vendor_name": "V0"},
        {"section": "194C"}, {"section": "194C", "vendor_code": "V1"}, {"date_from": date(2026, 5, 13), "date_to": date(2026, 8, 20)},
    ]
    return {
        "gl": [ledger.gl_ledger(f, ADMIN, db) for f in filters],
        "lines": [ledger._transaction_total(db, f, None) for f in filters],
        "options": [ledger.ledger_filter_options(**o, current_user=ADMIN, db=db) for o in (
            {"company_code": "", "financial_year": ""}, {"company_code": "1001", "financial_year": "FY 2026-27"})],
        "counts": [ledger.transaction_counts(**{
            "company_code": "", "financial_year": "", "date_from": None, "date_to": None, "month": "",
            "vendor_code": "", "vendor_name": "", "section": "", **c,
        }, current_user=ADMIN, db=db) for c in counts],
    }


def test_totals_give_the_same_answers_as_the_lines(db):
    assert not totals_ready(db, None)
    from_lines = _answers(db)
    rebuild_totals(db, ["1001", "1079"])
    mark_ready(db, ["1001", "1079"])
    db.commit()
    assert totals_ready(db, None) and db.query(LedgerTotal).count()
    assert _answers(db) == from_lines


def test_transaction_count_search_counts_the_lines(db):
    def count(**values):
        return ledger.transaction_counts(**{
            "company_code": "", "financial_year": "", "date_from": None, "date_to": None, "month": "",
            "vendor_code": "", "vendor_name": "", "section": "", **values,
        }, current_user=ADMIN, db=db)

    rebuild_totals(db, ["1001", "1079"])
    mark_ready(db, ["1001", "1079"])
    db.commit()
    lines = db.query(LedgerLine).all()
    for search, matches in [
        ("d7", lambda line: "d7" in line.doc_no.lower()),
        ("vendor 3", lambda line: line.vendor_name == "Vendor 3"),
        ("194", lambda line: bool(line.section)),
        ("393", lambda line: line.section == "194C"),  # the section label
    ]:
        expected = [line for line in lines if matches(line)]
        result = count(search=search)
        assert result["transactions"] == len(expected), search
        assert result["tdsDeducted"] == sum(1 for line in expected if line.tds_amount), search
    assert count(search="")["transactions"] == len(lines)
    assert count(search="V1", month="2026-05")["transactions"] == sum(
        1 for line in lines if line.vendor_code == "V1" and line.posting_date and line.posting_date.strftime("%Y-%m") == "2026-05")


def test_rebuilding_some_months_keeps_the_others(db):
    rebuild_totals(db, ["1001", "1079"])
    mark_ready(db, ["1001", "1079"])
    before = _answers(db)
    db.query(LedgerLine).filter(LedgerLine.posting_date == date(2026, 5, 12)).update({"base_amount": 7})
    db.query(LedgerLine).filter(LedgerLine.posting_date.is_(None)).update({"base_amount": 9})
    rebuild_totals(db, ["1001", "1079"], {202605, None})
    partly = _answers(db)
    rebuild_totals(db, ["1001", "1079"])
    assert partly == _answers(db) != before


def test_groups_by_first_and_last_date_match_their_lines(db):
    for start, end in [(date(2026, 4, 1), date(2026, 4, 30)), (date(2026, 5, 13), date(2026, 8, 20)), (date(2026, 6, 1), date(2026, 6, 30)), (None, date(2026, 5, 12)), (date(2026, 8, 21), None), (None, None)]:
        filters = _filters(date_from=start, date_to=end)
        expected = {
            line.group_key for line in db.query(LedgerLine)
            if (not (start or end)) or (line.posting_date and (not start or line.posting_date >= start) and (not end or line.posting_date <= end))
        }
        result = ledger.ledger_groups("all", 1, 500, filters, ADMIN, db)
        assert {item["id"].removeprefix("LEDGER-") for item in result["items"]} == expected
        assert result["total"] == result["counts"]["groups"] == len(expected)


def test_a_run_that_stopped_midway_is_rebuilt(db):
    mark_ready(db, ["1001", "1079"])
    assert companies_to_rebuild(db) == []
    assert mark_dirty(db, ["1001"]) == []  # was up to date
    assert mark_dirty(db, ["1001", "1082"]) == ["1001", "1082"]  # left over, and new
    assert companies_to_rebuild(db) == ["1001", "1082"]
    assert db.get(StoredTotalsState, "1082").refreshed_at is None


def test_two_rebuilds_of_one_company_do_not_add_up(db):
    ledger_totals.rebuild_and_commit(db, ["1001", "1079"], ready=True)
    once = _answers(db)
    ledger_totals.rebuild_and_commit(db, ["1001", "1079"], ready=True)
    assert _answers(db) == once
    assert companies_to_rebuild(db) == []


def test_a_failed_rebuild_after_a_correction_is_left_for_repair(db, monkeypatch):
    ledger_totals.rebuild_and_commit(db, ["1001", "1079"], ready=True)

    def fail(*_):
        raise RuntimeError("lock timeout")

    monkeypatch.setattr(ledger_totals, "rebuild_totals", fail)
    ledger_totals.rebuild_after_correction(db, "1001", {202605})  # the correction is not refused
    assert companies_to_rebuild(db) == ["1001"]


def test_a_correction_does_not_wait_for_a_run_being_finished(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path}/totals.db")
    Base.metadata.create_all(engine)
    done = threading.Event()

    def rebuild(*_):
        with ledger_totals.TOTALS_LOCK:  # as rebuild_and_commit does
            done.set()

    monkeypatch.setattr(ledger_totals, "rebuild_and_commit", rebuild)
    release, held = threading.Event(), threading.Event()

    def run_end():
        with ledger_totals.TOTALS_LOCK:
            held.set()
            release.wait(10)

    thread = threading.Thread(target=run_end)
    thread.start()
    held.wait(10)
    with sessionmaker(bind=engine)() as session:
        ledger_totals.rebuild_after_correction(session, "1001", {202605})  # returns at once
    assert not done.is_set()
    release.set()
    thread.join()
    assert done.wait(10)


def test_gl_ledger_shows_each_gl_description(db):
    from types import SimpleNamespace
    from db.models import GLAccountDescription
    from services.ledger_store import save_gl_descriptions

    save_gl_descriptions(db, [
        SimpleNamespace(gl_account="GL0", gl_account_description="Sundry Creditors - Old name"),
        SimpleNamespace(gl_account="GL0", gl_account_description="Sundry Creditors - Expenses/Services"),
        SimpleNamespace(gl_account="GL1", gl_account_description=None),
    ])
    db.commit()
    # The latest description wins; a line with none leaves its GL without one.
    assert {row.gl_account: row.description for row in db.query(GLAccountDescription)} == {"GL0": "Sundry Creditors - Expenses/Services"}
    rows = ledger.gl_ledger(_filters(), ADMIN, db)["items"]
    assert {row["glAccount"]: row["glAccountDescription"] for row in rows} == {"GL0": "Sundry Creditors - Expenses/Services", "GL1": None}


def test_gl_description_matches_without_leading_zeros(db):
    from types import SimpleNamespace
    from services.ledger_store import save_gl_descriptions

    db.query(LedgerLine).filter(LedgerLine.gl_account == "GL0").update({"gl_account": "16060001"})
    save_gl_descriptions(db, [SimpleNamespace(gl_account="0016060001", gl_account_description="Sundry Creditors - Expenses/Services")])
    db.commit()
    rows = ledger.gl_ledger(_filters(), ADMIN, db)["items"]
    assert {row["glAccount"]: row["glAccountDescription"] for row in rows} == {"16060001": "Sundry Creditors - Expenses/Services", "GL1": None}


def test_gl_ledger_local_amount_is_the_net_of_its_lines(db):
    expected = {gl: float(sum(10 * index - 255 for index in range(96) if index % 2 == int(gl[-1]))) for gl in ("GL0", "GL1")}
    totals = {}
    for row in ledger.gl_ledger(_filters(), ADMIN, db)["items"]:
        totals[row["glAccount"]] = totals.get(row["glAccount"], 0) + row["localAmount"]
    assert totals == expected
    rebuild_totals(db, ["1001", "1079"])
    mark_ready(db, ["1001", "1079"])
    db.commit()
    stored = {}
    for row in ledger.gl_ledger(_filters(), ADMIN, db)["items"]:
        stored[row["glAccount"]] = stored.get(row["glAccount"], 0) + row["localAmount"]
    assert stored == expected


def test_section_filter_options_show_old_and_new_section(db):
    options = ledger.ledger_filter_options(company_code="", financial_year="", current_user=ADMIN, db=db)
    assert options["sections"] == ["194C / 393", "194J"]
