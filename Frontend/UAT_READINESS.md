# Frontend – UAT readiness checklist

Review date: 2026-12-04 (branch `TDS_new_approach`). Production build passes; one bundle-size warning.
Work through it step by step; tick items as they are done.

## 1. Fix before UAT

### Deployment / config
- [x] No env file for the API address. `src/services/api.js:6` falls back to `http://<same-host>:8000`; over HTTPS every call is blocked as mixed content. Done 2026-12-09: `Frontend/TDS/.env.production` holds `VITE_API_BASE_URL` (still `REPLACE_ME`: fill in the UAT backend address); `vite build` stops while it is unset.
- [x] (Backend) CORS only allows origins on port 5173 over http (`backend/main.py:39-45`). Done 2026-12-09: the address in `FRONTEND_URL` is allowed automatically; extra ones go in `CORS_ORIGINS` (comma-separated).
- [x] (Backend) `FRONTEND_URL` for invite/reset email links defaulted to a hard-coded LAN IP. Done 2026-12-09: fallback is now `http://localhost:5173`, with a warning at startup when unset. Set it to the UAT address in `backend/.env`.
- [ ] Web server must send unknown paths to `index.html` (refresh on `/dashboard`, email links to `/reset-password/:token`, `/set-password/:token`).
- [ ] Serve the built `dist/` for UAT, not `vite dev` (much slower with large SAP pulls).

### Data between users on a shared browser
- [x] Logout clears only the token (`src/context/AuthContext.jsx` `logout`). The last upload stays in Redux, localStorage (`tds_last_upload_results`, `tds_ldc_utilization_results`) and IndexedDB (`tds_upload_cache`), so the next user on that browser can see it. Fixed 2026-12-07 (`src/utils/clearUserData.js`): sign-out removes every `tds_` / `tds.` key and the IndexedDB copy, then reloads to `/login`; session expiry keeps the copy for the same user, and a sign-in by a different user clears it (and reloads) first.

### Accountant role
- [x] Accountants log in with an empty company-code list (`src/services/authService.js:33`), so the navbar company selector is hidden and an accountant with 2+ codes cannot switch. Fixed 2026-12-07: codes loaded from `/auth/me` at login and on app open; default selection = the one code, or "All" (admin: 1001/1079/1081).
- [x] Company-code access, all four steps done 2026-12-07: (2) accountants see only the SAP Data API tab in Settings (Vendor line items + LDC master, own codes); (3, done 2026-12-07) backend SAP API open to accountants, server adds `Company_Code IN (own codes)` to preview / download / analyse / LDC import, rejects other views, jobs visible per user, admin "All" = configured codes; (4) LDC certificate list scoped by company (certificates without a company code: admin only), LDC / vendor master Excel upload admin-only.
- [x] (Backend) `POST /issues/upload-case-sources` ignored company codes. Removed 2026-12-08 together with all CSV/Excel uploads (SAP extract `/issues/upload` + `/issues/template`, LDC `/ldc/upload-certificates`): data now comes only from the SAP Data API. `/ldc/upload-vendors` kept (no SAP view for the vendor master; no UI).

## 2. Fake / placeholder UI testers will see
- [x] Navbar (`src/components/Navbar/Navbar.jsx:82-91`): Search, Refresh, Bell do nothing; bell always shows "3". (removed)
- [x] Dashboard (`src/pages/Dashboard/Dashboard.jsx:289`): "Sync Data" button does nothing. (removed 2026-12-07)
- [x] Login (`src/pages/Login/Login.jsx`): "Continue with Google Workspace" does nothing. (removed with its "or" divider and CSS, 2026-12-07)
- [x] Login: "Remember me for 30 days" is wrong (JWT expires after 8 h by default). Relabelled "Keep me signed in on this browser" (2026-12-07).
- [x] Settings (`src/pages/Settings/Settings.jsx`): Organization, GCP Config and Audit Logs tabs removed (2026-12-07); admin opens on Users, accountants see only SAP Data API.
  - [x] Sync / Notifications (2026-12-08): both Settings tabs removed. Sync comes back as the nightly 2 AM SAP pull (next part). Notifications are now real, in-app only (navbar bell): run summary per company, LDC certificate 80/90/100% used, LDC certificates expiring within 30 days, vendor PAN problems (206AA). Created when an analysis run finishes; accountants see only their company codes. Needs `alembic upgrade head` (tables `notifications`, `notification_reads`).
- [x] `src/redux/slices/appSlice.js`: unused `workspaceName: 'Meridian Holdings Pvt Ltd'`. Removed.
- [x] `index.html` points to `/shield.svg` but there is no `public/` folder (missing favicon). Added `public/shield.svg`.

## 3. Dead code cleanup (done 2026-12-04; build passes, ~1,260 lines removed)
- [x] Unimported files: `pages/IssueReview/` (jsx + css), `components/Common/Timeline.jsx` (+ its CSS in `Common.css`), charts `ComplianceHealthChart`, `IssuesBySectionChart`, `MonthlyComparisonChart`, `ThresholdConsumptionChart`, `VendorMonthlyChart`.
- [x] `redux/slices/dashboardSlice.js`: in the store, never read.
- [x] Stray empty `Frontend/package-lock.json`.
- [x] Mock PAN chain: `data/mockData.js`, `panSlice`, `simulatePanVerification`, `pickWeightedScenario`, `getScenario`, and the never-rendered non-embedded header in `pages/Issues/Issues.jsx` ("Verify All PANs", "Export", upload panel).
- [x] Commented-out "Vendor Threshold Tracker" blocks in `pages/ThresholdMonitoring/ThresholdMonitoring.jsx`.
- [x] Legacy browser correction-register import (`issuesSlice.js` `readLegacyCorrectionGroups` / `clearLegacyCorrectionGroups`, `redux/correctionRegister.js`, `correctionsService.importLegacy`). Removed; a browser still holding `tds_correction_register_v2` is no longer imported. Backend `POST /corrections/import-legacy` is now unused (backend cleanup, not done).
- [x] `signup()` in `authService.js` and `AuthContext.jsx`.
- [x] Unused exports and what they orphaned: `panStatusToTone`, `thresholdStatusToTone`, 9 unused selectors in `issuesSlice.js`, 7 unused `derive*` functions + `SECTION_THRESHOLDS` in `liveAnalytics.js`, `uploadVendorMaster`, `analyseSapData`, `buildMonthlyComparisonReport` (+ `pctChange`, `formatPct`), `ALL_DATES`, `periodLabel`, `cn`. Re-scan shows no unused exports left.
- [x] `embedded` prop in `Issues.jsx`, the non-embedded branch of its URL-filter effect and the unstyled `issues-embedded` class; `embedded` dropped from both `<Issues>` uses in `TDSCaseBuilder.jsx`. The inner tab still resets when the URL changes.

## 4. Worth doing, not blocking
- [ ] `xlsx` 0.18.5 has known security issues (prototype pollution, slow regex); fixed versions come from the SheetJS CDN, not npm. Lower risk since 2026-12-08: no file uploads are parsed any more, it only writes Excel exports and reads Excel date numbers.
- [ ] 852 kB chunk (mostly `xlsx` + `jspdf`): load export libraries only when Export is clicked.
- [ ] Fonts load from Google Fonts; self-host if the corporate network blocks it.
- [ ] No ESLint or test setup, though the code has `eslint-disable` comments.
- [ ] Route guards check login only, not role (UI hides admin tabs; backend enforces roles).
