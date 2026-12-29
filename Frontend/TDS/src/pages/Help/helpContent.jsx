import {
  Rocket, PanelTop, LayoutGrid, GitBranch, Gauge, GitPullRequestArrow, BadgePercent,
  IdCard, FileBarChart, Settings, Bell, BookOpen, MessageCircleQuestion,
} from 'lucide-react'

// Help & User Guide content. Each section's id is the anchor that the
// "How to use this page" link next to each page's breadcrumb points to
// (HELP_ANCHORS in components/Common/Breadcrumb.jsx), so keep them in step.
// `body` gets { isAdmin } so admin-only steps are shown to admins only.

function Note({ children }) {
  return <div className="help-note">{children}</div>
}

export const HELP_SECTIONS = [
  {
    id: 'getting-started',
    title: 'Getting started',
    icon: Rocket,
    body: ({ isAdmin }) => (
      <>
        <p>
          TDS Intelligence checks the TDS on your SAP vendor postings, lists every problem it finds,
          and tracks each one until it is corrected in SAP. A typical day looks like this:
        </p>
        <ol className="help-steps">
          <li>
            <strong>Choose your company and financial year</strong> in the top bar. Every page shows data for that choice.
          </li>
          <li>
            <strong>Bring in SAP data</strong>: Settings → SAP Data API → <em>Vendor line items</em> → set the posting
            date range → <em>Preview</em> → <em>Run TDS analysis</em>. All data comes straight from SAP; there is no file upload.
          </li>
          <li><strong>See the overview</strong> on the Dashboard: how many issues, how serious, which sections and vendors.</li>
          <li><strong>Review the issues</strong> on TDS Analysis. Open an issue with <em>Review</em> to see what was expected and what SAP shows.</li>
          <li>
            <strong>Record corrections.</strong> When a reversal or extra TDS has been posted in SAP, the next analysis
            usually spots it and resolves the issue by itself. If it doesn’t, use <em>Match SAP Rows</em> in the issue to link the correction documents.
          </li>
          <li>
            <strong>Approve corrections</strong> in Correction Center.{' '}
            {isAdmin ? 'An admin other than the person who matched the rows approves or rejects each one.' : 'An admin approves or rejects each match.'}
          </li>
          <li><strong>Download reports</strong> from the Reports page for review or audit.</li>
        </ol>
        <Note>
          Results are saved. Issues found yesterday are still here today, and an issue found again in a later run is
          counted once, not twice.
        </Note>
      </>
    ),
  },
  {
    id: 'top-bar',
    title: 'The top bar',
    icon: PanelTop,
    body: () => (
      <ul>
        <li><strong>Role</strong>: Admin or Accountant.</li>
        <li>
          <strong>Company</strong>: the company code every page shows. With access to more than one code you can pick
          one or <em>All</em>. You only ever see the company codes you have access to.
        </li>
        <li><strong>FY</strong>: the financial year (April to March) every page shows, by posting date. <em>All years</em> shows every year together, e.g. to compare two years, or to see an issue and a correction posted in a later year side by side.</li>
        <li><strong>Last analysed</strong>: when data was last analysed in this browser.</li>
        <li><strong>Bell</strong>: your notifications (see <a href="#notifications">Notifications</a>).</li>
        <li><strong>Your initials</strong>: My Profile (name, email, company codes), Change password and Logout.</li>
        <li>The <strong>sidebar</strong> on the left opens each page; <em>Collapse</em> at the bottom makes it narrow.</li>
      </ul>
    ),
  },
  {
    id: 'dashboard',
    title: 'Dashboard',
    icon: LayoutGrid,
    body: () => (
      <>
        <p>A summary of TDS compliance for the selected company and FY, covering every saved run (each issue counted once).</p>
        <h3>What you see</h3>
        <ul>
          <li><strong>Cards</strong>: Transactions, Issues Found (every saved issue, all runs: Open Issues + Resolved Issues), High and Medium Severity, Resolved Issues and Open Issues. Click a card to open TDS Analysis showing exactly those rows; Issues Found is a total only and does not open anything.</li>
          <li><strong>TDS Deducted / TDS Not Deducted</strong>: click one to narrow the whole Dashboard to those rows; click again to undo.</li>
          <li><strong>Charts</strong>: Issues by Type, Section-wise Compliance Health, Monthly Trend and Top Vendors. Click a bar or month to open those issues; use the expand icon for a larger view.</li>
        </ul>
        <h3>Filters</h3>
        <p>From / To date, Month, Vendor Code, Section and TDS Deduction. They apply to every card and chart. <em>Reset</em> clears them.</p>
      </>
    ),
  },
  {
    id: 'tds-analysis',
    title: 'TDS Analysis',
    icon: GitBranch,
    body: () => (
      <>
        <p>
          Where the results of each analysis can be looked at in detail. The data comes from Settings → SAP Data API →
          <em> Run TDS analysis</em>; when an analysis finishes, every page shows the new results.
        </p>
        <h3>Tabs</h3>
        <ul>
          <li><strong>Document Ledger</strong>: SAP lines grouped by clearing or reference document across days. <em>Balanced</em> groups are settled, <em>Open items</em> have no clearing document yet, <em>Issue groups</em> contain an open issue.</li>
          <li><strong>Issues · Latest Analysis</strong>: every row of the latest analysed data with its result: properly deducted, not applicable, issue, or not enough data to check. Each summary card filters the table and has its own CSV download.</li>
          <li><strong>Open Issues · All Runs</strong>: every issue still open across all runs, with corrected and resolved issues one click away.</li>
          <li><strong>GL Ledger</strong>: totals per GL account. Click a GL to see its transactions and issues, and download them.</li>
        </ul>
        <h3>Reviewing an issue</h3>
        <p>
          Click <em>Review</em> on an issue to see the vendor, section, applied and expected rate and TDS, the tax impact
          and the recommended action. If the correction is already posted in SAP, use <em>Match SAP Rows</em> to link the
          reversal or extra-deduction documents; the match then goes to Correction Center for approval. The same buttons
          are on <em>Open Issues · All Runs</em>, where Match SAP Rows searches the SAP rows of every analysis.
        </p>
        <p>
          If the rules raised something that is not really an issue, use <em>Not an Issue</em> and give the reason. The
          issue closes at once (no approval), its row moves to <em>Passed</em>, later analyses do not raise it again, and
          Correction Center records who marked it, when and why. Undo there opens it again.
        </p>
        <h3>Filters</h3>
        <p>Search plus Vendor, Section, Profit Center, Severity, Issue Type, Status and Doc Type, shared by all tabs. <em>Reset</em> clears them.</p>
      </>
    ),
  },
  {
    id: 'threshold-monitoring',
    title: 'Threshold Monitoring',
    icon: Gauge,
    body: () => (
      <>
        <p>
          Tracks how much of each Lower Deduction Certificate (LDC) limit has been used by the payments in your SAP data,
          including payments from earlier runs.
        </p>
        <ul>
          <li><strong>Cards</strong>: certificates used, warnings (80% or 90% used), critical (fully used or over the limit) and the total amount used under LDC.</li>
          <li><strong>Charts</strong>: limit against amount used per certificate, and use over time.</li>
          <li><strong>LDC Certificate Limit Tracker</strong>: one row per certificate. Click a row to see every vendor code billed under it.</li>
          <li><strong>Export</strong> downloads every vendor under the active certificates as CSV.</li>
        </ul>
        <Note>Once a certificate is fully used, further payments to that vendor need TDS at the normal rate.</Note>
      </>
    ),
  },
  {
    id: 'correction-center',
    title: 'Correction Center',
    icon: GitPullRequestArrow,
    body: ({ isAdmin }) => (
      <>
        <p>
          At the top, <strong>Corrected / Resolved Issues</strong>: every resolved issue, however it was resolved (see below). Under it,
          <strong> Manually Corrected Issues</strong>: SAP rows matched to an issue by hand with <em>Match SAP Rows</em> on TDS Analysis.
          Everyone sees the same list. The Dashboard’s Resolved Issues card opens this page.
        </p>
        <h3>How an issue gets resolved</h3>
        <ul>
          <li><strong>Reversed / cancelled</strong>: the document was reversed, or credit memos referencing it cancel it fully.</li>
          <li><strong>Correction posted</strong>: entries referencing the document (TDS top-up, credit memo, supplementary invoice) bring its TDS within ₹1 of the expected amount. Entries found on different days add up. If some shortfall is left, the issue stays open as partly corrected.</li>
          <li><strong>No longer raised</strong>: a later analysis checked the same line and the rule no longer raises it. If it is raised again, the issue opens again.</li>
          <li><strong>Resolved by hand</strong>: matched with <em>Match SAP Rows</em>. It counts as resolved as soon as the match is saved; Reject or Undo opens it again. A later analysis never opens it again.</li>
          <li><strong>Not an issue</strong>: a user marked it with <em>Not an Issue</em> and gave a reason. Its row counts as passed; Undo opens it again. A later analysis never opens it again.</li>
        </ul>
        <h3>Correction methods</h3>
        <ul>
          <li><strong>Difference Only</strong>: only the missing TDS was posted (an additional deduction), or the excess was reversed.</li>
          <li><strong>Full Reversal</strong>: the original TDS was reversed and deducted again at the right amount.</li>
        </ul>
        <h3>Statuses</h3>
        <ul>
          <li><strong>Awaiting Approval</strong>: matched, waiting for an admin to check it. The issue already counts as resolved.</li>
          <li><strong>Approved</strong>: an admin checked the match; the issue stays resolved.</li>
          <li><strong>Rejected</strong>: the issue opens again; a reason is always recorded.</li>
          <li><strong>Undone</strong>: the person who matched it cancelled the match; the issue opens again.</li>
        </ul>
        {isAdmin && (
          <Note>
            Approve and Reject are admin-only, and an admin cannot approve a match they made themselves; another admin must review it.
          </Note>
        )}
        <p>
          In Manually Corrected Issues, click a row to see the SAP documents in it. The header shows the total SAP correction and any amount still short.
          Filter by status, method, section, whether the amounts reconcile, and the match date; <em>Export</em> downloads the rows shown.
        </p>
      </>
    ),
  },
  {
    id: 'ldc-master',
    title: 'LDC Master',
    icon: BadgePercent,
    body: ({ isAdmin }) => (
      <>
        <p>The saved list of Lower Deduction Certificates (Section 197) that the analysis uses to decide the right TDS rate.</p>
        <h3>Adding certificates</h3>
        <p>Settings → SAP Data API → <em>Exemption / LDC master</em> → <em>Preview</em> → <em>Save to LDC Master</em>. New certificates are added and changed ones updated.</p>
        <h3>What you see</h3>
        <ul>
          <li><strong>Cards</strong>: Certificate Records, Unique PANs, Active Certificates, LDC Data Issues and Expiring in 30 Days. Click a card to filter the table.</li>
          <li><strong>Table</strong>: each certificate with its section, exemption rate, limit, validity, status and any problem found in it. Export to CSV or Excel.</li>
        </ul>
        {!isAdmin && <Note>You see the certificates of your own company codes.</Note>}
      </>
    ),
  },
  {
    id: 'pan-verification',
    title: 'PAN Verification',
    icon: IdCard,
    body: ({ isAdmin }) => (
      <>
        <p>
          One row per vendor PAN in the analysed data (vendors without a PAN are listed by vendor code). A missing,
          invalid or inoperative PAN means TDS is due at the Section 206AA rate: 20%, or 5% under 194Q.
        </p>
        <h3>Statuses</h3>
        <ul>
          <li><strong>Verified</strong>: valid and operative.</li>
          <li><strong>Invalid PAN</strong> / <strong>Inoperative</strong>: as per the Government PAN check.</li>
          <li><strong>PAN Missing</strong> / <strong>Invalid Format</strong>: no PAN, or not in the AAAAA9999A pattern.</li>
          <li><strong>Not Verified</strong>, <strong>Not Checked</strong>, <strong>Check Failed</strong>: not confirmed yet.</li>
        </ul>
        <p>
          <em>Verify All PANs</em> checks every PAN; <em>Verify</em> / <em>Re-check</em> checks one.
          {isAdmin && <> Admins can also <em>Mark invalid</em> or <em>Mark verified</em> by hand.</>}
          {' '}Changes apply to issues the next time data is analysed.
        </p>
      </>
    ),
  },
  {
    id: 'reports',
    title: 'Reports',
    icon: FileBarChart,
    body: () => (
      <>
        <p>
          Ready-made reports for review and audit. The report filters (company codes, dates, month, vendor, section)
          apply to every report; <em>Reset</em> goes back to the company chosen in the top bar.
        </p>
        <ul>
          <li><strong>TDS Category Report</strong>: every saved transaction by category: properly deducted, not applicable, short, excess, not deducted as per LDC, not deducted, and TDS on advances.</li>
          <li><strong>Open Issues &amp; Correction Status</strong>: every issue (open, partly corrected or resolved) with its age, how it was resolved and the tax still pending.</li>
          <li><strong>Vendor-wise Month-on-Month</strong>: issue count and tax impact per vendor, by month.</li>
          <li><strong>PAN-Level Report</strong>: issues grouped by PAN, which shows one vendor working under several vendor codes.</li>
        </ul>
        <p>
          <em>View</em> opens a report on screen. <em>Excel</em> downloads it (up to 5 lakh rows); you choose the
          period first. The first two reports download as Excel with one sheet per category or status.
          Inside <em>View</em> of these two you can also download just the open tab.
        </p>
      </>
    ),
  },
  {
    id: 'settings',
    title: 'Settings',
    icon: Settings,
    body: ({ isAdmin }) => (
      <>
        {isAdmin && (
          <>
            <h3>Users (admins)</h3>
            <ul>
              <li><em>Add user</em>: name, username, work email, role and company codes. The user receives an email with a link to set their password.</li>
              <li>Change a user’s company codes, edit their details, deactivate (they can no longer sign in) or delete them.</li>
            </ul>
            <h3>Roles</h3>
            <ul>
              <li><strong>Admin</strong>: everything, including managing users and approving corrections.</li>
              <li><strong>Accountant</strong>: dashboards, issues, reports and SAP data for their assigned company codes only.</li>
            </ul>
          </>
        )}
        <h3>SAP Data API</h3>
        <ul>
          <li><strong>Vendor line items</strong>: pulls vendor postings from SAP and runs the TDS analysis.</li>
          <li><strong>Exemption / LDC master</strong>: pulls certificates from SAP into LDC Master.</li>
          {isAdmin && <li><strong>Other view</strong>: look at any other SAP view (preview only).</li>}
        </ul>
        <ol>
          <li>Pick the view, the company code and a posting date range. Add document numbers, vendor codes or GL accounts to narrow it down.</li>
          <li><em>Preview</em> shows the first rows so you can check them; <em>Download all</em> saves every row as CSV.</li>
          <li><em>Run TDS analysis</em> (or <em>Save to LDC Master</em>) processes every row. A large pull runs in the background: you can use other pages meanwhile, follow its progress here, or <em>Stop</em> it.</li>
        </ol>
        <Note>Without a posting date range the pull reads every row of the company code, which can take a long time.</Note>
      </>
    ),
  },
  {
    id: 'notifications',
    title: 'Notifications',
    icon: Bell,
    body: () => (
      <>
        <p>The bell in the top bar shows alerts created each time an analysis finishes. The red number is how many you haven’t read.</p>
        <ul>
          <li><strong>Run summary</strong>: how many issues the run found for each company code, and how many are new.</li>
          <li><strong>LDC certificate use</strong>: a certificate reached 80% or 90% of its limit, or is fully used.</li>
          <li><strong>LDC certificates expiring</strong>: active certificates that expire within 30 days.</li>
          <li><strong>PAN problems</strong>: vendors with a missing, badly formatted, invalid or inoperative PAN.</li>
        </ul>
        <p>
          Click a notification to open the page it is about; it is then marked read. <em>Mark all as read</em> clears the
          count. You only get notifications for your own company codes, and the same alert is not repeated every day.
        </p>
      </>
    ),
  },
  {
    id: 'glossary',
    title: 'Glossary',
    icon: BookOpen,
    body: () => (
      <dl className="help-glossary">
        <dt>TDS</dt><dd>Tax Deducted at Source: tax the company deducts from a vendor payment and pays to the government.</dd>
        <dt>Section</dt><dd>The Income Tax section a payment falls under, e.g. 194C (contractors), 194J (professional / technical fees), 194I (rent), 194Q (purchase of goods). The section sets the rate.</dd>
        <dt>LDC</dt><dd>Lower Deduction Certificate (Section 197): lets a vendor be taxed at a lower rate, up to a limit and within its validity dates.</dd>
        <dt>Section 206AA</dt><dd>Higher TDS rate (usually 20%) when the vendor’s PAN is missing, invalid or inoperative.</dd>
        <dt>Section 206AB</dt><dd>Higher TDS rate for vendors who have not filed their income tax returns.</dd>
        <dt>Inoperative PAN</dt><dd>A PAN that exists but is not active, e.g. not linked with Aadhaar. Treated like a missing PAN.</dd>
        <dt>Form 15G / 15H</dt><dd>Declarations that no TDS should be deducted; deducting TDS anyway is flagged.</dd>
        <dt>Threshold</dt><dd>The amount below which TDS is not required for a section. Once a vendor’s payments cross it, TDS applies.</dd>
        <dt>Run</dt><dd>One analysis of SAP data pulled through the SAP Data API. Results from all runs are kept.</dd>
        <dt>Open / Resolved issue</dt><dd>Open: still needs action. Resolved: reversed or corrected in SAP, or matched and approved. Partly corrected: some, not all, of the shortfall was fixed.</dd>
        <dt>Severity</dt><dd>High: act on it first. Medium: needs review. Low: informational only, shown only when asked for.</dd>
        <dt>Document group</dt><dd>An invoice and the SAP documents linked to it (payment, clearing, reversal), followed across days.</dd>
        <dt>Clearing document</dt><dd>The SAP document that settles an open item, e.g. the payment that clears an invoice.</dd>
        <dt>GL account</dt><dd>General Ledger account the posting was booked to.</dd>
        <dt>Advance / Provision</dt><dd>Payments made before the invoice, and month-end estimates. TDS can be due on these too.</dd>
      </dl>
    ),
  },
  {
    id: 'faq',
    title: 'Frequently asked questions',
    icon: MessageCircleQuestion,
    body: () => (
      <div className="help-faq">
        <h3>Why are there fewer transactions than SAP rows?</h3>
        <p>
          SAP sends one row per withholding-tax type on a line item. The app joins those rows back into one transaction, so the count drops.
          A line SAP sends twice (same document, line item and withholding tax) is also counted and checked once.
        </p>

        <h3>Why don’t the Dashboard and “Issues · Latest Analysis” show the same numbers?</h3>
        <p>
          Every page counts each issue once and each SAP line once. The Dashboard and “Open Issues · All Runs” cover every saved run;
          “Issues · Latest Analysis” only the issues the latest analysis raised that are still open. So Open Issues · All Runs is the
          latest analysis plus open issues from earlier runs, and the Dashboard’s Issues Found is Open Issues plus Resolved Issues.
          The cards inside “Issues · Latest Analysis” count transactions (lines), and a line can have more than one issue.
        </p>

        <h3>I corrected an entry in SAP, but the issue is still open.</h3>
        <p>
          The correction is picked up when the SAP data that contains it is analysed. If it still isn’t recognised, open the
          issue, use <em>Match SAP Rows</em>, and an admin approves it in Correction Center.
        </p>

        <h3>Threshold Monitoring or PAN Verification is empty.</h3>
        <p>These pages show the latest data analysed in this browser. Run an analysis first (Settings → SAP Data API → Run TDS analysis).</p>

        <h3>I can’t see a company code.</h3>
        <p>You only see the company codes assigned to you. Ask your administrator to add access.</p>

        <h3>I didn’t receive the invite or password-reset email.</h3>
        <p>Check your spam folder, then ask your administrator.</p>

        <h3>I was signed out.</h3>
        <p>For security, a sign-in lasts a limited time (8 hours by default). Sign in again; tick “Keep me signed in on this browser” to stay signed in after closing the browser.</p>

        <h3>Whom do I contact for help?</h3>
        <p>Your administrator, for access, missing data or anything that looks wrong.</p>
      </div>
    ),
  },
]
