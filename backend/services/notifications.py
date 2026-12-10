"""In-app notifications for the navbar bell.

Created when an analysis run finishes (file upload, SAP data API pull and,
later, the nightly pull), never sent by email:

* run_summary     – how many issues the run found per company code.
* ldc_utilization – an LDC certificate reaches 80% / 90% / 100% of its limit.
* ldc_expiry      – active LDC certificates that expire within 30 days.
* pan_problems    – vendors in the run with a missing, badly formatted,
                    invalid or inoperative PAN (TDS due at the 206AA rate).

Each alert is created once (``dedupe_key``): a certificate at 90% gives one
notification, not one every night, and the PAN / expiry lists only raise a
new one when the list itself changes.

Visibility follows company-code access: admins see everything; accountants see
notifications of their own company codes; one without a company code is admin-only.
Creating notifications must never break an analysis, so the run hooks log and
swallow errors (see ``safely``).
"""

from __future__ import annotations

import hashlib
import logging
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable, Iterable

from sqlalchemy import case, func
from sqlalchemy.orm import Session

from core.dependencies import get_user_company_codes
from db.models import LDCCertificateMaster, Notification, NotificationRead, RuleRun, TrackedIssue, User
from services.pan_verification_service import is_valid_pan_format, normalise_pan

logger = logging.getLogger(__name__)

# Older notifications are no longer listed or counted as unread.
WINDOW_DAYS = 90
LIST_LIMIT = 30
EXPIRY_DAYS = 30

LDC_LEVELS = {
    "warning": ("warning", "80%"),
    "high_warning": ("warning", "90%"),
    "exhausted": ("critical", "fully"),
    "over_utilized": ("critical", "over the limit"),
}
PAN_PROBLEMS = ("MISSING", "INVALID_FORMAT", "INVALID", "INOPERATIVE")
SOURCE_LABELS = {"upload": "File upload", "sap_api": "SAP data pull", "api": "Scheduled SAP pull"}


# ---------------------------------------------------------------- helpers

def _company(value: Any) -> str | None:
    code = str(value or "").strip()
    return None if code in ("", "—") else code


def _inr(value: Any) -> str:
    """12345678.9 -> '₹1,23,45,679' (Indian digit grouping)."""
    amount = round(float(value or 0))
    sign, digits = ("-" if amount < 0 else ""), str(abs(amount))
    if len(digits) > 3:
        head, tail = digits[:-3], digits[-3:]
        groups = []
        while len(head) > 2:
            groups.insert(0, head[-2:])
            head = head[:-2]
        if head:
            groups.insert(0, head)
        digits = ",".join([*groups, tail])
    return f"{sign}₹{digits}"


def _day(value: date | datetime | None) -> str:
    return value.strftime("%d-%m-%Y") if value else ""


def _digest(items: Iterable[Any]) -> str:
    return hashlib.sha1("|".join(sorted(map(str, items))).encode("utf-8")).hexdigest()[:16]


def _add(
    db: Session, *, type: str, level: str, title: str, message: str,
    link: str | None, company_code: str | None, dedupe_key: str, run_id: int | None = None,
) -> bool:
    """Add a notification unless one with this dedupe key already exists."""
    if db.query(Notification.id).filter(Notification.dedupe_key == dedupe_key).first():
        return False
    db.add(Notification(
        type=type, level=level, title=title[:255], message=message, link=link,
        company_code=company_code, run_id=run_id, dedupe_key=dedupe_key[:200],
    ))
    return True


def safely(what: str, action: Callable[[], Any], db: Session | None = None) -> None:
    """Run a notification step; a failure is logged and never reaches the analysis.

    Called after the run's own data is committed, so rolling back only drops
    the half-made notifications and leaves the session usable.
    """
    try:
        action()
    except Exception:  # noqa: BLE001 - notifications must never fail an analysis
        logger.exception("Creating %s notifications failed", what)
        if db is not None:
            db.rollback()


def _commit(db: Session) -> None:
    try:
        db.commit()
    except Exception:
        db.rollback()
        raise


# ---------------------------------------------------------------- creating

def notify_ldc_utilization(db: Session, ldc_utilization: list[dict[str, Any]], run_id: int | None = None) -> int:
    """One notification per certificate and level (80% / 90% / fully used / over)."""
    added = 0
    for row in ldc_utilization or []:
        level_info = LDC_LEVELS.get(row.get("status"))
        if level_info is None or not row.get("limit"):
            continue
        level, reached = level_info
        cert = row["certificateNumber"]
        company = _company(row.get("companyCode"))
        vendor = row.get("vendor") or "Unknown vendor"
        pan = row.get("pan") if row.get("pan") not in (None, "—") else ""
        title = (
            f"LDC certificate {cert} is {reached} used" if row["status"] in ("warning", "high_warning")
            else f"LDC certificate {cert} is {reached} used up" if row["status"] == "exhausted"
            else f"LDC certificate {cert} is {reached}"
        )
        message = (
            f"{vendor}{f' ({pan})' if pan else ''}{f' · company {company}' if company else ''}: "
            f"{_inr(row.get('used'))} of {_inr(row['limit'])} used ({row.get('utilization') or 0}%)."
        )
        if row["status"] in ("exhausted", "over_utilized"):
            message += " Further payments need TDS at the normal rate."
        added += _add(
            db, type="ldc_utilization", level=level, title=title, message=message,
            link="/threshold-monitoring", company_code=company, run_id=run_id,
            dedupe_key=f"ldc-util:{cert}:{company or ''}:{row.get('validTo') or ''}:{row['status']}",
        )
    _commit(db)
    return added


def pan_problems(transactions: Iterable[Any]) -> dict[str | None, dict[str, str]]:
    """Vendor PANs that make TDS due at the 206AA rate, per company code.

    Keyed like the PAN Verification page: by PAN, or by vendor when the PAN
    is missing. Values: MISSING | INVALID_FORMAT | INVALID | INOPERATIVE.
    """
    found: dict[str | None, dict[str, str]] = defaultdict(dict)
    for txn in transactions:
        pan = normalise_pan(getattr(txn, "vendor_pan", None) or "")
        if pan in ("", "—"):
            vendor = getattr(txn, "vendor_code", None) or getattr(txn, "vendor_name", None)
            if not vendor:
                continue
            key, status = f"missing:{vendor}", "MISSING"
        elif not is_valid_pan_format(pan):
            key, status = pan, "INVALID_FORMAT"
        else:
            status = (getattr(txn, "vendor_pan_status", None) or "").upper()
            if status not in ("INVALID", "INOPERATIVE"):
                continue
            key = pan
        found[_company(getattr(txn, "company_code", None))][key] = status
    return dict(found)


def merge_pan_problems(into: dict[str | None, dict[str, str]], more: dict[str | None, dict[str, str]]) -> None:
    for company, problems in more.items():
        into.setdefault(company, {}).update(problems)


def notify_pan_problems(db: Session, problems: dict[str | None, dict[str, str]], run_id: int | None = None) -> int:
    """One notification per company, raised again only when its list of PANs changes."""
    added = 0
    for company, by_key in problems.items():
        if not by_key:
            continue
        counts = defaultdict(int)
        for status in by_key.values():
            counts[status] += 1
        parts = [
            f"{counts['INVALID']} invalid" if counts["INVALID"] else "",
            f"{counts['INOPERATIVE']} inoperative" if counts["INOPERATIVE"] else "",
            f"{counts['MISSING']} missing" if counts["MISSING"] else "",
            f"{counts['INVALID_FORMAT']} badly formatted" if counts["INVALID_FORMAT"] else "",
        ]
        total = len(by_key)
        added += _add(
            db, type="pan_problems", level="warning",
            title=f"{total:,} vendor PAN{' needs' if total == 1 else 's need'} attention",
            message=(
                f"{f'Company {company} · ' if company else ''}latest run: {', '.join(p for p in parts if p)}. "
                "TDS is due at the Section 206AA rate for these vendors."
            ),
            link="/pan-verification", company_code=company, run_id=run_id,
            dedupe_key=f"pan:{company or ''}:{_digest(f'{key}={status}' for key, status in by_key.items())}",
        )
    _commit(db)
    return added


def notify_ldc_expiring(db: Session, today: date | None = None) -> int:
    """Active LDC certificates expiring within EXPIRY_DAYS, one notification per company."""
    today = today or date.today()
    until = today + timedelta(days=EXPIRY_DAYS)
    rows = (
        db.query(
            LDCCertificateMaster.company_code,
            LDCCertificateMaster.certificate_number,
            LDCCertificateMaster.valid_to,
        )
        .filter(
            LDCCertificateMaster.status == "ACTIVE",
            LDCCertificateMaster.valid_to >= today,
            LDCCertificateMaster.valid_to <= until,
        )
        .distinct()
        .all()
    )
    by_company: dict[str | None, dict[str, date]] = defaultdict(dict)
    for row in rows:
        certs = by_company[_company(row.company_code)]
        certs[row.certificate_number] = min(certs.get(row.certificate_number, row.valid_to), row.valid_to)

    added = 0
    for company, certs in by_company.items():
        ordered = sorted(certs.items(), key=lambda item: (item[1], item[0]))
        first_cert, first_date = ordered[0]
        listed = ", ".join(f"{cert} ({_day(valid_to)})" for cert, valid_to in ordered[:3])
        more = f" and {len(ordered) - 3} more" if len(ordered) > 3 else ""
        count = len(ordered)
        added += _add(
            db, type="ldc_expiry", level="warning",
            title=(
                f"LDC certificate {first_cert} expires on {_day(first_date)}" if count == 1
                else f"{count} LDC certificates expire within {EXPIRY_DAYS} days"
            ),
            message=(
                f"{f'Company {company}: ' if company else ''}{listed}{more}. "
                "Ask the vendor for a renewal if TDS should stay at the lower rate."
            ),
            link="/ldc-compliance", company_code=company,
            dedupe_key=f"ldc-expiry:{company or ''}:{_digest(f'{cert}={valid_to}' for cert, valid_to in ordered)}",
        )
    _commit(db)
    return added


def notify_run_summary(db: Session, run_id: int) -> int:
    """'12,345 issues found' for each company code in the run."""
    run = db.get(RuleRun, run_id)
    if run is None:
        return 0
    found: dict[str | None, tuple[int, int]] = {
        _company(code): (0, 0) for code in (run.company_codes or "").split(",") if code
    }
    rows = (
        db.query(
            TrackedIssue.company_code,
            func.count(TrackedIssue.id),
            func.sum(case((TrackedIssue.first_seen_run_id == run_id, 1), else_=0)),
        )
        .filter(TrackedIssue.last_seen_run_id == run_id)
        .group_by(TrackedIssue.company_code)
        .all()
    )
    for company_code, issues, new in rows:
        found[_company(company_code)] = (int(issues or 0), int(new or 0))

    source = SOURCE_LABELS.get(run.source, "Analysis")
    when = _day(run.created_at) if run.created_at else _day(datetime.now(timezone.utc))
    added = 0
    for company, (issues, new) in found.items():
        title = f"{issues:,} issue{'' if issues == 1 else 's'} found" if issues else "No issues found"
        if company:
            title += f" for company {company}"
        detail = f" ({new:,} new)" if issues else ""
        added += _add(
            db, type="run_summary", level="info", title=title,
            message=f"{source} on {when}: {issues:,} issue{'' if issues == 1 else 's'} found{detail}.",
            link="/issues", company_code=company, run_id=run_id,
            dedupe_key=f"run:{run_id}:{company or ''}",
        )
    _commit(db)
    return added


def after_run(db: Session, run_id: int | None, problems: dict[str | None, dict[str, str]] | None) -> None:
    """Everything raised once a whole run has finished. Never raises."""
    if run_id is None:
        return
    safely("run summary", lambda: notify_run_summary(db, run_id), db)
    safely("PAN", lambda: notify_pan_problems(db, problems or {}, run_id), db)
    safely("LDC expiry", lambda: notify_ldc_expiring(db), db)


# ---------------------------------------------------------------- reading

def _visible(db: Session, user: User):
    since = datetime.now(timezone.utc) - timedelta(days=WINDOW_DAYS)
    query = db.query(Notification).filter(Notification.created_at >= since)
    if user.role != "admin":
        codes = get_user_company_codes(user, db)
        query = query.filter(Notification.company_code.in_(codes or [""]))
    return query


def _unread(db: Session, user: User):
    read_ids = db.query(NotificationRead.notification_id).filter(NotificationRead.user_id == user.id)
    return _visible(db, user).filter(Notification.id.notin_(read_ids))


def unread_count(db: Session, user: User) -> int:
    return _unread(db, user).count()


def list_for_user(db: Session, user: User, limit: int = LIST_LIMIT) -> dict[str, Any]:
    rows = _visible(db, user).order_by(Notification.created_at.desc(), Notification.id.desc()).limit(limit).all()
    read = {
        notification_id for (notification_id,) in db.query(NotificationRead.notification_id).filter(
            NotificationRead.user_id == user.id,
            NotificationRead.notification_id.in_([row.id for row in rows] or [0]),
        )
    }
    return {
        "items": [
            {
                "id": row.id,
                "type": row.type,
                "level": row.level,
                "title": row.title,
                "message": row.message,
                "link": row.link,
                "companyCode": row.company_code,
                "createdAt": row.created_at.isoformat() if row.created_at else None,
                "read": row.id in read,
            }
            for row in rows
        ],
        "unreadCount": unread_count(db, user),
    }


def mark_read(db: Session, user: User, notification_ids: Iterable[int]) -> int:
    """Mark these notifications read (only ones the user can see)."""
    ids = [row.id for row in _unread(db, user).filter(Notification.id.in_(list(notification_ids) or [0]))]
    for notification_id in ids:
        db.add(NotificationRead(notification_id=notification_id, user_id=user.id))
    db.commit()
    return len(ids)


def mark_all_read(db: Session, user: User) -> int:
    ids = [row.id for row in _unread(db, user).with_entities(Notification.id)]
    for notification_id in ids:
        db.add(NotificationRead(notification_id=notification_id, user_id=user.id))
    db.commit()
    return len(ids)
