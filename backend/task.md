TDS section mapping, full SAP data pull and duplicate issue fixes
Checked every SAP TDS section code and description against the rule engine to see which were recognised.
Fixed section recognition for 194J (94JA / 94JB), 195, 194E, 194LC, 194B, 194G and 194IA.
Stopped WCT from being treated as a TDS section (194C) by mistake.
Investigated why about 36k rows were dropped as duplicates during the SAP API pull.
Found the cause: the SAP API's pages overlap and skip rows, because its paged query has no fixed sort order.
Changed the SAP pull to fetch in slices, so every row arrives exactly once and is analysed.
Fixed two issues being raised for one advance row ("Advance Payment" and "Amount Zero"); it now gets one proper issue.
Merged the duplicate "TDS Not Deducted – Advance Payment" issue on advances linked to an invoice.
Added backend tests for all of the above; all passing.



Tuesday (1 Dec) – Dashboard, Threshold Monitoring, LDC utilization logic and SAP data export
Dashboard "Issues by Type" chart: short, distinct x-axis labels with no overlap; the expanded view shows every issue type with its full name and count.
Fixed a false "Excess TDS – Advance Adjusted Invoice" issue caused by a blank advance base amount; the same fix applied to the LDC advance check.
Issue popup now shows why each issue was raised (the message was missing on SAP-pull rows).
SAP Data API preview: added a "Download all" button that exports every matching row as CSV, not just page 1.
Threshold Monitoring: expand button on both charts (top 10, no "Other"), working Export of vendors under active LDC certificates, and the hand cursor removed from the non-clickable tab.
Removed the "Latest run / Open across all runs" line from the TDS Analysis page.
Reviewed the navbar Search / Refresh / Notifications placeholders and suggested options.
Fixed LDC "Total Utilized" showing ₹0: unrelated debit rows no longer cancel invoices, and only genuine reversals and credit notes reduce usage.
LDC utilization now adds up all saved runs within the certificate's validity, not just the latest pull, so 80% / 90% limit warnings are correct.