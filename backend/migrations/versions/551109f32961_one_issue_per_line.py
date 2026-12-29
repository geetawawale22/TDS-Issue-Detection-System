"""One issue per SAP line: combine the saved issues of a line that raised several

Adds tracked_issues.other_categories. Issues of the same line (and the same
withholding row) with the same status and resolution become one: the first
raised is kept with the others' types and texts added, and the others' rows go.
Lines in a different state per issue, or with a further issue already in the
correction register, are left as they are. The saved report rows and the rows
of the latest analyses are updated to match.

Revision ID: 551109f32961
Revises: e1defd2b1a29
Create Date: 2026-12-29
"""
import hashlib
import json
from collections import defaultdict
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "551109f32961"
down_revision: Union[str, Sequence[str], None] = "e1defd2b1a29"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_CHUNK = 200


def upgrade() -> None:
    op.add_column("tracked_issues", sa.Column("other_categories", sa.Text(), nullable=True))
    if not op.get_context().as_sql:
        _combine(op.get_bind())


def downgrade() -> None:
    op.drop_column("tracked_issues", "other_categories")


def _combine(db) -> None:
    from services.line_issues import combine_issues, issue_label, pack_categories

    meta = sa.MetaData()
    tables = {
        name: sa.Table(name, meta, autoload_with=db)
        for name in ("tracked_issues", "ledger_lines", "report_lines", "upload_rows", "correction_groups", "stored_totals_state")
    }
    issues, ledger, report_lines = tables["tracked_issues"], tables["ledger_lines"], tables["report_lines"]
    upload, groups, state = tables["upload_rows"], tables["correction_groups"], tables["stored_totals_state"]

    def line_of(table):
        return (table.c.company_code, table.c.fiscal_year, table.c.doc_no, table.c.line_item)

    lines = [tuple(row) for row in db.execute(
        sa.select(*line_of(issues)).group_by(*line_of(issues)).having(sa.func.count() > 1)
    )]
    # Named so the (run_id, doc_no) index is used: there is none on the document alone.
    runs = [run_id for (run_id,) in db.execute(sa.select(upload.c.run_id).distinct())]
    companies = set()
    for start in range(0, len(lines), _CHUNK):
        chunk = lines[start:start + _CHUNK]
        saved_lines = defaultdict(list)
        for row in db.execute(sa.select(
            ledger.c.id, *line_of(ledger), ledger.c.withholding_tax_type, ledger.c.withholding_tax_code, ledger.c.report,
        ).where(sa.tuple_(*line_of(ledger)).in_(chunk))):
            saved_lines[tuple(row[1:5])].append(row)

        # Issues of one line + withholding row in one state, first raised first.
        same = defaultdict(list)
        for row in db.execute(sa.select(issues).where(sa.tuple_(*line_of(issues)).in_(chunk)).order_by(issues.c.id)):
            line = (row.company_code, row.fiscal_year, row.doc_no, row.line_item)
            withholding = next((
                (saved.withholding_tax_type, saved.withholding_tax_code) for saved in saved_lines[line]
                if row.issue_key == _key(line, saved.withholding_tax_type, saved.withholding_tax_code, row.category)
            ), None)
            if withholding is not None:
                same[(line, withholding, row.status, row.resolution_type, row.correction_docs or "")].append(row)

        for (line, withholding, *_), rows in same.items():
            if len(rows) < 2:
                continue
            parts = [{
                "issueKey": row.issue_key, "category": row.category, "severity": row.severity, "description": row.description,
            } for row in rows]
            merged = combine_issues(parts)
            gone = [row for row in rows if row.issue_key != merged["issueKey"]]
            keys = [row.issue_key for row in gone]
            if db.execute(sa.select(groups.c.id).where(groups.c.issue_key.in_(keys)).limit(1)).first():
                continue
            kept = next(row for row in rows if row.issue_key == merged["issueKey"])
            first = min(rows, key=lambda row: row.id)
            last = max(rows, key=lambda row: row.last_seen_run_id or 0)
            db.execute(issues.update().where(issues.c.id == kept.id).values(
                other_categories=pack_categories(merged["otherCategories"]),
                severity=merged["severity"], description=merged["description"],
                first_seen_run_id=first.first_seen_run_id, first_seen_at=first.first_seen_at,
                last_seen_run_id=last.last_seen_run_id, last_seen_at=last.last_seen_at,
                times_seen=max(row.times_seen or 1 for row in rows),
            ))
            db.execute(issues.delete().where(issues.c.id.in_([row.id for row in gone])))
            companies.add(line[0])

            for saved in saved_lines[line]:
                if (saved.withholding_tax_type, saved.withholding_tax_code) != withholding or not saved.report:
                    continue
                report = json.loads(saved.report)
                if report.get("status") not in ("issue", "corrected"):
                    continue
                report.update({"issueCategory": issue_label(merged), "remark": merged["description"]})
                db.execute(ledger.update().where(ledger.c.id == saved.id).values(report=json.dumps(report, default=str)))
                db.execute(report_lines.update().where(report_lines.c.line_id == saved.id).values(
                    search_text=sa.func.concat(sa.func.coalesce(report_lines.c.search_text, ""), "\n", merged["description"].lower()),
                ))

            for row in db.execute(sa.select(upload.c.id, upload.c.data).where(
                upload.c.run_id.in_(runs), upload.c.doc_no == line[2], upload.c.company_code == line[0],
            )).all():
                data = json.loads(row.data)
                nested = data.get("issues") or []
                ours = [issue for issue in nested if issue.get("issueKey") in (kept.issue_key, *keys)]
                if len(ours) < 2:
                    continue
                combined = combine_issues(ours, kept.issue_key)
                data["issues"] = [combined, *(issue for issue in nested if issue not in ours)]
                if data.get("status") in ("issue", "corrected"):
                    data.update({"issueCategory": issue_label(merged), "remark": merged["description"]})
                severities = sorted({issue["severity"] for issue in data["issues"] if issue.get("severity")})
                db.execute(upload.update().where(upload.c.id == row.id).values(
                    data=json.dumps(data, default=str), issue_severities=f"|{'|'.join(severities)}|",
                ))
    if companies:
        # Issue counts of the document groups are worked out again when the backend starts.
        db.execute(state.update().where(state.c.company_code.in_(sorted(companies))).values(dirty=True))


def _key(line, tax_type, tax_code, category) -> str:
    """services/issue_tracker.build_issue_key."""
    parts = [*line, (tax_type or "").strip(), (tax_code or "").strip(), (category or "").strip()]
    return hashlib.sha1("|".join(parts).encode("utf-8")).hexdigest()
