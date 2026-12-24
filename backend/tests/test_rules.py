from datetime import date

from api.issues import (
    _build_case_ledger_from_transactions,
    _is_skipped_non_tds_document_without_tds_amounts,
    _skipped_non_tds_document_reason,
    _transaction_issue,
)
from ingestion.sap_translator import _derive_vendor_category, build_transactions_from_sap_export, build_transactions_from_sap_rows
from rules.tds_rule_engine import (
    _get_applicable_rate,
    check_amount_consistency,
    check_short_excess_tds,
    check_threshold_breach,
    check_pan_validity,
    check_excess_tds_exceeds_invoice,
    check_advance_payment_lifecycle,
    check_ldc_advance_chain,
    check_missing_deduction,
    run_all_checks,
)
from rules.transaction_model import Transaction


def _contractor_transaction(pan: str, rate: float) -> Transaction:
    return Transaction(
        doc_number="TEST-194C",
        doc_type="KR",
        posting_date=date(2026, 4, 1),
        vendor_code="V001",
        vendor_pan=pan,
        vendor_category=_derive_vendor_category(pan),
        bill_amount=100_000,
        basic_amount=100_000,
        tds_deducted_section="194C",
        tds_deducted_rate=rate,
    )


def test_huf_pan_category_uses_individual_huf_rate_for_194c():
    transaction = _contractor_transaction("ABCHP1234K", 1.0)

    assert transaction.vendor_category == "HUF"
    assert _get_applicable_rate(transaction) == 1.0
    assert check_short_excess_tds(transaction) is None


def test_firm_pan_category_uses_two_percent_rate_for_194c():
    transaction = _contractor_transaction("ABCFA1234K", 1.0)

    assert transaction.vendor_category == "Firm/Trust/AOP/Company"
    assert _get_applicable_rate(transaction) == 2.0
    assert check_short_excess_tds(transaction).category == "Wrong TDS Rate"


def test_wrong_rate_is_single_issue_with_expected_rate_context():
    transaction = _contractor_transaction("ABCHP1234K", 2.0)
    transaction.basic_amount = 40_000_000
    transaction.bill_amount = 50_000_000
    transaction.tds_deducted_amount = 400_000

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Wrong TDS Rate"
    assert issues[0].expected_rate == 1.0
    assert check_amount_consistency(transaction) is None


def test_wrong_amount_is_single_amount_mismatch_when_rate_is_correct():
    transaction = _contractor_transaction("ABCHP1234K", 1.0)
    transaction.basic_amount = 40_000_000
    transaction.bill_amount = 50_000_000
    transaction.tds_deducted_amount = 400

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Short TDS Deducted — Amount Mismatch"
    assert "₹400.00 was actually deducted" in issues[0].message


def test_excess_amount_mismatch_gets_excess_category_when_rate_is_correct():
    transaction = _contractor_transaction("ABCHP1234K", 1.0)
    transaction.basic_amount = 100_000
    transaction.bill_amount = 100_000
    transaction.tds_deducted_amount = 2_000

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Excess TDS Deducted — Amount Mismatch"
    assert "₹2,000.00 was actually deducted" in issues[0].message


def test_194j_two_percent_still_checks_amount_consistency():
    transaction = Transaction(
        doc_number="TEST-194J-2PCT",
        doc_type="KR",
        posting_date=date(2025, 12, 18),
        vendor_code="V194J",
        vendor_pan="DDTOO472AA",
        vendor_category=_derive_vendor_category("DDTOO472AA"),
        bill_amount=344_978,
        basic_amount=344_978,
        tds_deducted_section="194J",
        tds_deducted_rate=2.0,
        tds_deducted_amount=6_900,
    )

    assert check_short_excess_tds(transaction) is None
    assert check_amount_consistency(transaction) is None

    transaction.tds_deducted_amount = 4_000

    issue = check_amount_consistency(transaction)
    assert issue is not None
    assert issue.category == "Short TDS Deducted — Amount Mismatch"
    assert "Expected rate is 2.0%" in issue.message


def test_classified_row_keeps_zero_basic_amount_instead_of_using_bill_amount():
    transaction = Transaction(
        doc_number="TEST-194H-ZERO-BASIC",
        doc_type="TP",
        posting_date=date(2025, 11, 7),
        vendor_code="V005",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        bill_amount=24_415,
        basic_amount=0,
        tds_deducted_section="194H",
        tds_deducted_rate=2.0,
        tds_deducted_amount=0,
    )

    assert run_all_checks(transaction) == []


def test_payment_type_contract_catches_wrong_section_194j_instead_of_194c():
    transaction = Transaction(
        doc_number="TEST-PAYTYPE-WRONG",
        doc_type="KA",
        transaction_kind="contract",
        posting_date=date(2025, 5, 29),
        vendor_code="V006",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        bill_amount=450_000,
        basic_amount=450_000,
        tds_deducted_section="194J",
        tds_legacy_section="194J",
        tds_deducted_rate=1.0,
        tds_deducted_amount=4_500,
    )

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Wrong Section Applied"
    assert "requires section 194C" in issues[0].message

    ui_issue = _transaction_issue(1, transaction, issues[0])
    assert ui_issue["expectedRate"] == 1.0
    assert ui_issue["taxImpact"] == 0


def test_payment_type_contract_accepts_194c():
    transaction = Transaction(
        doc_number="TEST-PAYTYPE-CORRECT",
        doc_type="KA",
        transaction_kind="contract",
        posting_date=date(2025, 5, 29),
        vendor_code="V006",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        bill_amount=450_000,
        basic_amount=450_000,
        tds_deducted_section="194C",
        tds_legacy_section="194C",
        tds_deducted_rate=1.0,
        tds_deducted_amount=4_500,
    )

    assert run_all_checks(transaction) == []


def test_po_number_header_maps_to_transaction_po_no():
    transaction = build_transactions_from_sap_rows([{
        "Document_No": "TEST-PO",
        "Document_Type": "KR",
        "Posting_Date": "2026-02-10",
        "Vendor_Code": "V-PO",
        "PAN": "ABCDE1234F",
        "Bill_Amount": 1000,
        "Basic_Amount": 1000,
        "PO_Number": "4500012345",
        "TDS_Section": "194J",
        "TDS_Rate": "10%",
        "TDS_Amount": 100,
    }])[0]

    assert transaction.po_no == "4500012345"


def test_tds_section_text_infers_purchase_and_flags_unrecognised_section():
    transaction = build_transactions_from_sap_export([{
        "Document_No": "TEST-PNS392",
        "Document_Type": "KA",
        "Posting_Date": "2025-05-29",
        "Vendor_Code": "V006",
        "PAN": "AAEPZ9355R",
        "Bill_Amount": 450_000,
        "Basic_Amount": 450_000,
        "TDSSection": "Purc of Good-0.1%PMTCOM-PNS392",
        "TDSRate": 0.1,
        "TDSAmount": -450,
    }])[0]

    issues = run_all_checks(transaction)

    assert transaction.transaction_kind == "purchase"
    assert len(issues) == 1
    assert issues[0].category == "Wrong Section Applied"
    assert issues[0].expected_section == "194Q"
    assert "requires section 194Q" in issues[0].message
    assert "not recognised" in issues[0].message


def test_tds_section_text_infers_purchase_and_flags_wrong_legacy_section():
    transaction = build_transactions_from_sap_export([{
        "Document_No": "TEST-PURCHASE-AS-194J",
        "Document_Type": "KA",
        "Posting_Date": "2025-05-29",
        "Vendor_Code": "V006",
        "PAN": "AAEPZ9355R",
        "Bill_Amount": 450_000,
        "Basic_Amount": 450_000,
        "TDSSection": "194J Purc of Good-0.1%",
        "TDSRate": 0.1,
        "TDSAmount": -450,
    }])[0]

    issues = run_all_checks(transaction)

    assert transaction.transaction_kind == "purchase"
    assert transaction.tds_deducted_section == "194J"
    assert transaction.tds_applicable_section == "194Q"
    assert len(issues) == 1
    assert issues[0].category == "Wrong Section Applied"
    # The description-based check reports it ("Expected section 194Q based on
    # SAP section description ..."), the same check as with a separate code column.
    assert issues[0].expected_section == "194Q"
    assert "194Q" in issues[0].message
    assert "but 194J was applied" in issues[0].message




def test_explicit_section_code_mismatch_with_descriptive_section_is_wrong_section():
    transaction = build_transactions_from_sap_export([{
        "Document_No": "TEST-CODE-194J-DESC-194C",
        "Document_Type": "RE",
        "Posting_Date": "2025-07-21",
        "Document_Date": "2025-06-12",
        "Vendor_Code": "DIA00483AA",
        "Vendor_Name": "ADDIRAJ MANPOWER SERVICES",
        "PAN": "AAFCA8122K",
        "Bill_Amount": 10491.28,
        "Basic_Amount": 10491.28,
        "TDS_Section_Code": "194J",
        "TDS_Section": "Cont. Cos - 2%-New Sec-393(1)6(i)",
        "TDS_Rate": 2,
        "TDS_Amount": 210,
    }])[0]

    assert transaction.tds_deducted_section == "194J"
    assert transaction.tds_applicable_section == "194C"

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Wrong Section Applied"
    assert issues[0].expected_section == "194C"
    assert "but 194J was applied" in issues[0].message


def test_compact_tds_section_with_separate_description_routes_as_wrong_section():
    transaction = build_transactions_from_sap_export([{
        "Document_No": "TEST-COMPACT-194J-DESC-194C",
        "Document_Type": "RE",
        "Posting_Date": "2025-07-21",
        "Document_Date": "2025-06-12",
        "Vendor_Code": "DIA00483AA",
        "Vendor_Name": "ADDIRAJ MANPOWER SERVICES",
        "PAN": "AAFCA8122K",
        "Bill_Amount": 10491.28,
        "Basic_Amount": 10491.28,
        "TDS_Section": "194J",
        "TDS_Description": "Cont. Cos - 2%-New Sec-393(1)6(i)",
        "TDS_Rate": 2,
        "TDS_Amount": 210,
    }])[0]

    assert transaction.tds_deducted_section == "194J"
    assert transaction.tds_applicable_section == "194C"

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Wrong Section Applied"
    assert issues[0].expected_section == "194C"


def test_cont_cost_description_with_194j_token_still_expects_194c():
    transaction = build_transactions_from_sap_export([{
        "Document_No": "TEST-CONT-COS-194J",
        "Document_Type": "RE",
        "Posting_Date": "2025-07-21",
        "Document_Date": "2025-06-12",
        "Vendor_Code": "DIA00483AA",
        "Vendor_Name": "ADDIRAJ MANPOWER SERVICES",
        "PAN": "AAFCA8122K",
        "Bill_Amount": 10491.28,
        "Basic_Amount": 10491.28,
        "TDS_Section": "194J",
        "TDS_Description": "Cont. Cos - 2%-194J",
        "TDS_Rate": 2,
        "TDS_Amount": 210,
    }])[0]

    assert transaction.tds_deducted_section == "194J"
    assert transaction.tds_applicable_section == "194C"

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Wrong Section Applied"
    assert issues[0].expected_section == "194C"

def test_tds_description_flags_wrong_section_before_rate_checks_for_shared_gl():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_No": "TEST-SHARED-GL-WRONG-SECTION",
        "Document_Type": "RE",
        "Posting_Date": "2025-07-21",
        "Vendor_Code": "DIA00483AA",
        "Vendor_Name": "ADDIRAJ MANPOWER SERVICES",
        "PAN": "AAFCA8122K",
        "GL": "16060005",
        "GL_Description": "Shared withholding GL",
        "Bill_Amount": 10491.28,
        "Basic_Amount": 10491.28,
        "TDS_Section": "194J",
        "TDS_Description": "Cont. Cos - 2%-194J",
        "TDS_Rate": 2,
        "TDS_Amount": 210,
    }])[0]

    assert transaction.expected_tds_section is None
    assert transaction.tds_applicable_section == "194C"

    issues = run_all_checks(transaction)

    assert len(issues) == 1
    assert issues[0].category == "Wrong Section Applied"
    assert issues[0].expected_section == "194C"
    assert "but 194J was applied" in issues[0].message


def test_gl_account_number_alone_does_not_supply_expected_section():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_No": "TEST-GL-NO-SECTION-MAP",
        "Document_Type": "KR",
        "Posting_Date": "2026-04-05",
        "Vendor_Code": "V-GL",
        "PAN": "ABCHP1234K",
        "GL": "16290008",
        "GL_Description": "GR/IR-Indirect Good",
        "Bill_Amount": 100000,
        "Basic_Amount": 100000,
        "TDS_Section": "194C",
        "TDS_Rate": 1,
        "TDS_Amount": 1000,
    }])[0]

    assert transaction.expected_tds_section is None
    assert _get_applicable_rate(transaction) == 1.0
    assert run_all_checks(transaction) == []


def test_gl_account_number_does_not_drive_not_applicable_override():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_No": "TEST-GL-NOT-APPLICABLE-NO-ACCOUNT-RULE",
        "Document_Type": "KR",
        "Posting_Date": "2026-04-05",
        "Vendor_Code": "V-GL",
        "PAN": "ABCHP1234K",
        "GL": "25610001",
        "GL_Description": "Insurance premium payment",
        "Bill_Amount": 100000,
        "Basic_Amount": 100000,
        "TDS_Section": "194C",
        "TDS_Rate": 1,
        "TDS_Amount": 1000,
    }])[0]

    assert transaction.gl_tds_applicability is None
    assert run_all_checks(transaction) == []

def test_threshold_shortfall_is_not_duplicated_when_row_level_issue_explains_it():
    transactions = []
    for idx in range(3):
        transaction = _contractor_transaction("ABCHP1234K", 1.0)
        transaction.doc_number = f"TEST-194C-{idx}"
        transaction.basic_amount = 40_000_000
        transaction.bill_amount = 50_000_000
        transaction.tds_deducted_amount = 400_000
        transactions.append(transaction)

    transactions[0].tds_deducted_amount = 400

    assert run_all_checks(transactions[0])[0].category == "Short TDS Deducted — Amount Mismatch"
    assert check_threshold_breach(transactions) == []


def test_below_threshold_tds_deduction_is_not_flagged_as_premature():
    transaction = Transaction(
        doc_number="TEST-194Q-THRESHOLD",
        doc_type="KA",
        posting_date=date(2025, 5, 8),
        vendor_code="V004",
        vendor_pan="AACCS3003",
        bill_amount=33_750,
        basic_amount=33_750,
        tds_deducted_section="194Q",
        tds_legacy_section="194Q",
        tds_new_section="393(1)8(ii)",
        tds_deducted_rate=0.1,
        tds_deducted_amount=34,
    )

    issues = check_threshold_breach([transaction])

    assert issues == []


def test_missing_pan_and_non_filer_takes_the_higher_of_206aa_and_206ab():
    """
    Section 195 (non-resident) with a DTAA rate of 15% confirmed by
    Mahindra as the applicable rate: 206AB would require max(2*15, 5)
    = 30%, which is HIGHER than 206AA's flat 20%. The engine must
    apply 30%, not stop at 206AA's 20%.
    """
    transaction = Transaction(
        doc_number="TEST-195-NONFILER",
        doc_type="KR",
        posting_date=date(2026, 4, 1),
        vendor_code="V002",
        vendor_pan="",  # missing PAN
        bill_amount=1_000_000,
        basic_amount=1_000_000,
        tds_deducted_section="195",
        tds_applicable_rate=15.0,  # DTAA rate confirmed by Mahindra
        tds_deducted_rate=20.0,   # only correct under plain 206AA
        is_non_filer=True,
    )

    issue = check_pan_validity(transaction)

    assert issue is not None
    assert issue.category == "PAN Missing/Invalid — Short TDS Deducted"
    assert "30" in issue.message  # required rate should be 30%, not 20%


def test_missing_pan_without_non_filer_still_uses_plain_206aa_rate():
    """
    Sanity check: when the vendor is NOT a non-filer, 206AB must not
    be considered at all — plain 206AA (20%) still governs on its own.
    """
    transaction = _contractor_transaction("", 20.0)
    transaction.is_non_filer = False

    issue = check_pan_validity(transaction)

    assert issue is not None
    assert issue.category == "PAN Missing/Invalid — Correctly Handled"


def test_invalid_pan_for_194q_uses_five_percent_206aa_exception():
    transaction = Transaction(
        doc_number="TEST-194Q-PAN",
        doc_type="KR",
        posting_date=date(2026, 4, 1),
        vendor_code="V003",
        vendor_pan="INVALIDPAN",
        bill_amount=33_750,
        basic_amount=33_750,
        tds_deducted_section="194Q",
        tds_deducted_rate=0.1,
        tds_deducted_amount=34,
    )

    issue = check_pan_validity(transaction)

    assert issue is not None
    assert issue.category == "PAN Missing/Invalid — Short TDS Deducted"
    assert issue.expected_rate == 5.0
    assert "requires 5.0% TDS" in issue.message


def test_pan_marked_invalid_by_government_check_applies_206aa():
    transaction = _contractor_transaction("ABCFA1234K", 1.0)
    transaction.vendor_pan_status = "INVALID"

    issue = check_pan_validity(transaction)

    assert issue is not None
    assert issue.category == "PAN Missing/Invalid — Short TDS Deducted"
    assert issue.expected_rate == 20.0
    assert "invalid as per Government PAN verification" in issue.message


def test_inoperative_pan_applies_206aa():
    transaction = _contractor_transaction("ABCFA1234K", 20.0)
    transaction.vendor_pan_status = "INOPERATIVE"

    issue = check_pan_validity(transaction)

    assert issue is not None
    assert issue.category == "PAN Missing/Invalid — Correctly Handled"
    assert "inoperative" in issue.message


def test_unverified_or_verified_pan_is_not_flagged_under_206aa():
    for pan_status in (None, "NOT_VERIFIED", "ERROR", "VERIFIED"):
        transaction = _contractor_transaction("ABCFA1234K", 1.0)
        transaction.vendor_pan_status = pan_status

        assert check_pan_validity(transaction) is None


def test_missing_pan_and_non_filer_where_206aa_is_still_higher():
    """
    For a low-rate section like 194C, 206AB's 2x rate (or 5% floor)
    stays below 206AA's flat 20% — 206AA should still govern, and the
    fix should not accidentally lower the required rate.
    """
    transaction = _contractor_transaction("", 20.0)
    transaction.is_non_filer = True  # 2*1%=2%, floored to 5% — still < 20%

    issue = check_pan_validity(transaction)

    assert issue is not None
    assert issue.category == "PAN Missing/Invalid — Correctly Handled"
    assert "20" in issue.message


def test_excess_tds_check_flags_when_tds_exceeds_full_invoice_amount():
    """
    TDS deducted (₹90,000) exceeds the full bill amount (₹80,000) —
    structurally impossible, must be flagged regardless of rate math.
    """
    transaction = _contractor_transaction("ABCFA1234K", 2.0)
    transaction.bill_amount = 80_000
    transaction.tds_deducted_amount = 90_000

    issue = check_excess_tds_exceeds_invoice(transaction)

    assert issue is not None
    assert issue.category == "Excess TDS Deducted — Exceeds Invoice Amount"


def test_excess_tds_check_does_not_flag_normal_case():
    """
    TDS deducted (₹2,000 on a 2% rate) is well within the bill amount
    (₹100,000) — this is the ordinary case and must not be flagged.
    """
    transaction = _contractor_transaction("ABCFA1234K", 2.0)
    transaction.tds_deducted_amount = 2_000

    assert check_excess_tds_exceeds_invoice(transaction) is None


def test_excess_tds_check_does_not_flag_when_equal_to_bill_amount():
    """
    Boundary case: TDS deducted exactly equals the bill amount.
    Not realistic in practice, but should not itself be flagged by
    this specific structural check (it's on the boundary, not beyond it).
    """
    transaction = _contractor_transaction("ABCFA1234K", 2.0)
    transaction.bill_amount = 50_000
    transaction.tds_deducted_amount = 50_000

    assert check_excess_tds_exceeds_invoice(transaction) is None


def test_ka_transaction_sets_advance_flag_and_normalises_advance_section_alias():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Fiscal_Year": "2025",
        "Document_Number": "2100002001",
        "Line_Item": "001",
        "Vendor_Code": "V001",
        "Vendor_PAN": "ABCFA1234K",
        "Document_Type": "KA",
        "Special_GL_Indicator": "A",
        "Posting_Date": "2025-04-01",
        "Document_Amount": 200000,
        "TDS_Section": "194CP",
        "TDS_Rate": 2,
        "TDS_Amount": 4000,
    }])[0]

    assert transaction.is_advance_payment is True
    assert transaction.tds_deducted_section == "194C"


def test_vendor_gstin_header_extracts_pan_for_grouping():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "1054137871",
        "Vendor_Number": "EBU23812",
        "Vendor_PAN": "09AAEPZ9355R1ZD",
        "Document_Type": "KR",
        "Posting_Date": "2025-06-19",
        "Local_Amount": 760,
        "Withholding_Tax_Base_Amount": 760,
        "TDS_Section": "194C",
        "tds_rate": 1,
        "Withholding_Tax_Amount": 8,
    }])[0]

    assert transaction.vendor_pan == "AAEPZ9355R"


def test_reference_document_number_maps_to_invoice_link_not_bill_no():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Fiscal_Year": "2025",
        "Document_Number": "2100002001",
        "Reference_Document_Number": "5100001001",
        "Reference_Fiscal_Year": "2025",
        "Reference_Line_Item": "001",
        "Reference_Document": "VENDOR-BILL-22",
        "Vendor_Number": "V001",
        "Vendor_PAN": "ABCFA1234K",
        "Document_Type": "KA",
        "Posting_Date": "2025-04-01",
        "Local_Amount": 200000,
        "Withholding_Tax_Base_Amount": 200000,
        "TDS_Section": "194C",
        "tds_rate": 2,
        "Withholding_Tax_Amount": 4000,
    }])[0]

    assert transaction.invoice_reference_document == "5100001001"
    assert transaction.invoice_reference_fiscal_year == "2025"
    assert transaction.invoice_reference_line_item == "001"
    assert transaction.bill_no == "VENDOR-BILL-22"


def test_assignment_number_maps_to_transaction():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "2100002001",
        "Assignment_Number": "5100001001",
        "Vendor_Number": "V001",
        "Vendor_PAN": "ABCFA1234K",
        "Document_Type": "KA",
        "Special_GL_Indicator": "A",
        "Posting_Date": "2025-04-01",
        "Local_Amount": 200000,
        "Withholding_Tax_Base_Amount": 200000,
        "TDS_Section": "194C",
        "tds_rate": 2,
        "Withholding_Tax_Amount": 4000,
    }])[0]

    assert transaction.assignment_number == "5100001001"


def test_kz_without_advance_signal_is_not_marked_as_advance():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "2610274616",
        "Vendor_Number": "DIA00483AA",
        "Vendor_PAN": "ABCFA1234K",
        "Document_Type": "KZ",
        "Posting_Date": "2025-07-22",
        "Local_Amount": 2297515,
        "Withholding_Tax_Base_Amount": 1980617.58,
        "TDS_Section": "194C",
        "tds_rate": 2,
        "Withholding_Tax_Amount": 0,
    }])[0]

    assert transaction.is_advance_payment is False


def test_kz_with_special_gl_advance_signal_is_marked_as_advance():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "2610274616",
        "Vendor_Number": "DIA00483AA",
        "Vendor_PAN": "ABCFA1234K",
        "Document_Type": "KZ",
        "special_gl_indicator": "A",
        "Posting_Date": "2025-07-22",
        "Local_Amount": 2297515,
        "Withholding_Tax_Base_Amount": 1980617.58,
        "TDS_Section": "194C",
        "tds_rate": 2,
        "Withholding_Tax_Amount": 39712.35,
    }])[0]

    assert transaction.is_advance_payment is True


def test_kz_with_special_gl_advance_text_is_marked_as_advance():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "2610274617",
        "Vendor_Number": "DIA00483AA",
        "Vendor_PAN": "ABCFA1234K",
        "Document_Type": "KZ",
        "special_gl_indicator": "advance",
        "Posting_Date": "2025-07-22",
        "Local_Amount": 2297515,
        "Withholding_Tax_Base_Amount": 1980617.58,
        "TDS_Section": "194C",
        "tds_rate": 2,
        "Withholding_Tax_Amount": 39712.35,
    }])[0]

    assert transaction.is_advance_payment is True


def test_ab_adjustment_without_tds_does_not_raise_transaction_issue():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "1054137871",
        "Vendor_Number": "EBU23812",
        "Vendor_PAN": "09AAEPZ9355R1ZD",
        "Document_Type": "AB",
        "Posting_Date": "2025-06-19",
        "Local_Amount": 760,
        "Withholding_Tax_Base_Amount": 0,
        "Withholding_Tax_Amount": 0,
        "GL_Account": "23636001",
    }])[0]

    assert run_all_checks(transaction) == []


def test_skip_eligible_doc_type_with_blank_section_and_zero_tds_is_skipped():
    transaction = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "1054137872",
        "Vendor_Number": "EBU23812",
        "Vendor_PAN": "AAEPZ9355R",
        "Document_Type": "BD",
        "Posting_Date": "2025-06-19",
        "Local_Amount": 760,
        "Withholding_Tax_Base_Amount": 100,
        "Withholding_Tax_Amount": 0,
        "TDS_Section": "",
    }])[0]

    assert _is_skipped_non_tds_document_without_tds_amounts(transaction) is True
    reason = _skipped_non_tds_document_reason(transaction)
    assert "Document Type BD" in reason
    assert "TDS section and TDS amount are blank/zero" in reason


def test_always_validate_doc_types_are_not_skipped_even_without_tds_signal():
    for doc_type in ["RE", "KZ", "KR", "KG", "LQ"]:
        transaction = build_transactions_from_sap_rows([{
            "Company_Code": "1001",
            "Document_Number": f"DOC-{doc_type}",
            "Vendor_Number": "EBU23812",
            "Vendor_PAN": "AAEPZ9355R",
            "Document_Type": doc_type,
            "Posting_Date": "2025-06-19",
            "Local_Amount": 760,
            "Withholding_Tax_Base_Amount": 0,
            "Withholding_Tax_Amount": 0,
            "TDS_Section": "",
        }])[0]

        assert _is_skipped_non_tds_document_without_tds_amounts(transaction) is False


def test_skip_eligible_doc_type_with_tds_section_or_amount_is_validated():
    with_section = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "JV-SECTION",
        "Vendor_Number": "EBU23812",
        "Vendor_PAN": "AAEPZ9355R",
        "Document_Type": "JV",
        "Posting_Date": "2025-06-19",
        "Local_Amount": 760,
        "Withholding_Tax_Base_Amount": 760,
        "Withholding_Tax_Amount": 0,
        "TDS_Section": "194C",
    }])[0]
    with_amount = build_transactions_from_sap_rows([{
        "Company_Code": "1001",
        "Document_Number": "JV-AMOUNT",
        "Vendor_Number": "EBU23812",
        "Vendor_PAN": "AAEPZ9355R",
        "Document_Type": "JV",
        "Posting_Date": "2025-06-19",
        "Local_Amount": 760,
        "Withholding_Tax_Base_Amount": 760,
        "Withholding_Tax_Amount": 10,
        "TDS_Section": "",
    }])[0]

    assert _is_skipped_non_tds_document_without_tds_amounts(with_section) is False
    assert _is_skipped_non_tds_document_without_tds_amounts(with_amount) is False


def test_kz_payment_without_advance_marker_is_not_missing_tds_candidate():
    invoice_with_tds = Transaction(
        doc_number="2510162130",
        doc_type="KR",
        posting_date=date(2025, 9, 30),
        company_code="1001",
        vendor_code="EBU23812",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        gl_account="16060001",
        bill_amount=346281.84,
        basic_amount=346281.84,
        tds_deducted_section="194C",
        tds_deducted_rate=1,
        tds_deducted_amount=3463,
    )
    normal_payment = Transaction(
        doc_number="2610380025",
        doc_type="KZ",
        debit_credit="S",
        posting_date=date(2025, 9, 30),
        company_code="1001",
        vendor_code="EBU23812",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        gl_account="16060001",
        bill_amount=48988.07,
        basic_amount=41550.91,
        tds_deducted_amount=0,
        is_advance_payment=False,
    )

    assert check_missing_deduction([invoice_with_tds, normal_payment]) == []


def test_uncleared_rows_are_exposed_as_open_items_in_tds_analysis():
    invoice = Transaction(
        doc_number="2510993976",
        doc_type="KR",
        posting_date=date(2026, 1, 15),
        company_code="1001",
        fiscal_year="2026",
        vendor_code="DIM00420AB",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        assignment_number="20260115",
        clearing_document=None,
        bill_amount=-122301.44,
        basic_amount=104308,
        tds_deducted_section="194C",
        tds_deducted_rate=0.75,
        tds_deducted_amount=782,
    )
    payment_without_tds = Transaction(
        doc_number="1287539966",
        doc_type="BD",
        posting_date=date(2026, 1, 30),
        company_code="1001",
        fiscal_year="2026",
        vendor_code="DIM00420AB",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        assignment_number="20260130",
        clearing_document="",
        bill_amount=976004.52,
        basic_amount=976004.52,
        withholding_tax_base_amount=0,
        tds_deducted_amount=0,
    )

    ledger = _build_case_ledger_from_transactions([invoice, payment_without_tds], [])

    assert len(ledger) == 2
    assert {row["anchorDocNo"] for row in ledger} == {"20260115", "20260130"}
    assert all(row["openItem"] is True for row in ledger)
    assert all(row["groupType"].startswith("OPEN_") for row in ledger)
    assert all(row["status"] == "OPEN" for row in ledger)


def test_kz_with_tds_signal_is_still_checked_for_amount_mismatch():
    transaction = Transaction(
        doc_number="2610380025",
        doc_type="KZ",
        debit_credit="S",
        posting_date=date(2025, 9, 30),
        company_code="1001",
        vendor_code="EBU23812",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        gl_account="16060001",
        bill_amount=48988.07,
        basic_amount=41550.91,
        tds_deducted_section="194C",
        tds_deducted_rate=1,
        tds_deducted_amount=0,
        is_advance_payment=False,
    )

    issues = run_all_checks(transaction)

    assert any(issue.category == "TDS Not Deducted — Amount Zero" for issue in issues)


def test_advance_lifecycle_allows_partial_advance_and_balance_invoice_tds():
    advance = Transaction(
        doc_number="2100002001",
        doc_type="KA",
        posting_date=date(2025, 4, 1),
        company_code="1001",
        fiscal_year="2025",
        vendor_code="V001",
        vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"),
        bill_amount=200000,
        basic_amount=200000,
        tds_deducted_section="194C",
        tds_deducted_rate=2,
        tds_deducted_amount=4000,
        is_advance_payment=True,
        invoice_reference_document="5100001001",
        invoice_reference_fiscal_year="2025",
    )
    invoice = Transaction(
        doc_number="5100001001",
        doc_type="KR",
        posting_date=date(2025, 4, 10),
        company_code="1001",
        fiscal_year="2025",
        vendor_code="V001",
        vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"),
        bill_amount=500000,
        basic_amount=500000,
        tds_deducted_section="194C",
        tds_deducted_rate=2,
        tds_deducted_amount=10000,
    )

    assert check_advance_payment_lifecycle([advance, invoice]) == []


def test_advance_lifecycle_links_by_assignment_number():
    advance = Transaction(
        doc_number="2100002001",
        doc_type="KA",
        assignment_number="5100001001",
        posting_date=date(2025, 4, 1),
        company_code="1001",
        fiscal_year="2025",
        vendor_code="V001",
        vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"),
        bill_amount=200000,
        basic_amount=200000,
        tds_deducted_section="194C",
        tds_deducted_rate=2,
        tds_deducted_amount=4000,
        is_advance_payment=True,
    )
    invoice = Transaction(
        doc_number="5100001001",
        doc_type="KR",
        posting_date=date(2025, 4, 10),
        company_code="1001",
        fiscal_year="2025",
        vendor_code="V001",
        vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"),
        bill_amount=500000,
        basic_amount=500000,
        tds_deducted_section="194C",
        tds_deducted_rate=2,
        tds_deducted_amount=10000,
    )

    assert check_advance_payment_lifecycle([advance, invoice]) == []


def test_advance_lifecycle_flags_chain_level_excess_tds():
    advance = Transaction(
        doc_number="2100002001", doc_type="KA", posting_date=date(2025, 4, 1),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=200000, basic_amount=200000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=4000,
        is_advance_payment=True, invoice_reference_document="5100001001", invoice_reference_fiscal_year="2025",
    )
    invoice = Transaction(
        doc_number="5100001001", doc_type="KR", posting_date=date(2025, 4, 10),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=500000, basic_amount=500000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=12000,
    )

    issues = check_advance_payment_lifecycle([advance, invoice])

    assert len(issues) == 1
    assert issues[0][1].category == "Excess TDS Deducted — Advance Adjusted Invoice"


def _blank_base_advance_chain(invoice_tds):
    # SAP sent the advance with no base amount (read as 0); its TDS is right.
    advance = Transaction(
        doc_number="2100002001", doc_type="KA", posting_date=date(2025, 4, 1),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=100000, basic_amount=0,
        tds_deducted_section="194Q", tds_deducted_rate=0.1, tds_deducted_amount=100,
        is_advance_payment=True, invoice_reference_document="5100001001", invoice_reference_fiscal_year="2025",
    )
    invoice = Transaction(
        doc_number="5100001001", doc_type="KR", posting_date=date(2025, 4, 10),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=1385000, basic_amount=1385000,
        tds_deducted_section="194Q", tds_deducted_rate=0.1, tds_deducted_amount=invoice_tds,
    )
    return advance, invoice


def test_advance_lifecycle_blank_advance_base_is_not_excess():
    advance, invoice = _blank_base_advance_chain(invoice_tds=1385)

    assert check_advance_payment_lifecycle([advance, invoice]) == []


def test_advance_lifecycle_blank_advance_base_still_checks_invoice():
    advance, invoice = _blank_base_advance_chain(invoice_tds=2000)

    issues = check_advance_payment_lifecycle([advance, invoice])

    assert len(issues) == 1
    assert issues[0][1].category == "Excess TDS Deducted — Advance Adjusted Invoice"
    assert "advance base worked out from its TDS" in issues[0][1].message


def _blank_base_ldc_chain(invoice_tds):
    # LDC at 0.5%; SAP sent the advance with no base amount (read as 0); its TDS is right.
    ldc = dict(
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), tds_deducted_section="194C",
        ldc_exemption_number="LDC-1", ldc_approved_rate=0.5,
    )
    advance = Transaction(
        doc_number="2100002001", doc_type="KA", posting_date=date(2025, 4, 1),
        bill_amount=100000, basic_amount=0, tds_deducted_amount=500, is_advance_payment=True, **ldc,
    )
    invoice = Transaction(
        doc_number="5100001001", doc_type="KR", posting_date=date(2025, 4, 10),
        bill_amount=400000, basic_amount=400000, tds_deducted_amount=invoice_tds, **ldc,
    )
    return advance, invoice


def test_ldc_advance_chain_blank_advance_base_is_not_mismatch():
    advance, invoice = _blank_base_ldc_chain(invoice_tds=2000)

    assert check_ldc_advance_chain(invoice, [advance]).category == "TDS Deducted as per LDC"


def test_ldc_advance_chain_blank_advance_base_still_checks_invoice():
    advance, invoice = _blank_base_ldc_chain(invoice_tds=4000)

    issue = check_ldc_advance_chain(invoice, [advance])

    assert issue.category == "TDS Not Deducted as per LDC"
    assert "Advance base worked out from its TDS" in issue.message


def test_advance_lifecycle_allows_chain_level_tds_for_mantra_case():
    advance = Transaction(
        doc_number="2610455298",
        doc_type="KZ",
        assignment_number="6500010688",
        posting_date=date(2025, 11, 20),
        company_code="1001",
        fiscal_year="2026",
        vendor_code="DIM00977AA",
        vendor_pan="AAFCM9927Q",
        vendor_category=_derive_vendor_category("AAFCM9927Q"),
        bill_amount=3350491,
        basic_amount=3350491,
        tds_deducted_section="194C",
        tds_deducted_rate=2,
        tds_deducted_amount=67010,
        is_advance_payment=True,
    )
    invoice = Transaction(
        doc_number="3189959523",
        doc_type="RE",
        assignment_number="6500010688",
        posting_date=date(2026, 1, 5),
        company_code="1001",
        fiscal_year="2026",
        vendor_code="DIM00977AA",
        vendor_pan="AAFCM9927Q",
        vendor_category=_derive_vendor_category("AAFCM9927Q"),
        bill_amount=-7840148.24,
        basic_amount=3350490.56,
        tds_deducted_section="194C",
        tds_deducted_rate=2,
        tds_deducted_amount=67010,
    )

    assert check_advance_payment_lifecycle([advance, invoice]) == []


def test_advance_lifecycle_does_not_flag_rounded_invoice_tds_when_advance_tds_absent():
    advance = Transaction(
        doc_number="2100002001", doc_type="KA", posting_date=date(2025, 4, 1),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=181798.83, basic_amount=181798.83,
        tds_deducted_section="194Q", tds_deducted_rate=0.1, tds_deducted_amount=0,
        is_advance_payment=True, invoice_reference_document="2510560687", invoice_reference_fiscal_year="2025",
    )
    invoice = Transaction(
        doc_number="2510560687", doc_type="KR", posting_date=date(2025, 5, 28),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=181798.83, basic_amount=181798.83,
        tds_deducted_section="194Q", tds_deducted_rate=0.1, tds_deducted_amount=182,
    )

    issues = check_advance_payment_lifecycle([advance, invoice])

    assert not any(issue.category == "Excess TDS Deducted — Advance Adjusted Invoice" for _, issue in issues)


def test_advance_lifecycle_flags_missing_advance_tds():
    advance = Transaction(
        doc_number="2100002001", doc_type="KA", posting_date=date(2025, 4, 1),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=200000, basic_amount=200000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=0,
        is_advance_payment=True, invoice_reference_document="5100001001", invoice_reference_fiscal_year="2025",
    )
    invoice = Transaction(
        doc_number="5100001001", doc_type="KR", posting_date=date(2025, 4, 10),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=500000, basic_amount=500000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=6000,
    )

    issues = check_advance_payment_lifecycle([advance, invoice])

    assert any(issue.category == "TDS Not Deducted — Advance Payment" for _, issue in issues)
    assert any(issue.category == "Short TDS Deducted — Advance Adjusted Invoice" for _, issue in issues)


def test_advance_clearing_adjustment_does_not_raise_missing_advance_tds():
    adjustment = Transaction(
        doc_number="2610523222",
        doc_type="KZ",
        posting_date=date(2026, 1, 6),
        company_code="1001",
        fiscal_year="2026",
        vendor_code="DIM00977AA",
        vendor_pan="AAFCM9927Q",
        vendor_category=_derive_vendor_category("AAFCM9927Q"),
        bill_amount=-3350491,
        basic_amount=3350491,
        tds_deducted_section="194C",
        tds_deducted_rate=2,
        tds_deducted_amount=0,
        is_advance_payment=True,
        clearing_document="2610523222",
        clearing_fiscal_year="2026",
        invoice_reference_document="2610455298",
        invoice_reference_fiscal_year="2026",
    )

    assert run_all_checks(adjustment) == []


def test_advance_lifecycle_does_not_link_by_clearing_document_only():
    advance = Transaction(
        doc_number="2100002001", doc_type="KA", posting_date=date(2025, 4, 1),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=200000, basic_amount=200000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=4000,
        is_advance_payment=True, clearing_document="900000001", clearing_fiscal_year="2025",
    )
    invoice = Transaction(
        doc_number="5100001001", doc_type="KR", posting_date=date(2025, 4, 10),
        company_code="1001", fiscal_year="2025", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=500000, basic_amount=500000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=10000,
        clearing_document="900000001", clearing_fiscal_year="2025",
    )

    assert check_advance_payment_lifecycle([advance, invoice]) == []


def test_tds_description_decodes_contract_cost_to_old_and_new_section():
    transaction = build_transactions_from_sap_export([{
        "Accounting_Document_Number": "2610000001",
        "Document_Type": "KZ",
        "Posting_Date": "2025-06-27",
        "Vendor_Number": "DIA00483AA",
        "Vendor_PAN": "ABCFA1234K",
        "Amount_Local_Currency": 770974,
        "Withholding_Tax_Base_Amount": 770974,
        "Withholding_Tax_Amount": 15420,
        "tds_rate": 2,
        "tds_description": "Cont. Cos - 2%-New Sec-393(1)6(i)",
    }])[0]

    assert transaction.tds_deducted_section == "194C"
    assert transaction.tds_legacy_section == "194C"
    assert transaction.tds_new_section == "393(1)6(i)"
    assert transaction.tds_deducted_rate == 2


def test_tds_description_decodes_plant_machinery_rent_to_194i():
    transaction = build_transactions_from_sap_export([{
        "Accounting_Document_Number": "2610000002",
        "Document_Type": "KZ",
        "Posting_Date": "2025-06-27",
        "Vendor_Number": "DIA00483AA",
        "Vendor_PAN": "ABCFA1234K",
        "Amount_Local_Currency": 22000,
        "Withholding_Tax_Base_Amount": 22000,
        "Withholding_Tax_Amount": 440,
        "tds_rate": 2,
        "tds_description": "Plt/Mach/Eqpt Cos-2%-N/S-393(1)2(i)",
    }])[0]

    assert transaction.tds_deducted_section == "194I"
    assert transaction.tds_legacy_section == "194I"
    assert transaction.tds_new_section == "393(1)2(i)"
    assert transaction.tds_deducted_rate == 2


def test_excess_tds_check_uses_absolute_signed_invoice_amount():
    transaction = _contractor_transaction("ABCFA1234K", 2.0)
    transaction.bill_amount = -894_329.32
    transaction.basic_amount = 770_974
    transaction.tds_deducted_amount = 15_420

    assert check_excess_tds_exceeds_invoice(transaction) is None


def _vendor_invoice(doc: str, vendor: str = "EBU23812", **overrides) -> Transaction:
    fields = dict(
        doc_number=doc,
        doc_type="KR",
        posting_date=date(2025, 10, 27),
        company_code="1001",
        vendor_code=vendor,
        vendor_name="CAPITAL TRADERS & ENGINEE",
        vendor_pan="AAEPZ9355R",
        vendor_category=_derive_vendor_category("AAEPZ9355R"),
        gl_account="16060001",
        bill_amount=8850.0,
        basic_amount=7500.0,
        tds_deducted_section="194C",
        tds_deducted_rate=1,
        tds_deducted_amount=75,
    )
    fields.update(overrides)
    return Transaction(**fields)


def _missed(doc: str, **overrides) -> Transaction:
    return _vendor_invoice(doc, basic_amount=0.0, tds_deducted_section=None, tds_deducted_rate=None, tds_deducted_amount=0, **overrides)


def test_missed_tds_uses_the_vendors_own_section_and_estimates_the_base():
    # GL 16060001 is the vendor reconciliation account: another vendor's 194Q
    # there must not decide this vendor's expected section.
    other_vendor = [
        _vendor_invoice(f"Q{i}", vendor="OTHER", tds_deducted_section="194Q", tds_deducted_rate=0.1, tds_deducted_amount=8)
        for i in range(5)
    ]
    own = [_vendor_invoice("C1"), _vendor_invoice("C2")]
    missed = _missed("2510511761")

    [(txn, issue)] = check_missing_deduction([*other_vendor, *own, missed])

    assert txn is missed
    assert (issue.expected_section, issue.expected_rate) == ("194C", 1)
    assert round(issue.estimated_base, 2) == 7500.0  # 8,850 at the vendor's 7,500 / 8,850 base ratio
    assert "had TDS deducted on 2 of its 3 invoices" in issue.message
    built = _transaction_issue(1, missed, issue)
    # The issue shows SAP's section and base (none sent); the estimate stays in the message.
    assert built["section"] == "—"
    assert built["ruleSection"] == "194C"
    assert built["taxImpact"] == 0.0


def test_missed_tds_on_interest_text_expects_194a():
    own = [_vendor_invoice("C1"), _vendor_invoice("C2")]
    interest = _missed("2510724369", bill_amount=22672.74, description="MSM intrest F25")

    [(_, issue)] = check_missing_deduction([*own, interest])

    assert (issue.expected_section, issue.expected_rate) == ("194A", 10.0)
    assert issue.estimated_base == 22672.74  # interest carries no GST
    assert _transaction_issue(1, interest, issue)["taxImpact"] == 0.0  # SAP sent no base


def test_line_item_text_column_is_read_as_description():
    [txn] = build_transactions_from_sap_rows([{
        "Company_Code": "1001", "Vendor_Number": "DIS02167AB", "Vendor_Name": "SAIPRASAD INDUSTRIAL SERV",
        "Document_Number": "2510724369", "Line_Item": "001", "Document_Type": "KR", "Posting_Date": "2025-10-27",
        "Local_Amount": "-22672.74", "GL_Account": "0016060001", "Line_Item_Text": "MSM intrest F25",
        "TDS_Section": "194C", "TDS_Rate": "1",
    }])
    assert txn.description == "MSM intrest F25"


def test_advance_with_no_tds_is_one_advance_issue_not_also_amount_zero():
    # SAP records 194C at 2% on an advance, but no TDS amount was deducted.
    advance = Transaction(
        doc_number="2100003001", doc_type="KA", posting_date=date(2026, 6, 2),
        company_code="1001", fiscal_year="2026", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=-100000, basic_amount=-100000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=0,
        is_advance_payment=True,
    )
    issues = run_all_checks(advance)
    assert [issue.category for issue in issues] == ["TDS Not Deducted — Advance Payment"]
    assert issues[0].expected_rate == 2.0
    assert "₹2,000.00 should have been deducted" in issues[0].message


def test_linked_advance_with_no_tds_gets_one_advance_issue_with_both_texts():
    from api.issues import _merged_into_earlier_issue, _transaction_issue

    advance = Transaction(
        doc_number="2100004001", doc_type="KA", assignment_number="5100004001", posting_date=date(2026, 6, 2),
        company_code="1001", fiscal_year="2026", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=-100000, basic_amount=-100000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=0, is_advance_payment=True,
    )
    invoice = Transaction(
        doc_number="5100004001", doc_type="KR", posting_date=date(2026, 6, 10),
        company_code="1001", fiscal_year="2026", vendor_code="V001", vendor_pan="ABCFA1234K",
        vendor_category=_derive_vendor_category("ABCFA1234K"), bill_amount=-150000, basic_amount=-150000,
        tds_deducted_section="194C", tds_deducted_rate=2, tds_deducted_amount=1000,
    )
    raised = [(advance, issue) for issue in run_all_checks(advance)]
    raised += [(txn, issue) for txn, issue in check_advance_payment_lifecycle([advance, invoice]) if txn is advance]
    assert [issue.category for _, issue in raised] == ["TDS Not Deducted — Advance Payment"] * 2

    issues, earlier = [], {}
    for txn, rule_issue in raised:
        if not _merged_into_earlier_issue(earlier, txn, rule_issue):
            issue = _transaction_issue(len(issues) + 1, txn, rule_issue)
            earlier[(id(txn), rule_issue.category)] = issue
            issues.append(issue)
    assert len(issues) == 1
    assert "should have been deducted" in issues[0]["description"]
    assert "linked to invoice 5100004001" in issues[0]["description"]


def _ldc_transaction(section: str, exemption: float, tds: float, pan: str = "ABCFA1234K") -> Transaction:
    return Transaction(
        doc_number="TEST-LDC", doc_type="KR", posting_date=date(2025, 8, 4), vendor_code="V001",
        vendor_pan=pan, vendor_category=_derive_vendor_category(pan),
        bill_amount=100_000, basic_amount=100_000, tds_deducted_section=section,
        tds_deducted_amount=tds, ldc_exemption_number="1AB0725BXV", ldc_exemption_percent=exemption,
        ldc_exempt_from=date(2025, 4, 1), ldc_exempt_to=date(2026, 3, 31),
    )


def test_ldc_70_percent_exemption_expects_30_percent_of_the_statutory_rate():
    # 194J at 10%, 70% exempt -> 3%; 194C company at 2%, 70% exempt -> 0.6%.
    [issue] = run_all_checks(_ldc_transaction("194J", 70, 10_000))
    assert issue.category == "TDS Not Deducted as per LDC"
    assert issue.expected_rate == 3.0
    [issue] = run_all_checks(_ldc_transaction("194C", 70, 2_000))
    assert issue.expected_rate == 0.6
    # ₹600 on ₹1,00,000 is exactly 0.6%: only the informational "deducted as per LDC" note.
    assert [issue.severity for issue in run_all_checks(_ldc_transaction("194C", 70, 600))] == ["low"]


def test_ldc_partial_exemption_with_unknown_normal_rate_is_never_expected_at_0_percent():
    # 194I without the rent nature has no single normal rate: 70% of it is unknown, not 0%.
    issues = run_all_checks(_ldc_transaction("194I", 70, 2_000))
    assert all(issue.category != "TDS Not Deducted as per LDC" for issue in issues)
    assert all(issue.expected_rate != 0 for issue in issues)
    # A nil (100%) certificate still expects 0%, whatever the normal rate.
    [issue] = run_all_checks(_ldc_transaction("194I", 100, 2_000))
    assert issue.category == "TDS Not Deducted as per LDC" and issue.expected_rate == 0.0


def test_ldc_partial_exemption_with_no_tds_is_never_correct():
    # 2610654216: KZ, no TDS section, SAP applicable rate 0%, 70% certificate,
    # ₹0 TDS. Used to pass as "correctly applied" (70% of 0% = 0%).
    for applicable_rate in (0.0, None):
        txn = _ldc_transaction("", 70, 0)
        txn.doc_type = "KZ"
        txn.tds_deducted_section = None
        txn.tds_applicable_rate = applicable_rate
        [issue] = run_all_checks(txn)
        assert issue.category == "TDS Not Deducted as per LDC"
        assert issue.severity == "high"
        assert "only 70% exemption" in issue.message
    # A 100% certificate allows nil TDS: still correct.
    nil = _ldc_transaction("", 100, 0)
    nil.tds_deducted_section = None
    nil.tds_applicable_rate = 0.0
    assert [issue.severity for issue in run_all_checks(nil)] == ["low"]


def test_credit_card_payment_is_tds_not_applicable():
    from rules.tds_rule_engine import check_missing_deduction, is_credit_card_payment

    def line(vendor, text, tds=0.0, doc="KR"):
        return Transaction(
            doc_number=f"CC-{vendor[:4]}-{text[:4]}-{tds}", doc_type=doc, posting_date=date(2025, 7, 31),
            vendor_code="AXIS6480", vendor_name=vendor, vendor_pan="AAACU2414K", gl_account="0016060001",
            description=text, bill_amount=-101_900, basic_amount=None, tds_deducted_amount=tds,
        )

    by_text = line("AXIS BANK LTD-6480", "*credit card exp for JULY25")
    by_name = line("AXIS CREDIT CARD 5285710000001114", "P PRAVEEN/CJB/MAA/1000795581", doc="EX")
    assert is_credit_card_payment(by_text) and is_credit_card_payment(by_name)
    assert not is_credit_card_payment(line("AXIS BANK LTD-6480", "bank charges"))
    [issue] = run_all_checks(by_text)
    assert issue.category == "TDS Not Applicable" and issue.severity == "low"
    # TDS deducted on a card line (with a section; without one "TDS Section Missing" comes first).
    deducted = line("AXIS BANK LTD-6480", "credit card exp", tds=100.0)
    deducted.tds_deducted_section = "194C"
    deducted.tds_deducted_rate = 2.0
    [issue] = run_all_checks(deducted)
    assert issue.category == "TDS Not Applicable — Violation"

    # GL 0016060001 has TDS on most lines; the card line is still not "possibly missed".
    others = [
        Transaction(
            doc_number=f"INV{i}", doc_type="KR", posting_date=date(2025, 7, 31), vendor_code=f"V{i}",
            vendor_pan="ABCFA1234K", gl_account="0016060001", bill_amount=-10_000, basic_amount=-10_000,
            tds_deducted_section="194C", tds_deducted_rate=2.0, tds_deducted_amount=200.0,
        )
        for i in range(5)
    ]
    assert check_missing_deduction([*others, by_text]) == []


def test_security_deposit_special_gl_is_tds_not_applicable():
    from rules.tds_rule_engine import check_missing_deduction

    def line(indicator, tds=0.0, section=None):
        return Transaction(
            doc_number=f"SD-{indicator}-{tds}", doc_type="KR", posting_date=date(2025, 7, 31), vendor_code="V9",
            # SAP sends no base on a deposit line without TDS (a base with ₹0 TDS
            # goes to the normal checks: test_not_applicable_only_when_sap_shows_no_section_base_or_tds).
            vendor_pan="ABCFA1234K", gl_account="0016060001", bill_amount=-50_000,
            basic_amount=-50_000 if section else None,
            special_gl_indicator=indicator, tds_deducted_amount=tds,
            tds_deducted_section=section, tds_deducted_rate=2.0 if section else None,
        )

    for indicator in ("1", "2", "B", "D", "G", "H", "L", "N", "Q", "R"):
        [issue] = run_all_checks(line(indicator))
        assert issue.category == "TDS Not Applicable" and f"special GL indicator {indicator}" in issue.message
    [issue] = run_all_checks(line("D", tds=1_000.0, section="194C"))
    assert issue.category == "TDS Not Applicable — Violation"
    # "A" (advance) is a TDS event, not a deposit.
    assert all(issue.category != "TDS Not Applicable" for issue in run_all_checks(line("A")))

    # Not "possibly missed" on a GL where most lines have TDS.
    others = [
        Transaction(
            doc_number=f"INV{i}", doc_type="KR", posting_date=date(2025, 7, 31), vendor_code=f"V{i}",
            vendor_pan="ABCFA1234K", gl_account="0016060001", bill_amount=-10_000, basic_amount=-10_000,
            tds_deducted_section="194C", tds_deducted_rate=2.0, tds_deducted_amount=200.0,
        )
        for i in range(5)
    ]
    deposit = line("D")
    assert check_missing_deduction([*others, deposit]) == []


def test_sap_short_section_codes_read_as_194j_with_their_own_rate():
    # 3189544009: SAP section 94JB (194J(b), professional 10%), LDC 70% -> 3%; ₹799 on ₹26,606.88 is 3.00%.
    txn = _ldc_transaction("94JB", 70, 799)
    txn.basic_amount = -26_606.88
    txn.bill_amount = -26_606.88
    txn.tds_legacy_section = "94JB"
    assert _get_applicable_rate(txn) == 3.0
    assert [issue.severity for issue in run_all_checks(txn)] == ["low"]  # deducted as per LDC

    short = _ldc_transaction("94JB", 70, 100)
    [issue] = run_all_checks(short)
    assert issue.category == "TDS Not Deducted as per LDC" and issue.expected_rate == 3.0

    # 94JA is 194J(a), technical services at 2%.
    technical = _ldc_transaction("94JA", 0, 2_000)
    technical.ldc_exemption_number = technical.ldc_exemption_percent = None
    assert _get_applicable_rate(technical) == 2.0


def test_canonical_section():
    from rules.tds_rule_engine import canonical_section

    assert canonical_section("94JB") == "194J"
    assert canonical_section("94ja") == "194J"
    assert canonical_section("94IA") == "194IA"
    assert canonical_section("194J / 393(1)6(iii)") == "194J"
    assert canonical_section("194C") == "194C"
    assert canonical_section("94ZZ") == "94ZZ"


def test_text_rules_make_fastag_telephone_rto_insurance_not_applicable():
    from rules.tds_rule_engine import check_missing_deduction, not_applicable_reason

    def line(vendor, text, tds=0.0, section=None):
        return Transaction(
            doc_number=f"T-{vendor[:6]}-{text[:6]}-{tds}", doc_type="KR", posting_date=date(2026, 1, 7),
            vendor_code="V1", vendor_name=vendor, vendor_pan="AAACH2702H", gl_account="0016060001",
            description=text, bill_amount=-15_032, basic_amount=None, tds_deducted_amount=tds,
            tds_deducted_section=section, tds_deducted_rate=2.0 if section else None,
        )

    # Lines from the GL-0016060001 test file.
    cases = {
        "FASTag": line("HDFC BANK LTD.", "F26/Amt PAID FOR FASTAG-Dec'25"),
        "Telephone": line("AO (CASH), BSNL, NASHIK", "TELEPHONE BILL - ECC(01.12.2025-31.12.2025)"),
        "RTO": line("*YOURSELF-(DEMAND DRAFT)", "AMBULANCE ROAD TAX-Dd for rto road tax"),
        "Insurance": line("MAGMA GENERAL INSURANCE LIMITED", "GMC policy no P0026200002/6115/100255"),
    }
    for word, txn in cases.items():
        assert not_applicable_reason(txn).startswith(word), word
        [issue] = run_all_checks(txn)
        assert issue.category == "TDS Not Applicable" and issue.severity == "low", word
    assert not_applicable_reason(line("BSNL", "data line rental")).startswith("Telephone")
    assert not_applicable_reason(line("ANY VENDOR", "Fast Tag recharge")).startswith("FASTag")

    # Not caught: dealer VAHAN incentive scheme, insurance broker, other text.
    assert not_applicable_reason(line("SANTOSH AUTO", "VAHANREGN-SEP-25-X300")) is None
    assert not_applicable_reason(line("XYZ INSURANCE BROKERS PVT LTD", "brokerage")) is None
    assert not_applicable_reason(line("HDFC BANK LTD.", "processing charges")) is None

    # Text is weaker evidence: a matching line with TDS is left to the other checks.
    with_tds = line("AO (CASH), BSNL, NASHIK", "TELEPHONE BILL", tds=300.0, section="194C")
    assert not_applicable_reason(with_tds) is None
    assert all(issue.category != "TDS Not Applicable — Violation" for issue in run_all_checks(with_tds))

    # GL 0016060001 has TDS on most lines; these are still not "possibly missed".
    others = [
        Transaction(
            doc_number=f"INV{i}", doc_type="KR", posting_date=date(2026, 1, 7), vendor_code=f"V{i + 10}",
            vendor_pan="ABCFA1234K", gl_account="0016060001", bill_amount=-10_000, basic_amount=-10_000,
            tds_deducted_section="194C", tds_deducted_rate=2.0, tds_deducted_amount=200.0,
        )
        for i in range(5)
    ]
    assert check_missing_deduction([*others, *cases.values()]) == []


def test_not_applicable_only_when_sap_shows_no_section_base_or_tds():
    from rules.tds_rule_engine import not_applicable_reason

    def line(vendor, text, section=None, base=None, tds=0.0, indicator=None, code=None):
        return Transaction(
            doc_number="NA-1", doc_type="KR", posting_date=date(2026, 1, 7), vendor_code="V1",
            vendor_name=vendor, vendor_pan="AABCB5576G", gl_account="0016060001", description=text,
            bill_amount=-10_000, basic_amount=base, tds_deducted_amount=tds, tds_deducted_section=section,
            tds_deducted_rate=2.0 if section else None, special_gl_indicator=indicator, withholding_tax_code=code,
        )

    rules = {
        "telephone": ("AO (CASH), BSNL, NASHIK", "TELEPHONE BILL", None),
        "credit card": ("AXIS BANK LTD-6480", "credit card exp", None),
        "security deposit": ("ANY VENDOR", "deposit", "D"),
    }
    for name, (vendor, text, indicator) in rules.items():
        assert not_applicable_reason(line(vendor, text, indicator=indicator)), name
        # SAP set up TDS (section, base or withholding code) but none deducted: normal checks run.
        for setup in ({"section": "194C", "base": -10_000}, {"base": -10_000}, {"section": "194C"}, {"code": "C1"}):
            txn = line(vendor, text, indicator=indicator, **setup)
            assert not_applicable_reason(txn) is None, (name, setup)
            assert all(issue.category != "TDS Not Applicable" for issue in run_all_checks(txn)), (name, setup)
    # Section and base with ₹0 TDS on a telephone line reads like any other line.
    [issue] = run_all_checks(line("AO (CASH), BSNL, NASHIK", "TELEPHONE BILL", section="194C", base=-10_000))
    assert issue.category == "TDS Not Deducted — Amount Zero"
    # TDS deducted on a card / deposit line is still a violation.
    card = line("AXIS BANK LTD-6480", "credit card exp", section="194C", base=-10_000, tds=200.0)
    assert [issue.category for issue in run_all_checks(card)] == ["TDS Not Applicable — Violation"]


def test_credit_card_any_bank_and_spelling_variants():
    from rules.tds_rule_engine import is_credit_card_payment, not_applicable_reason

    def line(vendor="HDFC BANK LTD.", text="", assignment="", base=None, code=None):
        return Transaction(
            doc_number="CC-1", doc_type="KR", posting_date=date(2026, 1, 7), vendor_code="H1",
            vendor_name=vendor, vendor_pan="AAACH2702H", gl_account="0016060001", description=text,
            assignment_number=assignment, bill_amount=-5_000, basic_amount=base, tds_deducted_amount=0.0,
            withholding_tax_code=code,
        )

    for txn in (
        line(vendor="HDFC CREDIT CARD 12345"), line(vendor="ICICI CREDITCARD 4321"),
        line(text="Credit-Card bill Dec'25"), line(text="CR. CARD payment"), line(text="credit crd exp"),
        line(assignment="HDFC CREDIT CARD"),
    ):
        assert is_credit_card_payment(txn), (txn.vendor_name, txn.description, txn.assignment_number)
        [issue] = run_all_checks(txn)
        assert issue.category == "TDS Not Applicable"
    for txn in (line(text="CC charges"), line(text="discard old stock"), line(text="credit note"), line(assignment="SCRAP CARDBOARD")):
        assert not is_credit_card_payment(txn), txn.description or txn.assignment_number
    # The section / base check still applies: SAP set up TDS on the line, so normal checks run.
    assert not_applicable_reason(line(vendor="HDFC CREDIT CARD 12345", base=-5_000)) is None
    assert not_applicable_reason(line(vendor="HDFC CREDIT CARD 12345", code="C1")) is None


def test_fastag_spellings_and_assignment():
    from rules.tds_rule_engine import not_applicable_reason

    def line(text="", assignment=""):
        return Transaction(
            doc_number="FT-1", doc_type="KR", posting_date=date(2026, 1, 7), vendor_code="H5320",
            vendor_name="HDFC BANK LTD.", vendor_pan="AAACH2702H", gl_account="0016060001",
            description=text, assignment_number=assignment, bill_amount=-15_032, basic_amount=None,
            tds_deducted_amount=0.0,
        )

    for text in ("PAID FOR FASTAG-Dec'25", "fasttag recharge", "Fast Tag", "FAST-TAG", "fastage bill", "fasstag", "FASTAGS"):
        assert (not_applicable_reason(line(text=text)) or "").startswith("FASTag"), text
    # Only in the assignment, also cut off at 18 characters.
    assert not_applicable_reason(line(assignment="FASTAG DEC25")).startswith("FASTag")
    assert not_applicable_reason(line(assignment="F26/PAID FOR FASTA")).startswith("FASTag")
    for text in ("FAST MOVING ITEMS", "breakfast", "fast delivery charges"):
        assert not_applicable_reason(line(text=text)) is None, text
    assert not_applicable_reason(line(text="FASTA")) is None  # a cut-off word counts only in the assignment
