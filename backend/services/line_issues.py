"""One issue per SAP line.

A line can fail several rules (e.g. PAN missing and a possible missed
deduction). It is one row to review, so its issues are combined into one: the
first raised keeps its category (and so its place in every tab, chart and
report), and the others are listed in ``otherCategories`` with their texts.
Every count of issues is then a count of lines.
"""
from __future__ import annotations

from typing import Any, Iterable

from sqlalchemy import or_
from sqlalchemy.orm import Session

from db.models import TrackedIssue

_DELIMITER = "||"
_SEVERITY_RANK = {"low": 0, "medium": 1, "high": 2}
_CHUNK = 500


def pack_categories(categories: Iterable[str]) -> str | None:
    """['A', 'B'] -> '||A||B||', so one category matches with LIKE."""
    values = [str(category) for category in categories or [] if category]
    return f"{_DELIMITER}{_DELIMITER.join(values)}{_DELIMITER}" if values else None


def unpack_categories(value: str | None) -> list[str]:
    return [part for part in (value or "").split(_DELIMITER) if part]


def issue_label(issue: dict[str, Any]) -> str:
    """Every issue type on the line: 'PAN Missing | Possible Missed TDS Deduction'."""
    return " | ".join([issue.get("category") or "", *(issue.get("otherCategories") or [])])


def raised_as(types: list[str]):
    """Condition on TrackedIssue: the line has an issue of one of these types."""
    return or_(
        TrackedIssue.category.in_(types), TrackedIssue.issue_type.in_(types),
        *(TrackedIssue.other_categories.contains(f"{_DELIMITER}{value}{_DELIMITER}", autoescape=True) for value in types),
    )


def combine_issues(parts: list[dict[str, Any]], key: str | None = None) -> dict[str, Any]:
    """One issue out of a line's issues. ``key``: a saved issue that already covers them."""
    first = next((part for part in parts if part["issueKey"] == key), None) or next(
        (part for part in parts if part.get("severity") != "low"), parts[0],
    )
    others = [part for part in parts if part is not first]
    issue = {**first, "issueKey": key or first["issueKey"]}
    if not others:
        return issue
    ordered = [first, *others]
    actions = dict.fromkeys(part.get("recommendedAction") for part in ordered if part.get("recommendedAction"))
    issue.update({
        "otherCategories": list(dict.fromkeys(part["category"] for part in others if part["category"] != first["category"])),
        "severity": max((part.get("severity") or "low" for part in ordered), key=lambda value: _SEVERITY_RANK.get(value, 0)),
        "description": " | ".join(f"{part['category']}: {part.get('description') or ''}".strip() for part in ordered),
        "recommendedAction": " ".join(actions),
    })
    issue["isViolation"] = issue["severity"] != "low"
    return issue


def combine_issues_per_line(
    db: Session, issues: list[dict[str, Any]], issue_txns: list[Any],
) -> tuple[list[dict[str, Any]], list[Any]]:
    """The run's issues with each line's combined into one, in the order first raised.

    What a user (or a correction) already resolved on a line stays resolved: a
    different problem raised on it later is an issue of its own, and is not
    hidden under the resolved one.
    """
    parts_of: dict[int, list[dict[str, Any]]] = {}
    txn_of: dict[int, Any] = {}
    for issue, txn in zip(issues, issue_txns):
        parts_of.setdefault(id(txn), []).append(issue)
        txn_of[id(txn)] = txn
    resolved_on = _resolved_lines(db, parts_of, txn_of)

    combined, txns = [], []
    for txn_id, parts in parts_of.items():
        key = None
        saved = resolved_on.get(txn_id)
        if saved:
            covered = {category for _, categories in saved for category in categories}
            pending = [part for part in parts if part["category"] not in covered]
            if pending:
                parts = pending
            else:
                own = {part["issueKey"] for part in parts}
                key = next((saved_key for saved_key, _ in saved if saved_key in own), saved[0][0])
        combined.append(combine_issues(parts, key))
        txns.append(txn_of[txn_id])
    return combined, txns


def _resolved_lines(db: Session, parts_of, txn_of) -> dict[int, list[tuple[str, list[str]]]]:
    """id(txn) -> [(issue key, categories it covers)] of its saved issues resolved for good."""
    from services.issue_tracker import KEPT_RESOLUTIONS, build_issue_key, doc_identity

    columns = (
        TrackedIssue.issue_key, TrackedIssue.category, TrackedIssue.other_categories,
        TrackedIssue.company_code, TrackedIssue.fiscal_year, TrackedIssue.doc_no, TrackedIssue.line_item,
    )
    resolved = (TrackedIssue.status == "resolved", TrackedIssue.resolution_type.in_(KEPT_RESOLUTIONS))
    lines = {txn_id: doc_identity(txn) for txn_id, txn in txn_of.items()}
    saved: dict[str, Any] = {}
    # Combined issues resolved earlier: today the line may raise only one of them.
    companies = sorted({line[0] for line in lines.values()})
    for start in range(0, len(companies), _CHUNK):
        for row in db.query(*columns).filter(
            *resolved, TrackedIssue.other_categories.isnot(None),
            TrackedIssue.company_code.in_(companies[start:start + _CHUNK]),
        ):
            saved[row.issue_key] = row
    # Lines with several issues now, one of which was resolved on its own.
    keys = [part["issueKey"] for parts in parts_of.values() if len(parts) > 1 for part in parts]
    for start in range(0, len(keys), _CHUNK):
        for row in db.query(*columns).filter(*resolved, TrackedIssue.issue_key.in_(keys[start:start + _CHUNK])):
            saved[row.issue_key] = row
    if not saved:
        return {}
    by_line: dict[tuple, list[Any]] = {}
    for row in saved.values():
        by_line.setdefault((row.company_code, row.fiscal_year, row.doc_no, row.line_item), []).append(row)
    found = {}
    for txn_id, line in lines.items():
        rows = [
            # Same withholding row too: the key holds its tax type and code.
            (row.issue_key, [row.category, *unpack_categories(row.other_categories)])
            for row in by_line.get(line, []) if build_issue_key(txn_of[txn_id], row.category) == row.issue_key
        ]
        if rows:
            found[txn_id] = rows
    return found
