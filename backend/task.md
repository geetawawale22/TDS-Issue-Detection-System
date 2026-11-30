SAP Data API: data accuracy fixes and preview tools (TDS Issue Detection System)

Partial SAP pulls: found why only 15,000 of about 2 lakh rows were analysed. The SAP API's paging repeats some rows and skips others because its query has no fixed sort order.
Repeated rows: large pulls now drop rows that SAP sends twice, so no row is analysed twice. The backend log records why fetching stopped.
Partial-data warning: when SAP sends fewer unique rows than its total, the rows received are still analysed, and a warning afterwards says how many rows were missing and why.
False "TDS Not Deducted — Amount Zero" issues: fixed. A ₹0 withholding entry (e.g. 194Q LP) is no longer flagged when another entry on the same invoice line (LI) already carries the TDS.
Informational results as issues: stopped. Correct results like "TDS Deducted as per LDC" no longer show up as issues after an SAP pull.
"Unrecognized name: GL" filter error: fixed. The preview now remembers each SAP view's column names, so filters use the right column even after a page refresh.
Preview search: added a search bar that searches all rows matching the filters, not just the page shown. Values can be pasted in bulk, and the search can be limited to one column.
Duplicate rows tab: added in the preview. It shows rows identical to another row on the page, with copies grouped side by side.
Backend stopping about every 15 minutes: investigated. The backend was being ended from outside the program, and two backends were sometimes running at once. Shared next steps: run one backend only, watch memory, check Windows Event Viewer.
Data checks: confirmed that re-pulling the same dates doesn't duplicate saved data, and that SAP correction entries link correctly to the original documents.
Tests: added backend tests for the duplicate handling, the partial-pull warning and the withholding entry fix. All 358 backend tests pass.