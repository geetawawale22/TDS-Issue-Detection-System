Tuesday, 8 Dec: UI cleanup for UAT, in-app notifications, Help guide, change password and removal of file uploads

Found why invite emails fail: the user is still created, but the mail server closes the connection during SMTP login. Needs an SMTP AUTH or app-password fix from IT.
Reviewed every frontend page for UAT and listed UI items to remove, rename or add.
Removed fake UI:
made-up % trends on the Dashboard cards
the single-tab bar on Threshold Monitoring
the non-working Sync and Notifications tabs in Settings
Built in-app notifications (navbar bell, no email): a run summary per company, LDC certificate 80/90/100% used, LDC certificates expiring within 30 days, and vendor PAN problems (206AA). Each user sees only their own company codes, and the same alert doesn't repeat. New DB tables and a migration; 10 tests.
Planned the nightly 2 AM SAP sync, so users see the previous day's (N-1) data without waiting.
PAN Verification: accountants now see "contact your administrator" instead of server config details. Login page wording corrected.
Made names consistent: "LDC Master" everywhere, and "Sync" renamed to "Last analysed" in the navbar and on the Dashboard.
Breadcrumbs and page titles: clickable "Home" breadcrumbs on all pages, and a browser tab title per page.
Delete user: the app's own confirmation dialog instead of the browser popup.
Small fixes:
Reports "Reset" now goes back to the navbar company.
LDC and TDS Analysis wording fixes.
Added a "Page not found" page for wrong URLs.
Added a Help & User Guide: getting started, a section per page, glossary and FAQ, with role-aware content and a "How to use this page" link on every page.
Added Change password to the profile menu, with the current password checked and the same password rules as the set-password screen. 6 tests.
Removed all CSV/Excel uploads (SAP extract, LDC file, template, the unused case-sources endpoint) and their backend endpoints, since data now comes only from the SAP Data API. This also closed the company-code security gap in upload-case-sources.
All 438 backend tests pass and the frontend build passes. The UAT checklist is updated.





TDS Issue Detection System – UAT readiness and deployment prep (09-Dec-2026)

UAT audit: Reviewed the whole backend and frontend for UAT readiness and made a prioritised fix list (blockers, should-fix, cleanup, deployment).
UAT test accounts: Created two accountant logins, one for company 1001 and one for 1079 + 1081, so the accountant role and the company switcher could be tested.
Invite link when email fails: Admins can now copy a user's set-password link and send it themselves when the invite email doesn't arrive. Users who haven't set a password show an "Invite pending" badge.
Password rules: Set-password and reset-password now enforce the same rules as change-password: 8–128 characters with a letter and a number.
Case-insensitive login: Login no longer depends on email upper/lower case, and duplicate emails that differ only in case are blocked.
Company data scoping: Accountants now only see the latest analysis run for their own company codes. Totals from runs that also covered other companies are hidden from them.
Dashboard vs Issues counts: Both now use the same financial-year rule, so their counts match.
User deletion fix: Deleting a user no longer fails when that user has analysis runs, corrections, resolved issues or PAN checks. That history is kept.
Deployment configuration: Made CORS and email links follow the frontend address set in the settings (FRONTEND_URL), and added the production API address setting for the frontend. The build now stops if that address isn't filled in.
Cloud Run deployment planning: Worked out the Cloud Run configuration with MySQL and drafted the email to the client, including sizing for about 2 lakh rows a day and a year of stored data.
Nightly 2 AM SAP sync design: Analysed the nightly fetch-and-analyse job. Found two risks with pulling only one day: yearly threshold checks would miss vendors who cross the limit over many days, and backdated postings would be skipped. Proposed options and am waiting for your decision.
Testing: Added 19 automated checks for these changes. The 438 existing backend tests still pass and the frontend build succeeds.



Login issue investigation: Looked into why users couldn't log in to the application.
Dashboard date and month filters: Added date-range and month filters on the Dashboard. (committed)
Dashboard graph changes: Updated the charts and graph layout in the UI. (committed)
SAP analysis job 404 error: Found why job-status checks returned 404: jobs are kept in backend memory and are lost when the backend restarts. Noted the same risk for the nightly sync.
"Excess TDS Deducted – Advance Adjusted Invoice" check: Worked out why this issue was raised: the advance and invoice are checked together, but Tax Impact shows only the invoice row.
Advance-adjusted invoice rule fix: The issue message now lists the advance document numbers adjusted against the invoice. The rounding allowance is now ₹1 per row in the advance + invoice chain, which reduces false Excess/Short issues.
PAN Verification and Threshold Monitoring showing no data: Traced it to both pages relying on analysis data kept in the browser, which is missing after large SAP pulls or a backend restart.
New backend endpoints: Added /pan/vendors (vendor PANs from saved SAP lines, by company and FY) and /ldc/utilization (LDC limit used per certificate across all saved runs).
Pages now load from the server: PAN Verification and Threshold Monitoring load from these endpoints when the browser has no data. Unused active LDC certificates and the summary cards now show as well.
Testing: All 440 backend tests pass, the frontend builds, and both new endpoints were checked with sample data.