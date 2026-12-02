"""LDC certificate utilization (api.issues._build_ldc_utilization): what uses the limit and what gives it back."""

from datetime import date

from api.issues import _build_ldc_utilization
from rules.transaction_model import Transaction

CERT = "1ABC0526XYZ"


def _txn(doc_number, doc_type, side, base, **kwargs):
    values = dict(
        doc_number=doc_number, line_item_number="1", doc_type=doc_type, posting_date=date(2026, 6, 1),
        company_code="1001", fiscal_year="2026", vendor_code="V1", vendor_pan="AAACV1234F",
        bill_amount=base, basic_amount=base, debit_credit=side,
        ldc_exemption_number=CERT, ldc_exempt_from=date(2026, 4, 1), ldc_exempt_to=date(2027, 3, 31),
    )
    values.update(kwargs)
    return Transaction(**values)


def _used(transactions):
    rows = _build_ldc_utilization(transactions)
    assert len(rows) == 1
    return rows[0]["used"], rows[0]["transactions"]


def test_invoice_uses_the_limit():
    assert _used([_txn("5100000001", "RE", "H", -1_000_000)]) == (1_000_000, 1)


def test_unrecognised_debit_row_does_not_cancel_the_invoice():
    # A debit row whose doc type is not in the master (e.g. a payment / journal)
    # used to be subtracted, netting the certificate to 0.
    invoice = _txn("5100000001", "RE", "H", -1_000_000)
    other = _txn("9900000001", "Z9", "S", 1_000_000)
    assert _used([invoice, other]) == (1_000_000, 1)


def test_reversal_of_a_counted_invoice_gives_the_limit_back():
    invoice = _txn("5100000001", "RE", "H", -1_000_000)
    reversal = _txn("5100000002", "RE", "S", 1_000_000, reversal_document="5100000001")
    assert _used([reversal, invoice]) == (0, 2)  # order does not matter


def test_reversal_gives_back_at_most_what_its_invoice_used():
    invoice = _txn("5100000001", "RE", "H", -400_000)
    reversal = _txn("5100000002", "Z9", "S", 1_000_000, invoice_reference_document="0005100000001")
    assert _used([invoice, reversal]) == (0, 2)


def test_credit_note_gives_the_limit_back():
    invoice = _txn("5100000001", "RE", "H", -1_000_000)
    credit_note = _txn("5100000003", "KG", "S", 200_000)
    assert _used([invoice, credit_note]) == (800_000, 2)


def test_payment_does_not_touch_the_limit():
    invoice = _txn("5100000001", "RE", "H", -1_000_000)
    payment = _txn("1500000001", "KZ", "S", 1_000_000, invoice_reference_document="5100000001")
    assert _used([invoice, payment]) == (1_000_000, 1)


# --- usage across runs (lines saved by earlier runs) ---------------------------

import pytest  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402

from api.issues import _saved_ldc_lines, ledger_event  # noqa: E402
from db.database import Base  # noqa: E402
from db.models import LDCCertificateMaster  # noqa: E402
from services.ledger_store import save_run_lines  # noqa: E402
from services.tds_case_builder import classify_event  # noqa: E402


@pytest.fixture()
def db():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    session = sessionmaker(bind=engine)()
    session.add(LDCCertificateMaster(
        certificate_number=CERT, certificate_type="LOWER", vendor_pan="AAACV1234F", applicable_tds_section="194C",
        approved_tds_rate=50, valid_from=date(2026, 4, 1), valid_to=date(2027, 3, 31),
    ))
    session.commit()
    yield session
    session.close()


def _ldc_txn(doc_number, side, base, posting_date, **kwargs):
    return _txn(doc_number, "RE", side, base, posting_date=posting_date, ldc_exemption_percent=50, **kwargs)


def _save_run(db, run_id, transactions):
    save_run_lines(db, run_id, [(txn, classify_event(txn), ledger_event(txn, classify_event(txn), None)) for txn in transactions])


def _used_with_history(db, transactions):
    rows = _build_ldc_utilization([*transactions, *_saved_ldc_lines(transactions, db)])
    assert len(rows) == 1
    return rows[0]["used"]


def test_usage_adds_up_across_runs(db):
    _save_run(db, 1, [_ldc_txn("5100000001", "H", -4_000_000, date(2026, 5, 10))])
    _save_run(db, 2, [_ldc_txn("5100000002", "H", -3_500_000, date(2026, 8, 10))])
    latest = [_ldc_txn("5100000003", "H", -2_000_000, date(2026, 11, 10))]

    assert _used_with_history(db, latest) == 9_500_000


def test_a_line_sent_again_counts_once(db):
    _save_run(db, 1, [_ldc_txn("5100000001", "H", -4_000_000, date(2026, 5, 10))])
    latest = [_ldc_txn("5100000001", "H", -4_000_000, date(2026, 5, 10)), _ldc_txn("5100000002", "H", -1_000_000, date(2026, 6, 1))]

    assert _used_with_history(db, latest) == 5_000_000


def test_a_saved_reversal_takes_back_its_saved_invoice(db):
    _save_run(db, 1, [
        _ldc_txn("5100000001", "H", -4_000_000, date(2026, 5, 10)),
        _ldc_txn("5100000009", "S", 4_000_000, date(2026, 5, 20), reversal_document="5100000001"),
    ])
    latest = [_ldc_txn("5100000002", "H", -1_000_000, date(2026, 6, 1))]

    assert _used_with_history(db, latest) == 1_000_000
