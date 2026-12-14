Threshold Monitoring review and fix for the SAP analysis duplicate-key failure
Reviewed how the "LDC Certificates Used" KPI on Threshold Monitoring is calculated, from the frontend through the backend API.
Found it counts every LDC certificate on saved SAP ledger lines that also exists in the LDC Master, across all runs and not limited by the selected Financial Year.
Investigated the SAP analysis job that failed at batch 10 of 20 with a duplicate-key error on ledger_groups.group_key (9 batches had been saved).
Root cause: Python compared group keys case-sensitively, but MySQL's default collation is case-insensitive, so keys like "Advance" and "ADVANCE" collided.
Also found that free-text assignment values like "Advance" were grouping unrelated lines from different vendors into one ledger group.
Fix 1: added an Alembic migration (c7e3a9f2b4d6) making group_key case-sensitive (utf8mb4_bin) in ledger_lines and ledger_groups.
Applied the migration to the database with alembic upgrade head and confirmed it is at the latest revision.
Fix 2: changed the ledger grouping so an assignment number anchors a group only if it contains a digit; otherwise the line falls back to its own document number.
Applied the same rule to both the saved Document / GL Ledger and the per-upload ledger so they stay consistent.
Ran the full backend test suite after the change: all 450 tests passed.
Confirmed a re-pull updates saved lines in place and moves them to the corrected groups, with no duplicates.
Reviewed clear_analysis.py to confirm which analysis tables it clears and that master data is kept.
Next steps: clear the analysis data and re-pull the SAP data so all lines are re-grouped under the new rules.