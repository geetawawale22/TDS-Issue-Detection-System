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