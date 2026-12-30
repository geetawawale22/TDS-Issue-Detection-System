from pydantic import BaseModel
from typing import Optional
from datetime import date


class Transaction(BaseModel):
    """
    Standard internal transaction shape. Every rule in the engine
    operates ONLY on this model — never on raw SAP column names.
    When real Mahindra data structure is confirmed, only the
    translator function that builds this object changes.
    """

    # --- Document Identification ---
    doc_number: str
    line_item_number: Optional[str] = None      # BUZEI — not yet confirmed by Mahindra
    doc_type: str                                 # KZ, RE, KR, AB, AC, KA etc.
    transaction_kind: Optional[str] = None
    assignment_number: Optional[str] = None
    posting_date: date
    bill_date: Optional[date] = None
    bill_no: Optional[str] = None
    po_no: Optional[str] = None
    company_code: Optional[str] = None            # BUKRS — not yet confirmed
    fiscal_year: Optional[str] = None

    # --- Vendor Information ---
    vendor_code: str
    vendor_name: Optional[str] = None
    vendor_pan: str
    vendor_pan_status: Optional[str] = None       # Government PAN check result (pan_verifications.status), if any
    vendor_category: Optional[str] = None         # derived from PAN 4th char, or SAP field if confirmed
    person: Optional[str] = None

    # --- GL / Nature of Transaction ---
    gl_account: Optional[str] = None
    profit_center: Optional[str] = None  # PRCTR, per line item
    user_name: Optional[str] = None  # SAP user who posted the document; display only, never read by the rules
    gl_description: Optional[str] = None
    # SAP GL_Account_Description (e.g. 'Sundry Creditors - Expenses/Services'):
    # shown in the GL Ledger only, never read by the rules.
    gl_account_description: Optional[str] = None
    description: Optional[str] = None              # line-item text (SGTXT) — shown in reports only
    hsn_sac_code: Optional[str] = None            # not yet confirmed by Mahindra
    expected_tds_section: Optional[str] = None     # derived from GL mapping when available
    gl_tds_applicability: Optional[str] = None     # applicable / conditional / not_applicable / verify
    gl_rule_reason: Optional[str] = None
    gl_rule_source: Optional[str] = None

    # --- Amounts ---
    bill_amount: float
    # SAP Local_Amount (company currency). Display only, never read by the rules;
    # local_amount_of() falls back to bill_amount when the file has no such column.
    local_amount: Optional[float] = None
    basic_amount: Optional[float] = None          # TDS calculation base (assumed GST-excluded); may be absent in SAP extracts
    debit_credit: Optional[str] = None            # H / S
    clearing_document: Optional[str] = None
    clearing_fiscal_year: Optional[str] = None
    clearing_date: Optional[date] = None
    invoice_reference_document: Optional[str] = None  # REBZG
    invoice_reference_fiscal_year: Optional[str] = None  # REBZJ
    invoice_reference_line_item: Optional[str] = None  # REBZZ
    reversal_document: Optional[str] = None  # STBLG — the paired reversal / reversed document
    reversal_fiscal_year: Optional[str] = None  # STJAH

    # --- Flags (POC-derived logic, populated during ingestion or later confirmed by Mahindra) ---
    is_advance_payment: Optional[bool] = None      # True if doc_type indicates advance (e.g. KZ)
    special_gl_indicator: Optional[str] = None     # SAP UMSKZ, e.g. 'A' advance, 'D' security deposit
    is_provision_entry: Optional[bool] = None       # True for year-end provision entries
    is_non_filer: Optional[bool] = None              # Section 206AB — vendor hasn't filed ITR
    has_form_15g_15h: Optional[bool] = None
    is_transporter: Optional[bool] = None            # 194C transporter exemption
    residential_status: Optional[str] = None         # "Resident" / "Non-Resident"

    # --- TDS Applicable (what SHOULD have been deducted) ---
    tds_applicable_section: Optional[str] = None   # not yet confirmed by Mahindra
    tds_applicable_rate: Optional[float] = None
    tds_applicable_amount: Optional[float] = None

    # --- TDS Deducted (what WAS actually deducted) ---
    # `tds_deducted_section` remains the legacy compatibility key used by the
    # current YAML rule engine. The statutory/source references are preserved
    # separately so post-1-Apr-2026 UI and audit records retain Section 393.
    tds_raw_section: Optional[str] = None
    tds_raw_amount: Optional[float] = None
    tds_deducted_section: Optional[str] = None
    tds_legacy_section: Optional[str] = None
    tds_new_section: Optional[str] = None          # e.g. "393(1)6(i)"
    tds_deducted_rate: Optional[float] = None      # e.g. 2.0 — actual percentage
    tds_deducted_amount: Optional[float] = None    # actual ₹ deducted — not yet confirmed by Mahindra
    withholding_tax_type: Optional[str] = None
    withholding_tax_code: Optional[str] = None
    withholding_tax_base_amount: Optional[float] = None

    # --- LDC (Lower Deduction Certificate) — optional, only if applicable ---
    ldc_exemption_percent: Optional[float] = None
    ldc_exempt_from: Optional[date] = None
    ldc_exempt_to: Optional[date] = None
    ldc_exemption_number: Optional[str] = None
    ldc_exemption_reason: Optional[str] = None
    ldc_approved_rate: Optional[float] = None

    # --- Advance Payment Linkage — optional, only if applicable ---
    advance_document_reference: Optional[str] = None

    class Config:
        from_attributes = True


def local_amount_of(txn) -> float:
    """The line's amount in local currency: Local_Amount, else the document amount."""
    value = getattr(txn, "local_amount", None)
    return float(value) if value is not None else float(getattr(txn, "bill_amount", 0) or 0)
