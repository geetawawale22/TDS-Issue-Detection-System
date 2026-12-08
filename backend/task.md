Friday, 4 Dec: Backend log fix, frontend UAT review, dead-code cleanup and backend-restart investigation
Hid the harmless Windows "connection reset" error from the backend console and backend.log with a new log filter, and added 4 tests.
Confirmed log rotation is already set up: backend.log rolls over at 5 MB and keeps 5 older files (about 30 MB at most).
Reviewed the whole frontend for UAT and production readiness, and saved the checklist as Frontend/UAT_READINESS.md.
Removed about 1,260 lines of dead code across 31 files:
unused pages and charts;
mock PAN-verification data;
unused Redux slices and selectors;
the old browser correction-register migration;
the unused embedded prop.
Checked about 200 buttons and links across all pages, and listed the dummy or hard-coded ones.
Top bar: removed the non-working Search, Refresh and Bell ("3") icons, and fixed the "Synced …" status text.
Investigated the backend stopping again and again. The cause was a company IT (Intune) health script that started running every ~15 minutes from 14:43. It was not caused by code changes or memory.
Monday, 7 Dec: Company-code access control, logout data security and UI cleanup for UAT
Removed dummy UI: the Dashboard "Sync Data" button, the Login "Continue with Google Workspace" button, and the "Live SAP · open issues" badge on the Dashboard.
Explained the SAP row counts: about 1.9 lakh API rows became 62,613 invoice lines because SAP sends one row per withholding-tax type. Also explained the repeated-row check.
Login: the company code is set automatically. Admin sees all 3 codes (1001, 1079, 1081). An accountant sees only their own assigned code(s), loaded from the server.
Settings for accountants: only the SAP Data API tab, with only the Vendor line items and LDC master views, limited to their own company codes.
Backend: opened the SAP Data API to accountants with server-side company-code checks on preview, download, analysis and LDC import. Admin "All" is limited to the 3 codes. Each user sees only their own analysis jobs.
LDC: accountants see only their own company's certificates. LDC and vendor master Excel uploads are now admin-only.
Sign-out now clears all of the user's data from the browser. A different user logging in on the same browser never sees the previous user's data.
Login "Remember me for 30 days" now reads "Keep me signed in on this browser".
Removed the fake Settings tabs (Organization, GCP Config, Audit Logs) and the fake company name, and added the missing browser-tab icon.
Added 12 backend tests; all 422 backend tests pass and the frontend build passes.
Proposed a design for real Sync (scheduled SAP pulls) and Notifications (in-app bell and email alerts).