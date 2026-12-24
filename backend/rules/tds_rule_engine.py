import math
import yaml
from functools import lru_cache
from pathlib import Path
from typing import Optional
from datetime import date
import re
from rules.doc_types import INVOICE_DOC_TYPES, NON_TDS_DEDUCTION_DOC_TYPES, PAYMENT_DOC_TYPES
from rules.transaction_model import Transaction
from collections import Counter, defaultdict

# ============================================================
# Load tds_sections.yaml once when this module is imported.
# This is our "source of truth" for applicable rates/thresholds
# until Mahindra sends real TDS Applicable data per transaction.
# ============================================================

NON_RESIDENT_SECTIONS = {"194E", "194LC", "195", "196A", "196B", "196C", "196D"}
CONFIG_PATH = Path(__file__).parent.parent / "config" / "tds_sections.yaml"
PAN_FORMAT_REGEX = re.compile(r"^[A-Z]{5}[0-9]{4}[A-Z]$")


def _format_display_date(value: date | None) -> str:
    return value.strftime("%d-%m-%Y") if value else "—"

with open(CONFIG_PATH, "r") as f:
    TDS_CONFIG = yaml.safe_load(f)

SECTIONS = TDS_CONFIG["sections"]
CROSS_RULES = TDS_CONFIG["cross_section_rules"]
MISSING_DEDUCTION_COVERAGE_THRESHOLD = TDS_CONFIG.get("missing_deduction_check", {}).get(
    "gl_coverage_medium_threshold", 0.8
)
TDS_AMOUNT_ROUNDING_TOLERANCE = 1.0
# Per-row TDS amount tolerance agreed with the business: differences up to
# ₹0.50 either way are rounding, not an issue.
TDS_ROW_AMOUNT_TOLERANCE = 0.5
PAYMENT_TYPE_TO_SECTION = {
    str(section_config.get("payment_type", "")).strip().lower(): section_code
    for section_code, section_config in SECTIONS.items()
    if section_config.get("payment_type")
}
PAYMENT_TYPE_TEXT_PATTERNS = (
    ("purchase", (r"\bpurc(?:hase)?\b.*\bgood", r"\bgoods?\b")),
    ("commission", (r"\bcomm(?:ission)?\b",)),
    ("brokerage", (r"\bbrokerage\b",)),
    ("contract", (r"\bcontract(?:or)?\b", r"\bcont\.?\s*(?:cos|co|cost|contract)", r"\bind\s*/\s*huf\b.*\b1(?:\.0)?\s*%")),
    ("professional", (r"\bprofessional\b",)),
    ("technical", (r"\btechnical\b",)),
    ("rent", (r"\brent\b",)),
    ("interest", (r"\binterest\b",)),
    ("dividend", (r"\bdividend\b",)),
    ("ecommerce", (r"\be[- ]?commerce\b",)),
)
ALWAYS_VALIDATE_DOC_TYPES = {"RE", "KZ", "KR", "KG", "LQ"}
# NON_TDS_DEDUCTION_DOC_TYPES (skip when TDS-blank), PAYMENT_DOC_TYPES and
# INVOICE_DOC_TYPES come from the client's SAP doc-type master: rules/doc_types.py


# ============================================================
# ISSUE RESULT — what every check function returns
# ============================================================

class TDSIssue:
    """
    Represents the outcome of running a transaction through the
    rule engine. category matches Mahindra's own 8 classifications.
    """
    def __init__(
        self,
        category: str,
        message: str,
        severity: str = "medium",
        issue_code: Optional[str] = None,
        expected_rate: Optional[float] = None,
        expected_section: Optional[str] = None,
        estimated_base: Optional[float] = None,
    ):
        self.category = category
        self.message = message
        self.severity = severity  # "high", "medium", "low"
        self.issue_code = issue_code or category.upper().replace(" ", "_")
        self.expected_rate = expected_rate
        self.expected_section = expected_section
        # TDS base worked out by the rule when SAP sent none (e.g. a missed
        # deduction has no withholding base); used for expected TDS / tax impact.
        self.estimated_base = estimated_base

    def __repr__(self):
        return f"<TDSIssue category={self.category} severity={self.severity}>"

    def to_dict(self):
        return {
            "issue_code": self.issue_code,
            "category": self.category,
            "message": self.message,
            "severity": self.severity,
            "expected_rate": self.expected_rate,
            "expected_section": self.expected_section,
        }


# ============================================================
# NEW-LAW CLAUSE DECODER (Mahindra's real SAP export format)
#
# Mahindra's live SAP export represents TDS_Section as a rich
# descriptive string, e.g. "Ind/HUF - 1%-New Sec-393(1)6(i)"
# instead of a plain old-style code like "194C". This decodes
# that string into (old_section, rate) so the rest of the rule
# engine — which is built entirely around old section codes
# (194C, 194J, etc.) — needs NO changes at all.
#
# Section 393(1) is a resident-payment table. This map preserves the
# corresponding legacy section solely as the rule-engine key; filings after
# 1-Apr-2026 must continue to use the Section 393 table reference.
# ============================================================

CLAUSE_TO_SECTION = {
    "1(i)": "194D",          # Insurance commission
    "1(ii)": "194H",         # Commission / brokerage
    "2(i)": "194IB",         # Rent — Individual/HUF not otherwise specified
    "2(ii)": "194I",         # Rent — specified payer
    "3(i)": "194IA",         # Transfer of immovable property
    "3(ii)": "194IC",        # Specified development agreement
    "3(iii)": "194LA",       # Compulsory acquisition compensation
    "4(i)": "194K",          # Mutual-fund / specified-unit income
    "4(ii)": "194LBA",       # Business-trust unit income
    "4(iii)": "194LBB",      # Investment-fund unit income
    "4(iv)": "194LBC",       # Securitisation-trust income
    "5(i)": "193",           # Interest on securities
    "5(ii)": "194A",         # Interest other than securities — bank/co-op/post office
    "5(iii)": "194A",        # Interest other than securities — other payer
    "6(i)": "194C",          # Contractor payments
    "6(ii)": "194M",         # Certain payments by Individual/HUF
    # SAP texts may stop at 6(iii) or write "6(iii)a/b" without brackets
    # (94JA/94JB/194J); every 6(iii) sub-clause is 194J.
    "6(iii)": "194J",        # Fees for professional / technical services
    "6(iii)(a)": "194J",     # Technical services
    "6(iii)(b)": "194J",     # Professional services
    "6(iii)(c)": "194J",     # Director remuneration/fees/commission
    "6(iii)(d)": "194J",     # Royalty
    "6(iii)(e)": "194J",     # Specified payment under section 26(2)(h)
    "7": "194",              # Dividend
    "8(i)": "194DA",         # Life-insurance-policy payment
    "8(ii)": "194Q",         # Purchase of goods
    "8(iii)": "194P",        # Specified senior citizen — out of AP scope
    "8(iv)": "194R",         # Benefit or perquisite
    "8(v)": "194O",          # E-commerce operator payment
    "8(vi)": "194S",         # Virtual digital asset transfer
}

# Section 393(2) (non-residents) and 393(3) table items, as labelled in
# Mahindra's SAP withholding tax code master, e.g. "...-N/S.393(2) 17" (195),
# "...-N/S 393(2)(2,3,4)" (194LC), "...-New Sec.393(3)(i)" (194B).
CLAUSE_TO_SECTION_393_2 = {
    "1": "194E",             # Non-resident sportsmen / sports association
    "2": "194LC",            # Interest to a non-resident (items 2, 3, 4)
    "3": "194LC",
    "4": "194LC",
    "17": "195",             # Any other sum paid to a non-resident
}
CLAUSE_TO_SECTION_393_3 = {
    "i": "194B",             # Winnings from lottery / crossword puzzle
    "4": "194G",             # Commission on sale of lottery tickets
}

_CLAUSE_REGEX = re.compile(
    r"393\s*\(\s*1\s*\)\s*(\d+(?:\s*\(\s*[a-z]+\s*\)?){0,2})",
    re.IGNORECASE,
)
# "393(2) 17", "393(2)(2,3,4)", "393(3)(i)", "393(3)4" -> (sub-section, first item)
_OTHER_SUBSECTION_REGEX = re.compile(
    r"393\s*\(\s*([23])\s*\)\s*\(?\s*(\d+|[ivx]+)\b",
    re.IGNORECASE,
)
_RENT_PLANT_CLAUSE_REGEX = re.compile(r"\b(plt|plant|mach|eqpt|equip)", re.IGNORECASE)
# Purchase of immovable property is 194IA whatever clause the SAP text cites
# (the "4IA" code's text says 393(1)2(i), which is the rent clause).
_IMMOVABLE_PURCHASE_REGEX = re.compile(r"\bpurc\w*\b.*\bimmov", re.IGNORECASE)
# Levies that are not income-tax TDS but whose text reads like a TDS nature
# ("Works contract Tax" is not a 194C contractor payment).
_NON_TDS_LEVY_REGEX = re.compile(r"\bworks\s+contract\s+tax\b", re.IGNORECASE)


def _section_from_new_law_reference(raw_text: str) -> tuple[bool, Optional[str]]:
    """(found, section) for a Section 393 table reference in the SAP text.

    found is True when the text cites a Section 393 clause; section is None
    when that clause maps to no known section.
    """
    clause_match = _CLAUSE_REGEX.search(raw_text)
    if clause_match:
        if _IMMOVABLE_PURCHASE_REGEX.search(raw_text):
            return True, "194IA"
        clause = _normalise_clause(clause_match.group(1))
        section = CLAUSE_TO_SECTION.get(clause)
        if clause == "2(i)" and _RENT_PLANT_CLAUSE_REGEX.search(raw_text):
            section = "194I"
        return True, section
    other_match = _OTHER_SUBSECTION_REGEX.search(raw_text)
    if other_match:
        table = CLAUSE_TO_SECTION_393_2 if other_match.group(1) == "2" else CLAUSE_TO_SECTION_393_3
        return True, table.get(other_match.group(2).lower())
    return False, None
_RATE_REGEX = re.compile(r"(\d+(?:\.\d+)?)\s*%")
_LEGACY_SECTION_REGEX = re.compile(r"\b(19\d[A-Z]{0,3})\b", re.IGNORECASE)


def _normalise_clause(raw_clause: str) -> str:
    """Canonicalise SAP clause text, including exports missing a final ')'."""
    parts = re.findall(r"\d+|[a-z]+", raw_clause.lower())
    if not parts:
        return ""
    return parts[0] + "".join(f"({part})" for part in parts[1:])


# Pure function of the SAP text; uploads repeat a handful of distinct
# section strings across thousands of rows, so results are cached.
@lru_cache(maxsize=8192)
def extract_new_section_reference(raw_text: str) -> Optional[str]:
    """Return the exact Section 393(1) table reference present in SAP text."""
    if not raw_text:
        return None
    clause_match = _CLAUSE_REGEX.search(raw_text)
    if not clause_match:
        return None
    clause = _normalise_clause(clause_match.group(1))
    return f"393(1){clause}" if clause else None


# Pure function of the SAP text; uploads repeat a handful of distinct
# section strings across thousands of rows, so results are cached.
@lru_cache(maxsize=8192)
def decode_tds_section_string(raw_text: str) -> tuple:
    """
    Decodes Mahindra's descriptive TDS_Section string (e.g.
    'Ind/HUF - 1%-New Sec-393(1)6(i)') into (old_section, rate).
    Returns (None, None) if the string can't be parsed.
    """
    if not raw_text:
        return None, None

    rate_match = _RATE_REGEX.search(raw_text)

    _, old_section = _section_from_new_law_reference(raw_text)

    # Some SAP descriptions carry an accounting nature plus an edited legacy
    # section token. The nature wins for expected-section derivation: e.g.
    # "Cont. Cos - 2%-194J" is still contractor cost and should expect 194C.
    if old_section is None:
        inferred_payment_type = infer_payment_type_from_tds_text(raw_text)
        old_section = PAYMENT_TYPE_TO_SECTION.get(inferred_payment_type or "")

    # Some SAP descriptions include only the familiar section number rather
    # than a Section 393 table clause. Use it only when no nature was inferred.
    if old_section is None:
        legacy_match = _LEGACY_SECTION_REGEX.search(raw_text)
        if legacy_match:
            old_section = legacy_match.group(1).upper()

    # Interest rows in this SAP export can be labelled only by payment nature,
    # with neither a Section 393 clause nor a legacy section identifier.
    if old_section is None and re.search(r"\binterest\b", raw_text, re.IGNORECASE):
        old_section = "193" if re.search(r"\bsecurit", raw_text, re.IGNORECASE) else "194A"

    rate = float(rate_match.group(1)) if rate_match else None

    return old_section, rate


# "PNS", "NS", "N/S" or "Sec" followed by a number: the text points at a section.
_SECTION_MARKER_REGEX = re.compile(r"(?:\bP?NS|N/S|\bSEC)\s*[-.]?\s*\d", re.IGNORECASE)


# Pure function of the SAP text, cached like the decoder above.
@lru_cache(maxsize=8192)
def applied_section_in_text(raw_text: str) -> tuple[Optional[str], bool]:
    """Section the SAP text itself names, apart from its payment nature.

    decode_tds_section_string lets the nature win ("Cont. Cos - 2%-194J" ->
    194C) because it derives the EXPECTED section. This returns what the text
    says was APPLIED: the Section 393 clause, else a legacy code (194J).
    Returns (section, unrecognised); unrecognised is True when the text points
    at a section reference that maps to no known section (e.g. "PNS392").
    """
    if not raw_text:
        return None, False
    found, section = _section_from_new_law_reference(raw_text)
    if found:
        return section, section is None
    legacy_match = _LEGACY_SECTION_REGEX.search(raw_text)
    if legacy_match:
        return legacy_match.group(1).upper(), False
    if _SECTION_MARKER_REGEX.search(raw_text):
        return None, True
    return None, False


# Pure function of the SAP text; uploads repeat a handful of distinct
# section strings across thousands of rows, so results are cached.
@lru_cache(maxsize=8192)
def infer_payment_type_from_tds_text(raw_text: str) -> Optional[str]:
    """Infer payment type from descriptive TDSSection text when no separate field exists."""
    if not raw_text or _NON_TDS_LEVY_REGEX.search(raw_text):
        return None

    for payment_type, patterns in PAYMENT_TYPE_TEXT_PATTERNS:
        if any(re.search(pattern, raw_text, re.IGNORECASE) for pattern in patterns):
            return payment_type

    return None


# ============================================================
# CHECK 1 — TDS Not Applicable
# ============================================================

def _is_gl_excluded(gl_account: Optional[str], gl_description: Optional[str] = None) -> Optional[str]:
    """GL account numbers are not used for TDS applicability decisions."""
    return None


CREDIT_CARD_REASON = "Credit card payment — TDS not applicable"


# "credit card" as people type it: creditcard, credit-card, credit crd,
# cr card, cr. card. A bare "CC" is left out: it is in too many other texts.
_CREDIT_CARD_TEXT = re.compile(r"\bcredit[\s.\-]*(card|crd)\b|\bcr[\s.\-]*card\b", re.I)


def is_credit_card_payment(txn: Transaction) -> bool:
    """A corporate credit card line, any bank: "credit card" (or a common
    variant) in the vendor name (AXIS CREDIT CARD 5285…, HDFC CREDIT CARD
    12345), the line text ("credit card exp for JULY25") or the assignment.

    Settling a card bill with the bank is not a TDS event (client's TDS Not
    Applicable list, case 12).
    """
    return any(
        _CREDIT_CARD_TEXT.search(text or "")
        for text in (txn.vendor_name, txn.description, txn.assignment_number)
    )


# Special GL indicators for security deposits and other non-advance special
# GL postings (client's TDS Not Applicable list, case 11). "A" (advance) is
# not here: advances are TDS events.
SECURITY_DEPOSIT_SPECIAL_GL = frozenset({"1", "2", "B", "D", "G", "H", "L", "N", "Q", "R"})
SECURITY_DEPOSIT_REASON = "Security deposit / special GL posting — TDS not applicable"


def is_security_deposit(txn: Transaction) -> bool:
    """SAP special GL indicator (UMSKZ) is one of the security deposit ones."""
    return (txn.special_gl_indicator or "").strip().upper() in SECURITY_DEPOSIT_SPECIAL_GL


# Client's TDS Not Applicable list, matched on text because the SAP extract
# carries the vendor's reconciliation GL, not the expense GL the list names.
# Checked against the test files: "VAHAN…" lines are dealer incentive schemes
# with 194R TDS, not RTO payments, so "vahan" is not an RTO word.
# (pattern, where to look, reason); first match wins.
_NOT_APPLICABLE_TEXT_RULES = (
    # fastag, fasttag, fast tag, fast-tag, fastage, fasstag; in the line text
    # or the assignment, which SAP cuts at 18 characters ("…PAID FOR FASTA").
    (re.compile(r"\bfas{1,2}t{1,2}[\s\-]*t?a{1,2}g{1,2}(e|s)?\b", re.I), "text+assignment",
     "FASTag recharge (prepaid toll payment) — TDS not applicable"),
    (re.compile(r"\bfasta$", re.I), "assignment",
     "FASTag recharge (prepaid toll payment) — TDS not applicable"),
    (re.compile(r"\btelephone\b|\bmobile\s+bill|\bphone\s+bill|\blandline\b", re.I), "text",
     "Telephone bill — TDS not applicable"),
    (re.compile(r"\bbsnl\b|\bmtnl\b|bharat\s+sanchar|mahanagar\s+telephone", re.I), "vendor",
     "Telephone bill — TDS not applicable"),
    (re.compile(r"\brto\b|road\s*tax", re.I), "text",
     "RTO / road tax payment — TDS not applicable"),
)
_INSURANCE_VENDOR = re.compile(r"\binsurance\b", re.I)
_INSURANCE_BROKER = re.compile(r"\bbrok", re.I)
INSURANCE_REASON = "Insurance premium paid to an insurance company — TDS not applicable"


def _has_tds(txn: Transaction) -> bool:
    return abs(float(txn.tds_deducted_amount or 0.0)) > 0


def sap_shows_no_tds(txn: Transaction) -> bool:
    """SAP set up no TDS on this line: no section (or withholding tax code),
    no withholding base and no TDS. Only then can a line be called TDS Not
    Applicable; a section or base with ₹0 TDS may be a real miss, so that
    line goes through the normal checks."""
    sections = (
        txn.tds_deducted_section, txn.tds_legacy_section, txn.tds_new_section,
        txn.tds_raw_section, txn.withholding_tax_code,
    )
    if any(str(value or "").strip() for value in sections):
        return False
    if txn.basic_amount is not None and abs(float(txn.basic_amount)) > 0:
        return False
    return not _has_tds(txn)


def text_not_applicable_reason(txn: Transaction) -> Optional[str]:
    """Reason from the line text or vendor name (FASTag, telephone bill,
    RTO / road tax, insurance company), only when SAP shows no section, base
    or TDS: text is weaker evidence, so a line that has any of them is left
    to the other checks (never called a violation)."""
    if not sap_shows_no_tds(txn):
        return None
    text = " ".join((txn.description or "").split())
    assignment = " ".join((txn.assignment_number or "").split())
    texts = {
        "text": text, "vendor": " ".join((txn.vendor_name or "").split()),
        "assignment": assignment, "text+assignment": f"{text} | {assignment}",
    }
    for pattern, where, reason in _NOT_APPLICABLE_TEXT_RULES:
        if pattern.search(texts[where]):
            return reason
    # Premium to an insurer; a broker earns commission, on which TDS applies.
    if _INSURANCE_VENDOR.search(texts["vendor"]) and not _INSURANCE_BROKER.search(texts["vendor"]):
        return INSURANCE_REASON
    return None


def not_applicable_reason(txn: Transaction) -> Optional[str]:
    """Why TDS does not apply to this line from what SAP sends on it
    (security deposit, credit card payment, then the text rules), else None.

    A security deposit or credit card line with TDS deducted keeps its reason
    (it is then a violation). With ₹0 TDS, the reason only holds when SAP
    shows no section and no base either (sap_shows_no_tds)."""
    reason = None
    if is_security_deposit(txn):
        reason = f"{SECURITY_DEPOSIT_REASON} (special GL indicator {txn.special_gl_indicator.strip().upper()})"
    elif is_credit_card_payment(txn):
        reason = CREDIT_CARD_REASON
    if reason:
        return reason if _has_tds(txn) or sap_shows_no_tds(txn) else None
    return text_not_applicable_reason(txn)


def check_tds_not_applicable(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: TDS Not Applicable
    GL-account based exclusions are disabled until a confirmed GL master is
    available. Non-GL signals: credit card payments, security deposits, and
    the text rules (FASTag, telephone, RTO / road tax, insurance company).
    """
    gl_reason = txn.gl_rule_reason if txn.gl_tds_applicability == "not_applicable" else _is_gl_excluded(txn.gl_account, txn.gl_description)
    line_reason = None if gl_reason else not_applicable_reason(txn)
    if line_reason:
        if txn.tds_deducted_amount and txn.tds_deducted_amount > 0:
            return TDSIssue(
                category="TDS Not Applicable — Violation",
                message=f"{line_reason}, but TDS of {txn.tds_deducted_amount} was deducted anyway.",
                severity="high",
            )
        return TDSIssue(
            category="TDS Not Applicable",
            message=f"Correctly not applicable — {line_reason}.",
            severity="low",
        )

    if gl_reason:
        if txn.tds_deducted_amount and txn.tds_deducted_amount > 0:
            return TDSIssue(
                category="TDS Not Applicable — Violation",
                message=f"GL account {txn.gl_account} is excluded ({gl_reason}), but TDS of {txn.tds_deducted_amount} was deducted anyway.",
                severity="high",
            )
        return TDSIssue(
            category="TDS Not Applicable",
            message=f"Correctly not applicable — {gl_reason}",
            severity="low",
        )

    return None


def _is_valid_pan_format(pan: Optional[str]) -> bool:
    """
    Checks PAN follows the standard structure: 5 letters, 4 digits, 1 letter.
    This is a FORMAT check only — confirms the PAN is well-formed, not
    that it's genuinely active/operative with the Income Tax Department.
    """
    if not pan:
        return False
    return bool(PAN_FORMAT_REGEX.match(pan.strip().upper()))


def check_pan_validity(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: PAN Validation (Section 206AA), combined with Section 206AB
    (non-filer) when both conditions apply on the same transaction.

    If PAN is missing or malformed, Section 206AA requires the higher
    20% rate (5% cap instead, specifically for Section 194Q). If the
    vendor is ALSO a specified non-filer (Section 206AB), the law
    requires whichever of the two computed rates is HIGHER — not
    simply 206AA's 20%.

    FIX (previously a gap): this used to stop at 206AA's rate and
    never consider 206AB when PAN was also missing, because
    check_206ab_non_filer is a later override that never runs once
    this one returns. In practice 206AA's 20% is usually already the
    higher figure, since most sections have low statutory rates —
    but for Section 195 (non-resident payments), where statutory
    rates can run well above 10%, 2x the section rate under 206AB can
    exceed 20%. So both candidate rates are now computed here and the
    higher one is applied whenever PAN is missing/invalid.

    A well-formed PAN is also treated as not furnished when the
    Government PAN check (PAN Verification page, stored on the
    transaction as vendor_pan_status) found it INVALID or INOPERATIVE.
    PANs that have not been verified yet are not flagged.
    """
    reason = _pan_failure_reason(txn)
    if reason is None:
        return None  # PAN looks fine — 206AA doesn't apply here.
        # 206AB alone (PAN present, vendor is a non-filer) is handled
        # separately by check_206ab_non_filer further down the chain.

    # PAN missing or malformed — 206AA requires the higher rate
    section_206aa = CROSS_RULES.get("section_206AA", {})
    section_206aa_rate = section_206aa.get("rate", 20.0)

    # Section 194Q has a special 5% cap instead of 20%
    if txn.tds_deducted_section and txn.tds_deducted_section.strip().upper() == "194Q":
        section_206aa_rate = section_206aa.get("exception_194Q", 5.0)

    required_rate = section_206aa_rate
    rule_applied = "206AA"

    # Vendor is ALSO a specified non-filer — 206AB may require an even
    # higher rate (max of 2x the section's statutory rate, or 5%).
    # Take whichever of the two rules' rates is higher; do not stop at 206AA.
    if txn.is_non_filer:
        section_rate = _get_applicable_rate(txn)
        if section_rate is not None:
            section_206ab_rate = max(section_rate * 2, 5.0)
            if section_206ab_rate > required_rate:
                required_rate = section_206ab_rate
                rule_applied = "206AA + 206AB (higher of the two applies)"

    if txn.tds_deducted_rate is None:
        return TDSIssue(
            category="PAN Missing/Invalid — TDS Not Deducted",
            message=f"Vendor PAN is {reason}. Section {rule_applied} requires {required_rate}% TDS, but nothing was deducted.",
            severity="high",
            expected_rate=required_rate,
        )

    if txn.tds_deducted_rate < required_rate:
        return TDSIssue(
            category="PAN Missing/Invalid — Short TDS Deducted",
            message=f"Vendor PAN is {reason}. Section {rule_applied} requires {required_rate}% TDS, but only {txn.tds_deducted_rate}% was deducted.",
            severity="high",
            expected_rate=required_rate,
        )

    return TDSIssue(
        category="PAN Missing/Invalid — Correctly Handled",
        message=f"Vendor PAN is {reason}, and the required {required_rate}% TDS ({rule_applied}) was correctly applied.",
        severity="low",
        expected_rate=required_rate,
    )


def _pan_failure_reason(txn: Transaction) -> Optional[str]:
    """
    Why the vendor PAN counts as "not furnished" under Section 206AA, or
    None when it is fine. Verification results come from the
    pan_verifications table (see services/pan_verification_service.py).
    """
    if not txn.vendor_pan:
        return "missing"
    if not _is_valid_pan_format(txn.vendor_pan):
        return "invalid format"
    pan_status = (txn.vendor_pan_status or "").upper()
    if pan_status == "INVALID":
        return "invalid as per Government PAN verification"
    if pan_status == "INOPERATIVE":
        return "inoperative as per Government PAN verification"
    return None



# SAP's own TDS section codes are at most 4 characters, so 194J(a) and 194J(b)
# arrive as 94JA / 94JB, 194IA as 94IA, and so on. The rules key on 194J etc.
SAP_SHORT_SECTION_CODES = {"94JA": "194J", "94JB": "194J"}
# The short code also says which 194J rate applies: (a) technical services 2%, (b) professional 10%.
SAP_SHORT_SECTION_RATES = {"94JA": 2.0, "94JB": 10.0}


def _raw_section_code(value: Optional[str]) -> Optional[str]:
    if not value:
        return None
    return value.strip().upper().split("/")[0].strip() or None


def canonical_section(value: Optional[str]) -> Optional[str]:
    """Section code as the rules key it: '94JB' -> '194J', '94IA' -> '194IA', '194C' -> '194C'."""
    code = _raw_section_code(value)
    if not code:
        return None
    if code in SAP_SHORT_SECTION_CODES:
        return SAP_SHORT_SECTION_CODES[code]
    if re.fullmatch(r"94[A-Z]{1,3}", code) and f"1{code}" in SECTIONS:
        return f"1{code}"
    return code


def _section_key(value: Optional[str]) -> Optional[str]:
    return canonical_section(value)


def _expected_section_code(txn: Transaction) -> Optional[str]:
    """The section code _expected_section reads, as SAP wrote it (94JB stays 94JB)."""
    return (
        _raw_section_code(txn.expected_tds_section)
        or _raw_section_code(txn.tds_applicable_section)
        or _raw_section_code(txn.tds_deducted_section)
        or _raw_section_code(txn.tds_legacy_section)
    )


def _expected_section(txn: Transaction) -> Optional[str]:
    """GL-derived section wins; SAP applicable/deducted section are fallbacks."""
    return canonical_section(_expected_section_code(txn))


def _actual_section(txn: Transaction) -> Optional[str]:
    return _section_key(txn.tds_deducted_section) or _section_key(txn.tds_legacy_section)


# Rent (194I) has two rates by what is rented: 2% plant, machinery or
# equipment; 10% land, building or furniture. The nature is read from the
# SAP withholding tax code text ("PlantMach Rent@2%", "LandBldg/Fur ...10%"),
# else the GL description, else the line-item text.
RENT_PLANT_MACHINERY = "plant_machinery_equipment"
RENT_LAND_BUILDING = "land_building_furniture"
SECTION_194I_VALID_RATES = {2.0, 10.0}
_RENT_PLANT_PATTERN = re.compile(
    r"plant|\bplt\b|mach|equip|eqpt|\bit[\s-]*assets?\b|computer|laptop|server|vehicle|\bcar\b|crane|forklift|generator|\bdg\s*set",
    re.IGNORECASE,
)
_RENT_LAND_BUILDING_PATTERN = re.compile(
    r"\bland|bldg|build|furn|\bfur\b|office|premises|\bflat\b|house|warehouse|godown|\bshed\b|\bshop\b|factory",
    re.IGNORECASE,
)


def rent_nature(txn: Transaction) -> Optional[str]:
    """RENT_PLANT_MACHINERY / RENT_LAND_BUILDING, or None when the texts do not say.

    A text naming both natures (e.g. "office equipment") says nothing; the
    next text is tried.
    """
    for text in (txn.tds_raw_section, txn.gl_description, txn.description):
        if not text:
            continue
        plant = bool(_RENT_PLANT_PATTERN.search(text))
        building = bool(_RENT_LAND_BUILDING_PATTERN.search(text))
        if plant != building:
            return RENT_PLANT_MACHINERY if plant else RENT_LAND_BUILDING
    return None


def statutory_rate_for_section(section_key: Optional[str], txn: Transaction) -> Optional[float]:
    """Statutory rate of a section for this transaction, from tds_sections.yaml.

    None when the section has no single rate for it: unknown section, a
    DTAA-based rate (195), or rent whose nature cannot be told.
    """
    section_config = SECTIONS.get(_section_key(section_key) or "")
    if not section_config:
        return None

    rate_config = section_config.get("rate") or {}

    if "default" in rate_config:
        return rate_config["default"]

    if "individual_huf" in rate_config and "others" in rate_config:
        if txn.vendor_category in {"Individual", "HUF"}:
            return rate_config["individual_huf"]
        return rate_config["others"]

    if RENT_PLANT_MACHINERY in rate_config or RENT_LAND_BUILDING in rate_config:
        nature = rent_nature(txn)
        return rate_config.get(nature) if nature else None

    return None


def _get_statutory_rate(txn: Transaction) -> Optional[float]:
    """
    Determines the normal statutory TDS rate before Form 197/LDC relief.
    Priority: use Mahindra's own applicable rate if provided, then the
    GL-derived expected section, then SAP's deducted/applicable section.
    """
    if txn.tds_applicable_rate is not None:
        return txn.tds_applicable_rate
    code = _expected_section_code(txn)
    if code in SAP_SHORT_SECTION_RATES:
        return SAP_SHORT_SECTION_RATES[code]
    return statutory_rate_for_section(canonical_section(code), txn)


def _get_applicable_rate(txn: Transaction) -> Optional[float]:
    """
    Determines what the TDS rate SHOULD be after LDC relief, if any.
    """
    statutory_rate = _get_statutory_rate(txn)
    if (txn.ldc_exempt_from and txn.posting_date < txn.ldc_exempt_from) or (
        txn.ldc_exempt_to and txn.posting_date > txn.ldc_exempt_to
    ):
        return statutory_rate
    if txn.ldc_approved_rate is not None:
        return txn.ldc_approved_rate
    if txn.ldc_exemption_percent is not None and statutory_rate is not None:
        return round(statutory_rate * (1 - txn.ldc_exemption_percent / 100), 4)
    return statutory_rate


def _ldc_out_of_date_context(txn: Transaction) -> str:
    if not (txn.ldc_exemption_percent is not None or txn.ldc_approved_rate is not None):
        return ""
    cert = txn.ldc_exemption_number or "LDC certificate"
    if txn.ldc_exempt_from and txn.posting_date < txn.ldc_exempt_from:
        return (
            f"LDC certificate {cert} is valid from {_format_display_date(txn.ldc_exempt_from)}, "
            f"but transaction date is {_format_display_date(txn.posting_date)}; normal statutory TDS applies. "
        )
    if txn.ldc_exempt_to and txn.posting_date > txn.ldc_exempt_to:
        return (
            f"LDC certificate {cert} expired on {_format_display_date(txn.ldc_exempt_to)}, "
            f"but transaction date is {_format_display_date(txn.posting_date)}; normal statutory TDS applies. "
        )
    return ""


# 194J has two legitimate rates (10% professional, 2% technical) but no
# independent way (yet) to know which one a given transaction IS without
# GL/nature-of-service data. To avoid false positives like Mahindra's own
# "TechServFees@2%" example, accept EITHER recognized rate as correct for
# 194J, and only flag if the deducted rate matches NEITHER.
SECTION_194J_VALID_RATES = {2.0, 10.0}


def _check_rent_rate_without_nature(txn: Transaction, deducted_rate: float) -> Optional[TDSIssue]:
    """194I when SAP does not say what is rented: 2% or 10% are both accepted.

    Below 2% is short against even the lower rate, above 10% excess against
    even the higher one; a rate in between cannot be called either way.
    """
    if deducted_rate in SECTION_194I_VALID_RATES:
        return None
    expected_rate = 2.0 if deducted_rate < 2.0 else 10.0 if deducted_rate > 10.0 else None
    expected_amount_text = (
        f" Expected TDS is at least ₹{abs(float(txn.basic_amount) * expected_rate / 100):,.2f}, "
        f"but ₹{abs(float(txn.tds_deducted_amount or 0.0)):,.2f} was deducted."
        if expected_rate == 2.0 and txn.basic_amount is not None
        else f" Expected TDS is at most ₹{abs(float(txn.basic_amount) * expected_rate / 100):,.2f}, "
        f"but ₹{abs(float(txn.tds_deducted_amount or 0.0)):,.2f} was deducted."
        if expected_rate == 10.0 and txn.basic_amount is not None
        else ""
    )
    return TDSIssue(
        category="Wrong TDS Rate",
        message=(
            f"{_ldc_out_of_date_context(txn)}"
            f"TDS deducted at {deducted_rate}% under section 194I, but rent is 2% (plant, machinery, "
            f"equipment) or 10% (land, building, furniture); SAP does not say which was rented."
            f"{expected_amount_text}"
        ),
        severity="high",
        expected_rate=expected_rate,
    )


def check_short_excess_tds(txn: Transaction) -> Optional[TDSIssue]:
    """
    Categories: Short TDS Deducted / Excess TDS Deducted
    """
    if txn.tds_deducted_rate is None:
        return None

    deducted_rate = txn.tds_deducted_rate
    section = (txn.tds_deducted_section or "").strip().upper()

    # 194J special case — two valid rates, no false positive if either matches
    if section == "194J":
        if deducted_rate in SECTION_194J_VALID_RATES:
            return None
        return TDSIssue(
            category="Short/Excess TDS Deducted",
            message=f"TDS deducted at {deducted_rate}% under section 194J, but valid rates are 2% (technical) or 10% (professional).",
            severity="high",
        )

    applicable_rate = _get_applicable_rate(txn)
    if applicable_rate is None:
        if section == "194I" and _expected_section(txn) == "194I":
            return _check_rent_rate_without_nature(txn, deducted_rate)
        return None

    if deducted_rate < applicable_rate:
        expected_amount_text = (
            f" Expected TDS is ₹{abs(float(txn.basic_amount) * applicable_rate / 100):,.2f}, "
            f"but ₹{abs(float(txn.tds_deducted_amount or 0.0)):,.2f} was deducted."
            if txn.basic_amount is not None
            else ""
        )
        return TDSIssue(
            category="Wrong TDS Rate",
            message=(
                f"{_ldc_out_of_date_context(txn)}"
                f"TDS deducted at {deducted_rate}%, but correct rate is {applicable_rate}% "
                f"for section {section}.{expected_amount_text}"
            ),
            severity="high",
            expected_rate=applicable_rate,
        )
    elif deducted_rate > applicable_rate:
        expected_amount_text = (
            f" Expected TDS is ₹{abs(float(txn.basic_amount) * applicable_rate / 100):,.2f}, "
            f"but ₹{abs(float(txn.tds_deducted_amount or 0.0)):,.2f} was deducted."
            if txn.basic_amount is not None
            else ""
        )
        return TDSIssue(
            category="Wrong TDS Rate",
            message=(
                f"{_ldc_out_of_date_context(txn)}"
                f"TDS deducted at {deducted_rate}%, but correct rate is {applicable_rate}% "
                f"for section {section}.{expected_amount_text}"
            ),
            severity="high",
            expected_rate=applicable_rate,
        )

    return None

def _tds_amount_matches(expected_amount: float, actual_amount: float) -> bool:
    """
    True when the deducted amount agrees with the expected amount.
    Compares magnitudes, because SAP posts the base and the TDS with
    independent signs (base on the credit side, TDS positive). Accepts a
    ±₹0.50 difference, and also the expected amount rounded UP to the next
    rupee, which is how SAP posts withholding tax (₹180.19 → ₹181).
    """
    expected = abs(expected_amount)
    actual = abs(actual_amount)
    if abs(actual - expected) <= TDS_ROW_AMOUNT_TOLERANCE:
        return True
    # Subtract a tiny epsilon instead of round(expected, 2): float noise can
    # land 1459.005 at 1459.00499…, which round() drops to 1459.00 (ceil →
    # 1459) though SAP posts 1460; the epsilon still keeps 180.0000001 at 180.
    return actual == math.ceil(expected - 1e-6)


TDS_NOT_DEDUCTED_AMOUNT_ZERO = "TDS Not Deducted — Amount Zero"


def check_amount_consistency(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: Short/Excess TDS Deducted (amount-derived)
    Independently verifies the deducted amount actually matches the
    stated rate applied to the base amount. Catches cases where the
    rate LABEL looks correct but the real math doesn't add up —
    e.g. rate says '1%' but deducted amount works out to 0.85%.

    Rounding differences are allowed via _tds_amount_matches.
    """
    if txn.tds_deducted_amount is None or txn.tds_deducted_rate is None:
        return None  # need both to cross-check

    if not txn.basic_amount or txn.basic_amount == 0:
        return None  # can't compute a meaningful rate without a base

    section = (txn.tds_deducted_section or "").strip().upper()
    applicable_rate = _get_applicable_rate(txn)
    valid_194j_rate = section == "194J" and txn.tds_deducted_rate in SECTION_194J_VALID_RATES
    if applicable_rate is not None and txn.tds_deducted_rate != applicable_rate and not valid_194j_rate:
        return None  # wrong-rate issue already carries the correct amount context

    applicable_rate = _get_applicable_rate(txn)
    expected_rate = applicable_rate if txn.ldc_exemption_percent is not None or txn.ldc_approved_rate is not None else txn.tds_deducted_rate
    if expected_rate is None:
        return None
    expected_amount = abs(txn.basic_amount * (expected_rate / 100))
    actual_amount = abs(txn.tds_deducted_amount)

    if _tds_amount_matches(expected_amount, actual_amount):
        return None  # within rounding tolerance — fine

    implied_rate = (actual_amount / abs(txn.basic_amount)) * 100
    ldc_context = ""
    if txn.ldc_exemption_reason and not txn.ldc_exemption_number:
        ldc_context = f"{txn.ldc_exemption_reason} Normal statutory rate is therefore used. "
    ldc_context = _ldc_out_of_date_context(txn) or ldc_context

    # SAP records a section and rate but no TDS amount at all: nothing was
    # deducted, which is "not deducted", not a short deduction.
    if actual_amount <= TDS_ROW_AMOUNT_TOLERANCE:
        return TDSIssue(
            category=TDS_NOT_DEDUCTED_AMOUNT_ZERO,
            message=(
                f"{ldc_context}"
                f"SAP records TDS at {expected_rate}%, which should give "
                f"₹{expected_amount:,.2f} on a base of ₹{abs(txn.basic_amount):,.2f}, "
                f"but no TDS was deducted (₹0.00)."
            ),
            severity="high",
            expected_rate=expected_rate,
        )

    mismatch_category = (
        "Short TDS Deducted — Amount Mismatch"
        if actual_amount < expected_amount
        else "Excess TDS Deducted — Amount Mismatch"
    )

    return TDSIssue(
        category=mismatch_category,
        message=(
            f"{ldc_context}"
            f"Expected rate is {expected_rate}%, which should give "
            f"₹{expected_amount:,.2f} on a base of ₹{abs(txn.basic_amount):,.2f}, "
            f"but ₹{actual_amount:,.2f} was actually deducted "
            f"(implied rate: {implied_rate:.2f}%)."
        ),
        severity="high",
        expected_rate=expected_rate,
    )


def check_excess_tds_exceeds_invoice(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: Excess TDS Deducted (structural sanity check)
    Ported from POC validate_excess_tds. TDS deducted can never
    legitimately exceed the full invoice/bill amount — if it does,
    something is structurally wrong with the entry (wrong base
    amount, decimal-place error, rate applied twice, etc.),
    regardless of whether the stated RATE itself looks correct.

    Deliberately compared against bill_amount (the full gross invoice
    value), NOT basic_amount (the GST-excluded TDS base). TDS
    exceeding the taxable base alone is a normal excess-TDS scenario,
    already caught by check_short_excess_tds / check_amount_consistency.
    Only exceeding the FULL invoice value is this specific,
    structurally-impossible red flag.
    """
    if txn.tds_deducted_amount is None or not txn.bill_amount:
        return None  # need both to compare

    invoice_amount = abs(float(txn.bill_amount))
    deducted_amount = abs(float(txn.tds_deducted_amount))
    if deducted_amount <= invoice_amount:
        return None  # within bounds — fine

    return TDSIssue(
        category="Excess TDS Deducted — Exceeds Invoice Amount",
        message=(
            f"TDS deducted (₹{deducted_amount:,.2f}) exceeds the "
            f"full invoice/bill amount (₹{invoice_amount:,.2f}). This is "
            f"not structurally possible and indicates a data or entry error."
        ),
        severity="high",
    )


def check_wrong_section_by_hsn(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: Excess/Short TDS Deducted (wrong section applied)

    RULE STATED BY MAHINDRA (from example remarks): HSN/SAC code
    starting with '9' indicates Services (194J applies), otherwise
    Goods (194Q applies).

    ⚠️ UNRESOLVED CONTRADICTION: One of Mahindra's own examples
    (HSN 995479, doc 2510817059) labels 194Q as correct and 194J as
    wrong for an HSN code that starts with 9 — which contradicts this
    stated rule. Flagged back to Mahindra for clarification. Until
    confirmed, this check may produce incorrect results for HSN codes
    starting with 9 specifically.
    """
    if not txn.hsn_sac_code or not txn.tds_deducted_section:
        return None

    hsn = txn.hsn_sac_code.strip()
    deducted_section = txn.tds_deducted_section.strip().upper()

    is_service = hsn.startswith("9")
    correct_section = "194J" if is_service else "194Q"

    if deducted_section not in ("194J", "194Q"):
        return None

    if deducted_section != correct_section:
        return TDSIssue(
            category="Wrong Section Applied",
            message=(
                f"HSN/SAC code {hsn} indicates "
                f"{'Services' if is_service else 'Goods'} "
                f"(should be Section {correct_section}), "
                f"but Section {deducted_section} was applied instead. "
                f"[Rule unconfirmed for HSN starting with 9 — see docstring]"
            ),
            severity="high",
        )

    return None


def check_wrong_section_by_expected_section(txn: Transaction) -> Optional[TDSIssue]:
    """Validate explicit SAP section code against decoded/applicable section."""
    expected_section = _section_key(txn.tds_applicable_section)
    actual_section = _actual_section(txn)
    if not expected_section or not actual_section or actual_section == expected_section:
        return None

    return TDSIssue(
        category="Wrong Section Applied",
        message=(
            f"Expected section {expected_section} based on SAP section description "
            f"'{txn.tds_raw_section or '—'}', but {actual_section} was applied."
        ),
        severity="high",
        expected_section=expected_section,
    )


def check_wrong_section_by_gl(txn: Transaction) -> Optional[TDSIssue]:
    """Validate SAP's applied section against the GL-derived expected section."""
    expected_section = _section_key(txn.expected_tds_section)
    if not expected_section or txn.gl_tds_applicability == "not_applicable":
        return None

    actual_section = _actual_section(txn)
    if not actual_section:
        return None
    if actual_section == expected_section:
        return None

    return TDSIssue(
        category="Wrong Section Applied",
        message=(
            f"GL {txn.gl_account or '—'} ({txn.gl_description or 'no description'}) "
            f"maps to section {expected_section}, but {actual_section} was applied. "
            f"{txn.gl_rule_reason or 'Review GL-to-TDS mapping.'}"
        ),
        severity="high",
        expected_section=expected_section,
    )


def check_wrong_section_by_payment_type(txn: Transaction) -> Optional[TDSIssue]:
    """General section validation from explicit or inferred payment type."""
    if not txn.transaction_kind:
        return None

    payment_type = txn.transaction_kind.strip().lower().replace(" ", "_").replace("-", "_")
    expected_section = PAYMENT_TYPE_TO_SECTION.get(payment_type)
    if not expected_section:
        return None

    actual_section = _actual_section(txn)
    if actual_section == expected_section:
        return None

    actual_label = actual_section or "section not recognised"
    return TDSIssue(
        category="Wrong Section Applied",
        message=(
            f"Payment type '{txn.transaction_kind}' requires section "
            f"{expected_section}, but {actual_label} was applied."
        ),
        severity="high",
        expected_section=expected_section,
    )


def ldc_decides_transaction(txn: Transaction) -> bool:
    """
    True when an LDC certificate covers this row's posting date and its
    expected TDS can be worked out. The LDC check then runs first and its
    result decides the row; no other transaction or batch check applies.
    """
    if txn.ldc_exemption_percent is None and txn.ldc_approved_rate is None:
        return False
    if txn.ldc_exempt_from and txn.posting_date < txn.ldc_exempt_from:
        return False
    if txn.ldc_exempt_to and txn.posting_date > txn.ldc_exempt_to:
        return False
    if txn.basic_amount is None:
        return False
    if txn.ldc_approved_rate is not None or txn.ldc_exemption_percent >= 100:
        return True
    # Partial exemption with no TDS at all: wrong whatever the normal rate,
    # so the LDC check decides it even when that rate is not known.
    if _ldc_partial_without_tds(txn):
        return True
    # Partial exemption needs the normal statutory rate to compute the LDC rate.
    return _get_statutory_rate(txn) is not None


def _ldc_partial_without_tds(txn: Transaction) -> bool:
    """A partial-exemption certificate (e.g. 70%), a base, and no TDS deducted.

    Only a 100% certificate allows nil TDS; a partial one still needs TDS at
    the reduced rate. Caller has already checked the certificate covers the
    posting date.
    """
    return (
        txn.ldc_approved_rate is None
        and txn.ldc_exemption_percent is not None
        and txn.ldc_exemption_percent < 100
        and bool(txn.basic_amount)
        and not txn.tds_deducted_amount
    )


def _ldc_rate(txn: Transaction) -> tuple[float, str]:
    """Certified TDS rate for an LDC row, with a short description of it."""
    if txn.ldc_approved_rate is not None:
        return txn.ldc_approved_rate, f"approved LDC rate {txn.ldc_approved_rate}%"
    applicable_rate = _get_statutory_rate(txn) or 0.0
    return (
        # Rounded: 10 x (1 - 70/100) is 3.0000000000000004 in floating point.
        round(applicable_rate * (1 - txn.ldc_exemption_percent / 100), 4),
        f"{txn.ldc_exemption_percent}% exemption",
    )


def check_lower_deduction_cert(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: TDS Deducted as per LDC
    Ported from POC validate_lower_deduction_cert. Form 197 (LDC) allows
    a certified lower/nil rate. Also checks certificate validity window
    (Exempt From / Exempt To) — confirmed available via SAP Business
    Partner Withholding Tax screen.
    """
    if txn.ldc_exemption_percent is None and txn.ldc_approved_rate is None:
        return None  # no LDC on this vendor — skip, other checks apply

    def normal_tds_is_satisfied(statutory_rate: Optional[float]) -> bool:
        if statutory_rate is None or txn.basic_amount is None or txn.tds_deducted_amount is None:
            return False
        return _tds_amount_matches(txn.basic_amount * (statutory_rate / 100), txn.tds_deducted_amount)

    # Check certificate is valid on the posting date
    if txn.ldc_exempt_from and txn.posting_date < txn.ldc_exempt_from:
        statutory_rate = _get_statutory_rate(txn)
        if normal_tds_is_satisfied(statutory_rate):
            return None
        return None

    if txn.ldc_exempt_to and txn.posting_date > txn.ldc_exempt_to:
        statutory_rate = _get_statutory_rate(txn)
        if normal_tds_is_satisfied(statutory_rate):
            return None
        return None

    if txn.basic_amount is None:
        return None  # certificate validity can be checked above; amount cannot
    applicable_rate = _get_statutory_rate(txn)
    if _ldc_partial_without_tds(txn) and not applicable_rate:
        # The normal rate is not known (no TDS section, or SAP gives 0%), so
        # the reduced rate cannot be worked out, but a partial certificate
        # never allows nil TDS: not "correctly applied" (70% of 0% = 0%).
        return TDSIssue(
            category="TDS Not Deducted as per LDC",
            message=(
                f"LDC certificate {txn.ldc_exemption_number} gives only "
                f"{txn.ldc_exemption_percent:g}% exemption, so TDS at "
                f"{100 - txn.ldc_exemption_percent:g}% of the normal rate was due, "
                "but no TDS was deducted. Only a 100% certificate allows nil TDS. "
                "The normal rate is not known for this line (no TDS section), "
                "so the expected amount cannot be worked out."
            ),
            severity="high",
        )
    if applicable_rate is None and txn.ldc_approved_rate is None and txn.ldc_exemption_percent < 100:
        # A partial exemption reduces the normal rate, so without that rate
        # (no section, 194I without the rent nature, a section with no fixed
        # rate) the certified rate is unknown. It is not 0%: the other checks
        # handle the row instead of an LDC mismatch against a made-up 0%.
        return None
    cert_rate, rate_text = _ldc_rate(txn)
    # SAP posts base and TDS with independent signs (e.g. base on the credit
    # side, TDS positive), so compare magnitudes only.
    expected_tds = abs(txn.basic_amount * (cert_rate / 100))
    actual_tds = abs(txn.tds_deducted_amount or 0.0)
    actual_rate = (actual_tds / abs(txn.basic_amount)) * 100 if txn.basic_amount else 0.0

    if not _tds_amount_matches(expected_tds, actual_tds):
        statutory_rate_text = (
            f" Normal statutory rate is {applicable_rate}%;"
            if txn.ldc_approved_rate is None and applicable_rate is not None
            else ""
        )
        return TDSIssue(
            category="TDS Not Deducted as per LDC",
            message=(
                f"LDC certificate {txn.ldc_exemption_number} is applicable for this PAN/section/date "
                f"and allows {rate_text}.{statutory_rate_text} expected effective rate is "
                f"{cert_rate:.2f}%, so expected TDS is ~₹{expected_tds:.2f}. "
                f"Actual TDS deducted is ₹{actual_tds:.2f} "
                f"(implied rate {actual_rate:.2f}%), hence the LDC amount is mismatched."
            ),
            severity="high",
            expected_rate=cert_rate,
        )

    return TDSIssue(
        category="TDS Deducted as per LDC",
        message=f"Correctly applied LDC certificate {txn.ldc_exemption_number} ({rate_text}).",
        severity="low",
        expected_rate=cert_rate,
    )



def check_timing(txn: Transaction) -> Optional[TDSIssue]:
    """
    Categories: 100% TDS on Advance / Partial TDS on Advance (missed cases)
    Ported from POC validate_timing. TDS must be deducted at credit or
    payment, whichever is earlier. Checks two scenarios: advance payments
    (TDS due at payment time) and year-end provision entries (TDS due
    at credit time).
    """
    applicable_rate = _get_applicable_rate(txn)
    if applicable_rate is None:
        return None  # can't determine applicability — skip

    deducted = txn.tds_deducted_amount or 0.0
    # What the "Amount Zero" check would have said; run_all_checks stops after
    # this check, so the amounts are given here instead.
    amount_text = ""
    if txn.basic_amount:
        expected_amount = abs(txn.basic_amount) * applicable_rate / 100
        amount_text = (
            f" At {applicable_rate}% on a base of ₹{abs(txn.basic_amount):,.2f}, "
            f"₹{expected_amount:,.2f} should have been deducted, but ₹0.00 was."
        )

    if txn.is_advance_payment and deducted == 0 and not _is_advance_clearing_adjustment(txn):
        return TDSIssue(
            category="TDS Not Deducted — Advance Payment",
            message=(
                "TDS not deducted on advance payment. TDS is due at the time of payment "
                f"(whichever is earlier: credit or payment).{amount_text}"
            ),
            severity="high",
            expected_rate=applicable_rate,
        )

    if txn.is_provision_entry and deducted == 0:
        return TDSIssue(
            category="TDS Not Deducted — Provision Entry",
            message=(
                "TDS not deducted on year-end provision entry. TDS is due at the time of credit "
                f"to the payee's account.{amount_text}"
            ),
            severity="high",
            expected_rate=applicable_rate,
        )

    return None


def _is_advance_clearing_adjustment(txn: Transaction) -> bool:
    """Advance adjustment line inside a clearing document, not a fresh advance payment."""
    doc_no = str(txn.doc_number or "").strip()
    clearing_doc = str(txn.clearing_document or "").strip()
    reference_doc = str(txn.invoice_reference_document or "").strip()
    doc_type = str(txn.doc_type or "").strip().upper()
    return bool(
        txn.is_advance_payment
        and doc_type == "KZ"
        and doc_no
        and clearing_doc
        and doc_no == clearing_doc
        and reference_doc
        and reference_doc != doc_no
    )


def check_206ab_non_filer(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: Short TDS Deducted (non-filer case)
    Ported from POC validate_206ab. If vendor is a non-filer (hasn't
    filed ITR for preceding 2 years), TDS must be at the higher of
    2x the section rate or 5%.

    This function only runs when PAN IS present and valid — it is a
    later override in the chain, so check_pan_validity() already
    returns first (and never falls through to here) whenever PAN is
    missing/invalid. To make sure a non-filer vendor with a missing
    PAN still gets the correct (higher) rate, check_pan_validity()
    itself now also computes the 206AB rate in that case and applies
    whichever of 206AA/206AB is higher — see its docstring.
    """
    if not txn.is_non_filer:
        return None

    section_rate = _get_applicable_rate(txn)
    if section_rate is None:
        return None

    # rate value in YAML is descriptive text, so use POC's confirmed 5% floor
    required_rate = max(section_rate * 2, 5.0)

    deducted = txn.tds_deducted_rate or 0.0

    if deducted < required_rate:
        return TDSIssue(
            category="Short TDS Deducted — Non-Filer (206AB)",
            message=f"Vendor is a non-filer (Section 206AB) — TDS must be {required_rate}% (higher of 2x section rate or 5%), but only {deducted}% was deducted.",
            severity="high",
        )

    return None


def check_form_15g_15h(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: TDS Not Applicable (Form 15G/15H exemption)
    Ported from POC validate_form_15g_15h. If a valid Form 15G/15H is
    on file, TDS should be nil — deducting TDS anyway is the error.
    """
    if not txn.has_form_15g_15h:
        return None

    deducted = txn.tds_deducted_amount or 0.0

    if deducted > 0:
        return TDSIssue(
            category="TDS Not Applicable — Violation (Form 15G/15H)",
            message=f"Form 15G/15H is on file — TDS deduction is not required, but ₹{deducted} was deducted anyway.",
            severity="medium",
        )

    return TDSIssue(
        category="TDS Not Applicable",
        message="Correctly not applicable — valid Form 15G/15H on file.",
        severity="low",
    )


def is_transporter_exempt(txn: Transaction) -> bool:
    """
    Returns True when the 194C transporter exemption applies.
    Conditions: section is 194C AND vendor is a registered transporter
    AND PAN is available. If PAN is missing, 206AA (20%) governs
    regardless — handled by check_pan_validity separately.
    """
    return (
        txn.tds_deducted_section == "194C"
        and bool(txn.is_transporter)
        and _is_valid_pan_format(txn.vendor_pan)
    )


def check_transporter_exemption(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: TDS Not Applicable (Transporter Exemption, 194C)
    """
    if not is_transporter_exempt(txn):
        return None

    deducted = txn.tds_deducted_amount or 0.0

    if deducted > 0:
        return TDSIssue(
            category="TDS Not Applicable — Violation (Transporter Exemption)",
            message=f"Vendor is a registered transporter with valid PAN — Section 194C exemption applies, but ₹{deducted} TDS was deducted anyway.",
            severity="medium",
        )

    return TDSIssue(
        category="TDS Not Applicable",
        message="Correctly not applicable — registered transporter exemption (194C) with valid PAN.",
        severity="low",
    )



def check_residential_status(txn: Transaction) -> Optional[TDSIssue]:
    """
    Category: Wrong Section Applied (Residential Status mismatch)
    Ported from POC validate_residential_status. Non-resident vendors
    must be processed under Section 195 (or 196A-D). Resident vendors
    must NOT be processed under non-resident sections.
    """
    if not txn.residential_status or not txn.tds_deducted_section:
        return None

    res_norm = (
        txn.residential_status.lower()
        .replace("-", "").replace("_", "").replace(" ", "")
    )
    section = txn.tds_deducted_section.strip().upper()

    if res_norm == "nonresident" and section not in NON_RESIDENT_SECTIONS:
        return TDSIssue(
            category="Wrong Section Applied — Non-Resident",
            message=f"Vendor is a non-resident — Section 195 (or applicable 196x) should apply, but Section {section} was used.",
            severity="high",
        )

    if res_norm == "resident" and section in NON_RESIDENT_SECTIONS:
        return TDSIssue(
            category="Wrong Section Applied — Resident",
            message=f"Vendor is a resident — Section {section} applies to non-residents only.",
            severity="high",
        )

    return None



def _blank_or_zero_amount(value) -> bool:
    if value is None:
        return True
    if isinstance(value, str) and not value.strip():
        return True
    try:
        return float(value) == 0.0
    except (TypeError, ValueError):
        return False


def _blank_or_zero_section(value) -> bool:
    text = str(value or "").strip()
    if not text or text in {"-", "—"}:
        return True
    try:
        return float(text) == 0.0
    except ValueError:
        return False


def _has_tds_section_signal(txn: Transaction) -> bool:
    return not all(_blank_or_zero_section(value) for value in (
        txn.tds_raw_section,
        txn.tds_deducted_section,
        txn.tds_legacy_section,
        txn.tds_new_section,
        txn.tds_applicable_section,
    ))


def _is_supporting_adjustment_without_tds(txn: Transaction) -> bool:
    """Skip configured supporting rows only when TDS section and amount are absent."""
    doc_type = (txn.doc_type or "").strip().upper()
    if doc_type in ALWAYS_VALIDATE_DOC_TYPES:
        return False
    return (
        doc_type in NON_TDS_DEDUCTION_DOC_TYPES
        and not _has_tds_section_signal(txn)
        and _blank_or_zero_amount(txn.tds_deducted_amount)
    )


def check_missing_tds_section(txn: Transaction) -> Optional[TDSIssue]:
    """TDS amount is present, but section is blank, so the deduction cannot be validated."""
    has_tds_amount = abs(txn.tds_deducted_amount or 0.0) > 0
    has_section = bool(
        (txn.tds_deducted_section or "").strip()
        or (txn.tds_legacy_section or "").strip()
        or (txn.tds_new_section or "").strip()
        or (txn.tds_applicable_section or "").strip()
        or (txn.expected_tds_section or "").strip()
    )
    if not has_tds_amount or has_section:
        return None

    return TDSIssue(
        category="TDS Section Missing",
        message=(
            f"TDS amount ₹{abs(txn.tds_deducted_amount or 0.0):,.2f} was deducted, "
            "but no TDS section is available on this row. Add/confirm the section "
            "before validating rate and amount."
        ),
        severity="medium",
    )


def _is_payment_without_advance_obligation(txn: Transaction) -> bool:
    """Plain payment rows (KZ, P1, CP, ...) support clearing; TDS-bearing ones still get validated."""
    doc_type = (txn.doc_type or "").strip().upper()
    has_tds_signal = bool(txn.tds_deducted_section or txn.tds_deducted_rate or txn.tds_deducted_amount)
    return doc_type in PAYMENT_DOC_TYPES and not txn.is_advance_payment and not has_tds_signal


def run_all_checks(txn: Transaction) -> list[TDSIssue]:
    """
    Runs transaction-level TDS checks in priority order.

    The order matters. Some rules are override rules and must stop
    standard validation to avoid duplicate/noisy issues.
    """
    issues = []

    if _is_supporting_adjustment_without_tds(txn):
        return issues
    if _is_advance_clearing_adjustment(txn):
        return issues

    # 0. LDC first: a certificate covering this posting date decides the row
    # (correctly applied or mismatch), so the other checks are not run.
    if ldc_decides_transaction(txn):
        ldc_issue = check_lower_deduction_cert(txn)
        if ldc_issue is not None:
            issues.append(ldc_issue)
            return issues

    missing_section_issue = check_missing_tds_section(txn)
    if missing_section_issue is not None:
        issues.append(missing_section_issue)
        return issues

    # 1. Applicability override.
    gl_issue = check_tds_not_applicable(txn)
    if gl_issue is not None:
        issues.append(gl_issue)
        return issues

    # 2. PAN/206AA override.
    pan_issue = check_pan_validity(txn)
    if pan_issue is not None:
        issues.append(pan_issue)
        return issues

    # 3. Form 15G/15H nil deduction override.
    form_issue = check_form_15g_15h(txn)
    if form_issue is not None:
        issues.append(form_issue)
        return issues

    # 4. Transporter exemption override.
    transporter_issue = check_transporter_exemption(txn)
    if transporter_issue is not None:
        issues.append(transporter_issue)
        return issues

    # 5. Section/nature checks must pass before a lower-rate certificate
    # can be applied. An LDC does not correct a wrong statutory section.
    wrong_expected_section_issue = check_wrong_section_by_expected_section(txn)
    if wrong_expected_section_issue is not None:
        issues.append(wrong_expected_section_issue)
        return issues

    wrong_gl_section_issue = check_wrong_section_by_gl(txn)
    if wrong_gl_section_issue is not None:
        issues.append(wrong_gl_section_issue)
        return issues

    wrong_payment_section_issue = check_wrong_section_by_payment_type(txn)
    if wrong_payment_section_issue is not None:
        issues.append(wrong_payment_section_issue)
        return issues

    residential_issue = check_residential_status(txn)
    if residential_issue is not None:
        issues.append(residential_issue)
        return issues

    hsn_section_issue = check_wrong_section_by_hsn(txn)
    if hsn_section_issue is not None:
        issues.append(hsn_section_issue)
        return issues

    # 6. Form 197/LDC override.
    ldc_issue = check_lower_deduction_cert(txn)
    if ldc_issue is not None:
        issues.append(ldc_issue)
        return issues

    # 7. Non-filer higher-rate override.
    non_filer_issue = check_206ab_non_filer(txn)
    if non_filer_issue is not None:
        issues.append(non_filer_issue)
        return issues

    # 8. Timing: an advance / provision with nothing deducted is reported once,
    # as such. The amount checks below would report the same missed deduction
    # again ("TDS Not Deducted — Amount Zero").
    timing_issue = check_timing(txn)
    if timing_issue is not None:
        issues.append(timing_issue)
        return issues

    # 9. Normal transaction checks.
    normal_checks = [
        check_short_excess_tds,
        check_amount_consistency,
        check_excess_tds_exceeds_invoice,
    ]

    for check_fn in normal_checks:
        result = check_fn(txn)
        if result is not None:
            issues.append(result)

    return issues



def _money(value: float | None) -> float:
    return round(float(value or 0.0), 2)


def _txn_base(txn: Transaction) -> float:
    return abs(float(txn.basic_amount if txn.basic_amount is not None else txn.bill_amount or 0.0))


def _advance_chain_base(advance: Transaction, rate: float) -> tuple[float, bool]:
    """(base, worked_out) for one advance in an advance/invoice chain.

    SAP can send an advance row with its withholding base blank, which is read
    as 0. Taken as 0, the advance's TDS (rightly deducted) would be counted as
    excess. So when the base is blank but the advance carries TDS, the base is
    worked back from that TDS at the rate (worked_out=True): the advance's own
    TDS is taken as given, and the chain check still checks the invoice.
    """
    base = _txn_base(advance)
    tds = abs(float(advance.tds_deducted_amount or 0.0))
    if base == 0 and tds > 0 and rate:
        return tds * 100 / rate, True
    return base, False


def _advance_invoice_direct_match(advance: Transaction, invoice: Transaction) -> bool:
    if not advance.invoice_reference_document:
        return False
    if str(advance.invoice_reference_document).strip().lstrip("0") != str(invoice.doc_number or "").strip().lstrip("0"):
        return False
    if advance.invoice_reference_fiscal_year and invoice.fiscal_year:
        return str(advance.invoice_reference_fiscal_year).strip() == str(invoice.fiscal_year).strip()
    return True


def _advance_invoice_clearing_match(advance: Transaction, invoice: Transaction) -> bool:
    if not advance.clearing_document or not invoice.clearing_document:
        return False
    if str(advance.clearing_document).strip() != str(invoice.clearing_document).strip():
        return False
    if advance.clearing_fiscal_year and invoice.clearing_fiscal_year:
        return str(advance.clearing_fiscal_year).strip() == str(invoice.clearing_fiscal_year).strip()
    return True


def _advance_invoice_assignment_match(advance: Transaction, invoice: Transaction) -> bool:
    advance_assignment = _normalised_doc_key(advance.assignment_number)
    invoice_assignment = _normalised_doc_key(invoice.assignment_number)
    invoice_doc = _normalised_doc_key(invoice.doc_number)
    if not advance_assignment:
        return False
    return advance_assignment in {invoice_assignment, invoice_doc}


def _same_vendor_company(advance: Transaction, invoice: Transaction) -> bool:
    if (advance.company_code or "").strip() != (invoice.company_code or "").strip():
        return False
    if advance.vendor_pan and invoice.vendor_pan:
        return advance.vendor_pan.strip().upper() == invoice.vendor_pan.strip().upper()
    return (advance.vendor_code or "").strip() == (invoice.vendor_code or "").strip()


def _normalised_doc_key(value: str | None) -> str:
    return str(value or "").strip().lstrip("0")


def _vendor_match_key(txn: Transaction) -> str:
    if txn.vendor_pan:
        return f"PAN:{txn.vendor_pan.strip().upper()}"
    return f"VENDOR:{(txn.vendor_code or '').strip()}"


def link_advances_to_invoices(transactions: list[Transaction]) -> list[tuple[Transaction, list[Transaction]]]:
    """Pair each vendor invoice (RE, KR, F1, LQ, ...) with the advance payments made against it.

    Link order: REBZG/REBZJ/REBZZ first, then Assignment_Number/ZUONR.
    Invoices without a linked advance are left out.
    """
    links: list[tuple[Transaction, list[Transaction]]] = []
    advances = [txn for txn in transactions if txn.is_advance_payment and not _is_advance_clearing_adjustment(txn)]
    invoices = [
        txn for txn in transactions
        if not txn.is_advance_payment and (txn.doc_type or "").strip().upper() in INVOICE_DOC_TYPES
    ]
    direct_index: dict[tuple[str, str, str], list[Transaction]] = defaultdict(list)
    assignment_index: dict[tuple[str, str, str], list[Transaction]] = defaultdict(list)

    for advance in advances:
        company = (advance.company_code or "").strip()
        vendor = _vendor_match_key(advance)
        reference_doc = _normalised_doc_key(advance.invoice_reference_document)
        if reference_doc:
            direct_index[(company, vendor, reference_doc)].append(advance)
        assignment = _normalised_doc_key(advance.assignment_number)
        if assignment:
            assignment_index[(company, vendor, assignment)].append(advance)

    for invoice in invoices:
        company = (invoice.company_code or "").strip()
        vendor = _vendor_match_key(invoice)
        candidates: list[Transaction] = []
        invoice_doc = _normalised_doc_key(invoice.doc_number)
        if invoice_doc:
            candidates.extend(direct_index.get((company, vendor, invoice_doc), []))
        assignment = _normalised_doc_key(invoice.assignment_number)
        if assignment:
            candidates.extend(assignment_index.get((company, vendor, assignment), []))
        if invoice_doc:
            candidates.extend(assignment_index.get((company, vendor, invoice_doc), []))

        seen: set[int] = set()
        linked_advances = []
        for advance in candidates:
            if id(advance) in seen:
                continue
            seen.add(id(advance))
            if _same_vendor_company(advance, invoice) and (
                _advance_invoice_direct_match(advance, invoice)
                or _advance_invoice_assignment_match(advance, invoice)
            ):
                linked_advances.append(advance)
        if linked_advances:
            links.append((invoice, linked_advances))
    return links


def check_ldc_advance_chain(invoice: Transaction, advances: list[Transaction]) -> TDSIssue:
    """
    LDC check for an LDC-covered invoice that has advances against it.
    TDS deducted on the advance counts towards the invoice, so the chain is
    judged as a whole: each piece at its own rate (LDC rate when a certificate
    covers that piece's posting date, else the normal rate), summed, against
    advance TDS + invoice TDS. SAP rounds each row up to the rupee, so the
    tolerance is ₹1 per row in the chain.
    """
    expected_total = 0.0
    base_worked_out = False
    for txn in [*advances, invoice]:
        rate = _ldc_rate(txn)[0] if ldc_decides_transaction(txn) else (_get_applicable_rate(txn) or 0.0)
        if txn is invoice:
            base = _txn_base(txn)
        else:
            base, worked_out = _advance_chain_base(txn, rate)
            base_worked_out = base_worked_out or worked_out
        expected_total += base * rate / 100
    actual_advance = sum(abs(advance.tds_deducted_amount or 0.0) for advance in advances)
    actual_invoice = abs(invoice.tds_deducted_amount or 0.0)
    actual_total = actual_advance + actual_invoice
    advance_docs = ", ".join(sorted({str(advance.doc_number) for advance in advances if advance.doc_number}))
    cert_rate, rate_text = _ldc_rate(invoice)

    if abs(actual_total - expected_total) > TDS_AMOUNT_ROUNDING_TOLERANCE * (len(advances) + 1):
        return TDSIssue(
            category="TDS Not Deducted as per LDC",
            message=(
                f"LDC certificate {invoice.ldc_exemption_number} ({rate_text}) covers this invoice, "
                f"which has advance payment(s) {advance_docs or '—'} against it. Expected TDS across "
                f"advance + invoice is ~₹{expected_total:,.2f}, but ₹{actual_total:,.2f} was deducted "
                f"(advance ₹{actual_advance:,.2f} + invoice ₹{actual_invoice:,.2f}), "
                "hence the LDC amount is mismatched."
                + (" Advance base worked out from its TDS, as SAP sent no base amount on the advance."
                   if base_worked_out else "")
            ),
            severity="high",
            expected_rate=cert_rate,
        )
    return TDSIssue(
        category="TDS Deducted as per LDC",
        message=(
            f"Correctly applied LDC certificate {invoice.ldc_exemption_number} ({rate_text}) "
            f"across advance {advance_docs or '—'} + invoice."
        ),
        severity="low",
        expected_rate=cert_rate,
    )


def check_advance_payment_lifecycle(transactions: list[Transaction]) -> list[tuple[Transaction, TDSIssue]]:
    """Validate full/partial vendor advances against linked invoice balances.

    Link order: REBZG/REBZJ/REBZZ first, then Assignment_Number/ZUONR.
    Clearing documents can include ordinary invoice/payment lines, so they
    are used for ledger grouping only, not for raising advance lifecycle issues.
    For partial advances, required TDS is checked in two pieces:
      1. advance amount at payment time
      2. remaining invoice base at invoice time
    SAP rounds each row up to the rupee, so the tolerance is ₹1 per row in the chain.
    """
    issues: list[tuple[Transaction, TDSIssue]] = []
    for invoice, linked_advances in link_advances_to_invoices(transactions):
        if ldc_decides_transaction(invoice):
            continue  # LDC-covered chains are checked by check_ldc_advance_chain

        section_rate = _get_applicable_rate(invoice)
        if section_rate is None:
            section_rate = _get_applicable_rate(linked_advances[0])
        if section_rate is None:
            continue

        invoice_base = _txn_base(invoice)
        advance_bases = [_advance_chain_base(advance, section_rate) for advance in linked_advances]
        advance_base = sum(base for base, _ in advance_bases)
        base_note = (
            " (advance base worked out from its TDS, as SAP sent no base amount on the advance)"
            if any(worked_out for _, worked_out in advance_bases) else ""
        )
        total_chain_base = advance_base + invoice_base
        expected_advance_tds = _money(advance_base * section_rate / 100)
        expected_invoice_tds = _money(invoice_base * section_rate / 100)
        actual_advance_tds = _money(sum(abs(advance.tds_deducted_amount or 0.0) for advance in linked_advances))
        actual_invoice_tds = _money(abs(invoice.tds_deducted_amount or 0.0))
        actual_total_tds = _money(actual_advance_tds + actual_invoice_tds)
        expected_total_tds = _money(total_chain_base * section_rate / 100)
        advance_docs = ", ".join(sorted({str(advance.doc_number) for advance in linked_advances if advance.doc_number}))
        # SAP rounds each row's TDS up to the rupee: ₹1 per row in the chain.
        chain_tolerance = TDS_AMOUNT_ROUNDING_TOLERANCE * (len(linked_advances) + 1)

        if expected_advance_tds > 0 and actual_advance_tds == 0:
            issues.append((
                linked_advances[0],
                TDSIssue(
                    category="TDS Not Deducted — Advance Payment",
                    message=(
                        f"Advance payment linked to invoice {invoice.doc_number} required TDS "
                        f"of ₹{expected_advance_tds:,.2f} on advance base ₹{advance_base:,.2f}, "
                        "but no TDS was deducted on the advance."
                    ),
                    severity="high",
                    expected_rate=section_rate,
                ),
            ))

        if actual_total_tds > expected_total_tds + chain_tolerance:
            issues.append((
                invoice,
                TDSIssue(
                    category="Excess TDS Deducted — Advance Adjusted Invoice",
                    message=(
                        f"Advance payment(s) {advance_docs or '—'} are adjusted against this invoice. "
                        f"Linked advance/invoice chain expected total TDS ₹{expected_total_tds:,.2f} "
                        f"on total base ₹{total_chain_base:,.2f} "
                        f"(advance base ₹{advance_base:,.2f} + invoice base ₹{invoice_base:,.2f}), "
                        f"but ₹{actual_total_tds:,.2f} was deducted "
                        f"(advance ₹{actual_advance_tds:,.2f} + invoice ₹{actual_invoice_tds:,.2f}).{base_note}"
                    ),
                    severity="medium",
                    expected_rate=section_rate,
                ),
            ))
        elif actual_total_tds + chain_tolerance < expected_total_tds:
            issues.append((
                invoice,
                TDSIssue(
                    category="Short TDS Deducted — Advance Adjusted Invoice",
                    message=(
                        f"Advance payment(s) {advance_docs or '—'} are adjusted against this invoice. "
                        f"Linked advance/invoice chain expected total TDS ₹{expected_total_tds:,.2f} "
                        f"on total base ₹{total_chain_base:,.2f} "
                        f"(advance base ₹{advance_base:,.2f} + invoice base ₹{invoice_base:,.2f}), "
                        f"but only ₹{actual_total_tds:,.2f} was deducted "
                        f"(advance ₹{actual_advance_tds:,.2f} + invoice ₹{actual_invoice_tds:,.2f}).{base_note}"
                    ),
                    severity="high",
                    expected_rate=section_rate,
                ),
            ))

    return issues

def _get_financial_year(d: date) -> str:
    """
    Indian FY runs April to March. Returns e.g. '2025-26' for any
    date between 1-Apr-2025 and 31-Mar-2026.
    """
    if d.month >= 4:
        return f"{d.year}-{str(d.year + 1)[-2:]}"
    else:
        return f"{d.year - 1}-{str(d.year)[-2:]}"


def threshold_period(section: Optional[str], posting_date: date) -> str:
    """Period a section's threshold counts over: the FY, or the month for rent.

    Rent (194I) is due once rent exceeds ₹50,000 for a month or part of a
    month (Budget 2025), so its total is kept per calendar month.
    """
    section_config = SECTIONS.get(section or "") or {}
    if section_config.get("threshold_basis") == "monthly":
        return posting_date.strftime("%m-%Y")
    return f"FY {_get_financial_year(posting_date)}"


def check_threshold_breach(transactions: list[Transaction]) -> list[tuple[Transaction, TDSIssue]]:
    """
    Categories: TDS Not Deducted / Short Deducted / TDS Not Applicable (threshold-based)
    Ported from POC validate_threshold + validate_50l_threshold.

    Groups transactions by vendor PAN + section + financial year,
    tracks cumulative payment amount, and flags two scenarios:
      a) Threshold crossed but NO TDS was deducted at all.
      b) Threshold crossed but the TDS deducted falls short of what's
         required on the full cumulative amount (partial compliance).

    Confirmed rule: once threshold is crossed, TDS applies to the
    FULL cumulative amount, not just the excess.
    """
    issues: list[tuple[Transaction, TDSIssue]] = []

    groups: dict[tuple, list[Transaction]] = defaultdict(list)
    for txn in transactions:
        section = _expected_section(txn)
        if not txn.vendor_pan or not section or not txn.posting_date:
            continue
        key = (txn.vendor_pan.upper(), section, threshold_period(section, txn.posting_date))
        groups[key].append(txn)

    for (pan, section, period), group_txns in groups.items():
        section_config = SECTIONS.get(section)
        if not section_config:
            continue

        threshold_config = section_config.get("threshold")
        if threshold_config is None:
            continue

        if isinstance(threshold_config, dict):
            aggregate_threshold = (
                threshold_config.get("aggregate_fy")
                or threshold_config.get("others")
                or threshold_config.get("bank_post_office")
            )
        else:
            aggregate_threshold = threshold_config

        if not aggregate_threshold:
            continue

        # A missing base is never treated as zero (false threshold call).
        # But ONE transaction missing its base must not blank the WHOLE
        # group — use whatever base amounts ARE known, and note if some
        # were excluded.
        known_base_txns = [t for t in group_txns if t.basic_amount is not None]
        unknown_base_count = len(group_txns) - len(known_base_txns)
        if not known_base_txns:
            continue  # no usable base at all — cannot evaluate this group

        cumulative_basic_amount = sum(t.basic_amount for t in known_base_txns)
        cumulative_tds_deducted = sum(t.tds_deducted_amount or 0.0 for t in group_txns)

        incomplete_note = (
            f" (NOTE: {unknown_base_count} of {len(group_txns)} transaction(s) had no "
            f"base amount and were excluded from this total — actual cumulative may be higher.)"
            if unknown_base_count else ""
        )

        threshold_crossed = cumulative_basic_amount >= aggregate_threshold

        if threshold_crossed:
            has_row_level_shortfall = any(
                check_short_excess_tds(t) is not None or check_amount_consistency(t) is not None
                for t in group_txns
            )
            if has_row_level_shortfall:
                continue

            # Check MAGNITUDE, not just zero-vs-nonzero. Each row at its own
            # rate: rent rows of one vendor can be 2% and 10%, and an LDC
            # covers only part of the year.
            row_rates = [_get_applicable_rate(t) for t in known_base_txns]
            if all(rate is not None for rate in row_rates):
                required_tds = sum(
                    t.basic_amount * rate / 100.0 for t, rate in zip(known_base_txns, row_rates)
                )
                tolerance = max(2.0, 2.0 * len(group_txns))  # ~₹2/txn rounding allowance
                shortfall = required_tds - cumulative_tds_deducted

                if shortfall > tolerance:
                    if cumulative_tds_deducted == 0:
                        category = "TDS Not Deducted — Threshold Crossed"
                        detail = f"but no TDS was deducted across {len(group_txns)} transaction(s)."
                    else:
                        category = "TDS Short Deducted — Threshold Crossed"
                        detail = (
                            f"requiring approx. ₹{required_tds:,.2f} TDS in total, but "
                            f"only ₹{cumulative_tds_deducted:,.2f} was deducted across "
                            f"{len(group_txns)} transaction(s)."
                        )
                    issues.append((group_txns[0], TDSIssue(
                        category=category,
                        message=(
                            f"Vendor PAN {pan}, Section {section}, {period}: cumulative "
                            f"payments ₹{cumulative_basic_amount:,.2f} crossed the threshold "
                            f"of ₹{aggregate_threshold:,.2f}, {detail}{incomplete_note}"
                        ),
                        severity="high",
                    )))
            elif cumulative_tds_deducted == 0:
                # No statutory rate available for this section (e.g. a
                # DTAA-based rate like 195) — fall back to the zero-check
                # rather than skipping the group entirely.
                issues.append((group_txns[0], TDSIssue(
                    category="TDS Not Deducted — Threshold Crossed",
                    message=(
                        f"Vendor PAN {pan}, Section {section}, {period}: cumulative "
                        f"payments ₹{cumulative_basic_amount:,.2f} crossed the threshold "
                        f"of ₹{aggregate_threshold:,.2f}, but no TDS was deducted across "
                        f"{len(group_txns)} transaction(s).{incomplete_note}"
                    ),
                    severity="high",
                )))

    return issues


# ============================================================
# CHECK 9 — Missing TDS Deduction (GL Cross-Reference)
# ============================================================

# Line text naming interest ("interest", or the common "intrest" misspelling):
# interest to a resident (e.g. on late payment to an MSME vendor) is 194A.
_INTEREST_TEXT = re.compile(r"inte?rest", re.IGNORECASE)


def _money_text(value: float) -> str:
    return f"₹{value:,.2f}"


def _missed_deduction_issue(txn: Transaction, gl: dict, vendor: Optional[dict], severity: str) -> TDSIssue:
    """Possible Missed TDS Deduction for one blank-TDS row: which section was
    likely missed, at what rate, and roughly how much TDS that is.

    Interest (by line text) -> 194A. Otherwise the section the same vendor's
    other invoices in the batch carry most often. Only when the vendor has no
    TDS anywhere does the GL's pattern stand in. SAP sends no withholding base
    for a row with no TDS, so the base is estimated: the full amount for
    interest (no GST on it), else the amount scaled by the vendor's own
    base-to-amount ratio on its invoices with TDS.
    """
    amount = abs(float(txn.bill_amount or 0.0))
    sap_base = abs(float(txn.basic_amount)) if txn.basic_amount else None
    doc = f"doc {txn.doc_number}, amount {_money_text(amount)}"
    text = " ".join(part for part in (txn.description, txn.gl_description) if part)

    def expected_text(section: str, rate: float, base: Optional[float], base_note: str) -> str:
        if not base or rate is None:
            return ""
        return f" Expected TDS under {section} at {rate}% is ≈ {_money_text(base * rate / 100)} on {base_note}."

    if _INTEREST_TEXT.search(text):
        section = "194A"
        rate = statutory_rate_for_section(section, txn)
        threshold = ((SECTIONS.get(section) or {}).get("threshold") or {}).get("others")
        base = sap_base or amount
        threshold_text = f" once interest to this vendor crosses {_money_text(threshold)} in the financial year" if threshold else ""
        return TDSIssue(
            category="Possible Missed TDS Deduction",
            message=(
                f'Line text "{txn.description or txn.gl_description}" is interest (e.g. interest on late payment '
                f"to an MSME vendor), so TDS under {section} at {rate}% applies{threshold_text}. "
                f"No TDS was deducted on this document ({doc})."
                + expected_text(section, rate, base, f"a base of {_money_text(base)} (interest carries no GST)")
                + " Deduct and file a correction, or record why none is due."
            ),
            severity=severity,
            expected_rate=rate,
            expected_section=section,
            estimated_base=None if sap_base else base,
        )

    if vendor and vendor["sections"]:
        (section, rate), _ = vendor["sections"].most_common(1)[0]
        split = ", ".join(f"{sec} at {rt}% on {count}" for (sec, rt), count in vendor["sections"].most_common(3))
        ratios = sorted(vendor["base_ratios"])
        ratio = ratios[len(ratios) // 2] if ratios else None
        base = sap_base or (amount * ratio if ratio else None)
        base_note = (
            f"a base of {_money_text(base)}" if sap_base
            else f"an estimated base of {_money_text(base)} ({ratio * 100:.1f}% of the amount, as on this vendor's invoices with TDS)"
            if base else ""
        )
        return TDSIssue(
            category="Possible Missed TDS Deduction",
            message=(
                f"{txn.vendor_name or txn.vendor_code} had TDS deducted on {vendor['with_tds']} of its "
                f"{vendor['total']} invoices in this batch ({split}), but none on this one ({doc})."
                + expected_text(section, rate, base, base_note)
                + " This may be a missed deduction, or the vendor's cumulative payments may not have "
                "crossed the threshold yet — review and correct if TDS was due."
            ),
            severity=severity,
            expected_rate=rate,
            expected_section=section,
            estimated_base=None if sap_base else base,
        )

    return TDSIssue(
        category="Possible Missed TDS Deduction",
        message=(
            f"This vendor has no TDS in this batch, but GL {txn.gl_account} "
            f"({txn.gl_description or 'no description'}) shows TDS deducted at {gl['sample_rate']}% "
            f"under {gl['sample_section']} on {gl['with_tds']} of {gl['total']} transactions, though "
            f"not on this one ({doc}). This may be a missed deduction, or the vendor's cumulative "
            f"payments may not have crossed the applicable threshold yet — recommend manual review."
        ),
        severity=severity,
        expected_rate=gl["sample_rate"],
    )


def _skips_missing_deduction_stats(txn: Transaction) -> bool:
    return _is_supporting_adjustment_without_tds(txn) or _is_payment_without_advance_obligation(txn)


def _has_tds_for_missing_deduction(txn: Transaction) -> bool:
    return bool((txn.tds_deducted_section or txn.expected_tds_section) and txn.tds_deducted_rate)


def missing_deduction_gl_stats(transactions: list[Transaction], order=None) -> dict[tuple, dict]:
    """Each (company, GL)'s TDS behaviour, as check_missing_deduction learns it.

    A run analysed in batches (services/sap_analysis_job.py) computes this over
    every batch first and passes it in, so each GL is judged on the whole
    pull. ``order`` (txn -> sortable) records where each GL's sample came
    from, so merged batches keep the sample the whole pull would pick.
    """
    gl_stats: dict[tuple, dict] = {}
    for txn in transactions:
        if _skips_missing_deduction_stats(txn) or not txn.gl_account:
            continue
        stats = gl_stats.setdefault((txn.company_code, txn.gl_account), {
            "with_tds": 0, "total": 0, "sample_section": None, "sample_rate": None, "sample_order": None,
        })
        stats["total"] += 1
        if _has_tds_for_missing_deduction(txn):
            stats["with_tds"] += 1
            if stats["sample_section"] is None:  # keep one real example for the message
                stats["sample_section"] = txn.expected_tds_section or txn.tds_deducted_section
                stats["sample_rate"] = txn.tds_deducted_rate
                stats["sample_order"] = order(txn) if order else None
    return gl_stats


def check_missing_deduction(transactions: list[Transaction], gl_stats: dict[tuple, dict] | None = None) -> list[tuple[Transaction, TDSIssue]]:
    """
    Category: Possible Missed TDS Deduction

    Batch-level check (same pattern as check_threshold_breach) — needs
    to see all transactions first, to learn each GL account's normal
    TDS behavior, before it can judge whether a blank-TDS row on that
    same GL is suspicious.

    We do not have a reliable, complete GL exclusion list yet, so account
    numbers are not used to exclude or classify transactions.
    Until Mahindra provides one, we use each GL account's own observed
    behavior within THIS batch as the reference point: if most
    transactions on a GL do have TDS deducted, a blank one on that same
    GL is worth a human's attention. If a GL never has TDS on it
    anywhere in the batch, we don't have enough evidence to say
    anything, so we deliberately stay silent rather than guess.

    Returns (transaction, issue) pairs so each flagged row is attached
    to its own real transaction — not a shared/first transaction.
    """
    results: list[tuple[Transaction, TDSIssue]] = []

    # ---- Step 1: learn each GL's and each vendor's TDS behaviour ----
    # The GL decides whether a blank-TDS row is suspicious at all (as before).
    # The vendor's own invoices decide which section and rate were missed: a
    # vendor reconciliation GL (e.g. Sundry Creditors) carries every vendor, so
    # its pattern says nothing about this vendor.
    if gl_stats is None:
        gl_stats = missing_deduction_gl_stats(transactions)
    vendor_stats: dict[tuple, dict] = defaultdict(lambda: {
        "with_tds": 0, "total": 0, "sections": Counter(), "base_ratios": []
    })

    for txn in transactions:
        if _skips_missing_deduction_stats(txn):
            continue
        has_tds = _has_tds_for_missing_deduction(txn)
        if txn.vendor_code:
            vendor = vendor_stats[(txn.company_code, txn.vendor_code)]
            vendor["total"] += 1
            if has_tds:
                vendor["with_tds"] += 1
                vendor["sections"][(txn.expected_tds_section or txn.tds_deducted_section, txn.tds_deducted_rate)] += 1
                if txn.basic_amount and txn.bill_amount:
                    vendor["base_ratios"].append(abs(txn.basic_amount) / abs(txn.bill_amount))

    # ---- Step 2: evaluate each blank-TDS transaction against its GL's stats ----
    for txn in transactions:
        if _is_supporting_adjustment_without_tds(txn) or _is_payment_without_advance_obligation(txn):
            continue
        if txn.tds_deducted_section or txn.tds_deducted_rate or abs(txn.tds_deducted_amount or 0.0) > 0:
            continue  # already has TDS data — not this check's concern
        if not_applicable_reason(txn):
            continue  # TDS not applicable (credit card, security deposit, text rules)

        if not txn.gl_account:
            continue  # can't cross-reference without a GL account

        stats = gl_stats.get((txn.company_code, txn.gl_account))
        if not stats or stats["total"] <= 1 or stats["with_tds"] == 0:
            continue  # no corroborating evidence this GL is ever TDS-relevant — stay silent

        coverage = stats["with_tds"] / stats["total"]
        severity = "medium" if coverage >= MISSING_DEDUCTION_COVERAGE_THRESHOLD else "low"
        results.append((txn, _missed_deduction_issue(
            txn, stats, vendor_stats.get((txn.company_code, txn.vendor_code)), severity,
        )))

    return results
