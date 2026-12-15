Task 1 (14-Dec-2026): SAP analysis duplicate-key fix, pagination, user table and count mismatch fixes
Fixed the SAP analysis failing with "Duplicate entry … for key ledger_groups.group_key".
Made the ledger group key case-sensitive (new database migration) and updated how ledger groups are saved.
Cleared old analysis data and re-pulled SAP data under the corrected key.
Redesigned the Settings → User Management table: layout, styling, and clickable company code chips to grant or remove access.
Built one shared pagination component for all tables (Issues, Issue History, Correction Center, TDS Case Builder, Reports, PAN Verification, Threshold Monitoring, LDC Compliance).
Filters and the table page now stay in place after a refresh or after leaving and returning to a page; they reset when the browser tab is closed or the user signs out.
Dashboard links into TDS Analysis now apply their filters correctly.
Fixed count mismatches between the Dashboard and Issues pages. A SAP line sent more than once is now analysed and counted once (with new tests).
The issue totals now count each issue once across all runs, and "Issues · Latest Analysis" counts only the open issues from the latest run.
After an analysis loads, the header FY switches automatically so none of its rows are hidden ("All years" when the data covers more than one FY).


Task 2 (15-Dec-2026): TDS Analysis issue details now show SAP values; TDS Note column removed
Looked into why the issue details showed an Applied Rate of 0.10% when base and TDS were ₹0. Fixed it: Applied Rate now shows 0.00% when no TDS was deducted.
Traced the "Insufficient Data" and "Passed Validation" rows for one document back to how SAP sends a separate row for each withholding tax type.
Found that "Possible Missed TDS Deduction" issues showed an estimated base, section and tax impact that were not in the SAP data.
Changed the issue details so Base Amount and Section always show what SAP sent (₹0 / "—" when blank) for every issue type.
Expected TDS Amount and Tax Impact now come from SAP's base, so no estimated amounts go into totals.
The rule's expected section is still kept in the data, so the section filters keep working.
Updated the affected backend tests; all 455 pass.
Removed the TDS Note column from the "Issues - TDS Not Deducted" table and from its CSV download (for normal uploads and large SAP pulls).