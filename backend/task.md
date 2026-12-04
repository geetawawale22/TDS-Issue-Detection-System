 performance update rollout and testing the full SAP data flow
Pulled the latest "changes for slowness" update, which adds summary-total tables and database indexes so Dashboard, Reports and Ledger pages load faster.
Worked out the setup steps for the update: a new database migration was needed, but no new Python or npm packages.
Tuned MySQL for large data: raised the InnoDB buffer pool from 128 MB to 4 GB and checked it took effect.
Ran the database migration (alembic upgrade head); the database is on the latest version.
Cleared old analysis data with clear_analysis.py (master data kept) to start a fresh end-to-end test.
Ran a fresh SAP API analysis for company 1001 (1–2 May 2026): 3,07,337 rows fetched, 1,30,984 transactions analysed, 1,061 issues found.
Confirmed the sliced SAP fetch works: 0 repeated rows from SAP's paging.
Looked into why 3.07 lakh rows became 1.31 lakh transactions: the SAP API sends one row per withholding tax type set up for the vendor, so 1,76,353 unused duplicate rows were set aside by design and no data was lost.
Suggested showing "rows read / set aside / analysed" on the analysis banner (not done yet).