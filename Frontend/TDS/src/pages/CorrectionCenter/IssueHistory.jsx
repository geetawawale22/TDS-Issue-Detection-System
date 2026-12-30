import { useEffect, useMemo, useState } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import toast from 'react-hot-toast'
import { AlertOctagon, AlertTriangle, BadgeCheck, BadgeX, Download, History, IndianRupee, ShieldAlert, Sparkles, Wrench } from 'lucide-react'
import IssueDrawer from '@/components/Common/IssueDrawer'
import LinkedCorrectionDocs from '@/components/Common/LinkedCorrectionDocs'
import MatchSapRowsModal, {
  correctionEntryPayload, correctionIssuePayload, defaultMatchRole,
} from '@/components/Common/MatchSapRowsModal'
import NotAnIssueDialog from '@/components/Common/NotAnIssueDialog'
import correctionsService from '@/services/correctionsService'
import { correctionGroupUpdated, selectCorrectionGroups } from '@/redux/slices/issuesSlice'
import { groupMatchesIssue } from '@/utils/correctionMatching'
import SearchInput from '@/components/Common/SearchInput'
import Pagination from '@/components/Common/Pagination'
import usePager from '@/hooks/usePager'
import usePersistedState from '@/hooks/usePersistedState'
import issuesService from '@/services/issuesService'
import { getIssueTypeText } from '@/data/issueTypes'
import { createCsv } from '@/utils/csvExport'
import { formatCurrency, formatDate } from '@/utils/utils'
import './IssueHistory.css'

const PAGE_SIZE = 1000
const PAGE_SIZE_OPTIONS = [50, 100, 250, 500, 1000, 2000, 5000]
// Card downloads read every page of the card's issues, this many at a time.
const EXPORT_PAGE_SIZE = 5000

const RESOLUTION_LABELS = {
  REVERSED: 'Reversed / cancelled',
  CORRECTION_POSTED: 'Correction posted',
  NO_LONGER_FLAGGED: 'No longer flagged',
  MANUAL: 'Matched manually',
  NOT_AN_ISSUE: 'Not an issue',
}

const RESOLUTION_OPTIONS = [
  ['', 'All resolutions'],
  ...Object.entries(RESOLUTION_LABELS),
]

function formatRate(rate) {
  return rate == null ? '—' : `${Number(rate).toFixed(2)}%`
}

function DocCell({ row }) {
  return (
    <div>
      <div className="font-mono" style={{ fontSize: 12, fontWeight: 600 }}>{row.docNo}</div>
      <div className="font-mono" style={{ fontSize: 10.5, color: 'var(--color-text-muted)' }}>
        {[row.companyCode, row.fiscalYear].filter(Boolean).join(' · ')}
      </div>
    </div>
  )
}

function CorrectionDocs({ docs }) {
  if (!docs?.length) return <span style={{ color: 'var(--color-text-muted)' }}>—</span>
  return (
    <div className="issue-history-docs">
      {docs.map((doc) => (
        <span className="font-mono" key={`${doc.docNo}-${doc.link}`} title={doc.postingDate ? `Posted ${formatDate(doc.postingDate)}` : undefined}>
          {doc.docNo}{doc.tdsAmount ? ` (${formatCurrency(doc.tdsAmount)})` : ''}
        </span>
      ))}
    </div>
  )
}

function trackingStatusLabel(row) {
  if (row.status === 'resolved') return RESOLUTION_LABELS[row.resolutionType] || 'Resolved'
  return row.remainingShortfall != null ? 'Partly corrected' : 'Open'
}

/** Extra drawer section: how the issue moved across runs and what corrected it. */
// hideNote: the drawer's Manually Corrected Issues card already shows the resolution note.
function TrackingPanel({ row, hideNote = false }) {
  const fields = [
    ['Tracking Status', trackingStatusLabel(row)],
    ['First Seen', formatDate(row.firstSeenAt)],
    ['Last Seen', formatDate(row.lastSeenAt)],
    ['Runs Seen', String(row.timesSeen ?? '—')],
    ...(row.reopenedCount ? [['Reopened', `${row.reopenedCount}×`]] : []),
    ...(row.resolvedAt ? [['Resolved On', formatDate(row.resolvedAt)]] : []),
    ...(row.correctedTds != null ? [['TDS After Corrections', formatCurrency(row.correctedTds)]] : []),
    ...(row.remainingShortfall != null && row.status !== 'resolved'
      ? [[row.remainingShortfall > 0 ? 'Still Short' : 'Still Excess', formatCurrency(Math.abs(row.remainingShortfall))]]
      : []),
  ]
  const docs = row.correctionDocs || []
  return (
    <div className="issue-tracking-panel">
      <div className="issue-drawer-section-title"><History size={13} />Issue Tracking</div>
      <div className="issue-drawer-fields-card">
        {fields.map(([label, value]) => (
          <div className="issue-drawer-row" key={label}>
            <span className="issue-drawer-row-label">{label}</span>
            <span className="issue-drawer-row-value">{value}</span>
          </div>
        ))}
      </div>
      {row.resolutionNote && !hideNote && <div className="issue-drawer-desc" style={{ marginTop: 8 }}>{row.resolutionNote}</div>}

      <LinkedCorrectionDocs
        docs={docs}
        emptyText={`No correction entry found yet. A later file with a document whose Reference Document Number is ${row.docNo} will be linked here.`}
      />
    </div>
  )
}

/**
 * Issues saved across rule-engine runs. Paging, search and filters run on the
 * server, so this stays fast however many issues have been saved.
 */
// mode 'open' / 'resolved' fixes the list to one status (no Open/Resolved switch).
const MODE_TEXT = {
  open: {
    title: 'Open Issues',
    sub: 'Issues from every run that are still open. One is resolved automatically when a later run finds its reversal, a correction entry referencing it, or the document no longer raises it; it then moves to Correction Center.',
  },
  resolved: {
    title: 'Corrected / Resolved Issues',
    sub: 'Every resolved issue: resolved by a later run (reversal, correction entry referencing the document, or no longer raised) or corrected by hand (Match SAP Rows, listed in Manually Corrected Issues below). Open issues are on TDS Analysis.',
  },
  both: {
    title: 'Issue History',
    sub: 'Issues saved from every run. An issue is resolved automatically when a later run finds its reversal, a correction entry referencing it, or the document no longer raises it.',
  },
}

// Card filters for the open-issues view; each maps to list query params.
const CARD_FILTERS = {
  all: {},
  tds_deducted: { tds: 'deducted' },
  tds_not_deducted: { tds: 'not_deducted' },
  high: { severity: 'high' },
  medium: { severity: 'medium' },
  partial: { partial: true },
  new_latest: { run: 'latest' },
}

const CARD_FILTER_LABELS = {
  tds_deducted: 'TDS deducted',
  tds_not_deducted: 'TDS not deducted',
  high: 'High severity',
  medium: 'Medium severity',
  partial: 'Partly corrected',
  new_latest: 'New in latest run',
}

// File name part per card download ("Open Tax Impact" downloads every open issue, like "Open Issues").
const CARD_FILE_NAMES = {
  all: 'open-issues',
  tds_deducted: 'open-issues-tds-deducted',
  tds_not_deducted: 'open-issues-tds-not-deducted',
  high: 'open-issues-high-severity',
  medium: 'open-issues-medium-severity',
  partial: 'open-issues-partly-corrected',
  new_latest: 'open-issues-new-in-latest-run',
}

const amount = (value) => (value == null || value === '' ? '' : Number(value))

// Columns of the card downloads: the table's columns plus the tracking details.
const OPEN_ISSUE_CSV_COLUMNS = [
  { label: 'Vendor Name', value: (r) => r.vendor || '' },
  { label: 'Vendor No.', value: (r) => r.vendorId || '' },
  { label: 'PAN', value: (r) => r.vendorPan || '' },
  { label: 'Company Code', value: (r) => r.companyCode || '' },
  { label: 'Fiscal Year', value: (r) => r.fiscalYear || '' },
  { label: 'Doc No.', value: (r) => r.docNo || '' },
  { label: 'Line Item', value: (r) => r.lineItem || '' },
  { label: 'Doc Type', value: (r) => r.docType || '' },
  { label: 'Posting Date', value: (r) => (r.postingDate ? formatDate(r.postingDate) : '') },
  { label: 'Section', value: (r) => r.section || '' },
  { label: 'Profit Center', value: (r) => r.profitCenter || '' },
  { label: 'User Name', value: (r) => r.userName || '' },
  { label: 'Base Amount', value: (r) => amount(r.baseAmount) },
  { label: 'TDS Amount', value: (r) => amount(r.tdsAmount == null ? null : Math.abs(Number(r.tdsAmount) || 0)) },
  { label: 'Applied Rate (%)', value: (r) => amount(r.appliedRate) },
  { label: 'Expected Rate (%)', value: (r) => amount(r.expectedRate) },
  { label: 'Tax Impact', value: (r) => amount(r.taxImpact) },
  { label: 'Issue', value: (r) => getIssueTypeText(r) },
  { label: 'Severity', value: (r) => r.severity || '' },
  { label: 'Tracking Status', value: (r) => trackingStatusLabel(r) },
  { label: 'Still Short (+) / Excess (−)', value: (r) => amount(r.remainingShortfall) },
  { label: 'First Seen', value: (r) => (r.firstSeenAt ? formatDate(r.firstSeenAt) : '') },
  { label: 'Last Seen', value: (r) => (r.lastSeenAt ? formatDate(r.lastSeenAt) : '') },
  { label: 'Runs Seen', value: (r) => r.timesSeen ?? '' },
  { label: 'Description', value: (r) => r.description || '' },
]

// Issue tabs under the open-issue cards, as on the Issues tab (backend ISSUE_TABS
// in api/tracked_issues.py); every open issue is in exactly one.
const OPEN_ISSUE_TABS = [
  { id: 'short', label: 'Short TDS Deducted' },
  { id: 'excess', label: 'Excess TDS Deducted' },
  { id: 'not_deducted', label: 'TDS Not Deducted' },
  { id: 'ldc', label: 'TDS Not Deducted as per LDC' },
  { id: 'advance', label: 'TDS on Advance' },
  { id: 'not_applicable', label: 'TDS Deducted though Not Applicable' },
  { id: 'other', label: 'Other Issues' },
]
const OPEN_ISSUE_TAB_LABELS = new Map(OPEN_ISSUE_TABS.map((tab) => [tab.id, tab.label]))

function OpenIssueTabs({ counts, active, onChange }) {
  return (
    <div className="issues-category-tabs" role="tablist" aria-label="Open issues by category">
      {OPEN_ISSUE_TABS.map((tab) => {
        const count = Number(counts?.[tab.id] || 0)
        return (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={active === tab.id}
            className={`issues-category-tab ${active === tab.id ? 'active' : ''} ${count === 0 ? 'is-empty' : ''}`}
            onClick={() => onChange(active === tab.id ? '' : tab.id)}
            title={active === tab.id ? 'Click again to show every open issue' : undefined}
          >
            {tab.label}
            <span className="issues-category-tab-count">{count.toLocaleString()}</span>
          </button>
        )
      })}
    </div>
  )
}

function SummaryCard({ tone, icon: Icon, value, label, breakdown, active, onClick, onDownload }) {
  return (
    <div className={`issues-summary-card issues-summary-card--${tone} ${active ? 'issues-summary-card--active' : ''}`}>
      <button className="issues-summary-card-clickarea" type="button" onClick={onClick}>
        <Icon size={16} />
        <div>
          <div className="issues-summary-value">{value}</div>
          <div className="issues-summary-label">{label}</div>
          {breakdown && <div className="issues-summary-breakdown">{breakdown}</div>}
        </div>
      </button>
      {onDownload && (
        <button
          className="issues-summary-card-download"
          type="button"
          title={`Download CSV of ${label} issues`}
          aria-label={`Download ${label} CSV`}
          onClick={(event) => { event.stopPropagation(); onDownload() }}
        >
          <Download size={12} />
        </button>
      )}
    </div>
  )
}

/** Cards over every open issue (all runs); a click filters the list below, the download icon saves its issues. */
function OpenIssueCards({ summary, view, onView, onDownload }) {
  const n = (value) => Number(value || 0).toLocaleString()
  const pick = (next) => onView(view === next ? 'all' : next)
  // No download icon on a card with nothing behind it.
  const download = (card, count) => (Number(count || 0) > 0 ? () => onDownload(card) : undefined)
  return (
    <>
      <div className="issues-summary-grid issues-summary-grid--top">
        <SummaryCard tone="info" icon={ShieldAlert} value={n(summary.open)} label="Open Issues"
          breakdown={`All runs · tax impact ${formatCurrency(summary.openTaxImpact)}`}
          active={view === 'all'} onClick={() => onView('all')} onDownload={download('all', summary.open)} />
        <SummaryCard tone="success" icon={BadgeCheck} value={n(summary.openTdsDeducted)} label="TDS Deducted"
          breakdown="Open issues where some TDS was deducted"
          active={view === 'tds_deducted'} onClick={() => pick('tds_deducted')} onDownload={download('tds_deducted', summary.openTdsDeducted)} />
        <SummaryCard tone="danger" icon={BadgeX} value={n(summary.openTdsNotDeducted)} label="TDS Not Deducted"
          breakdown="Open issues with no TDS deducted"
          active={view === 'tds_not_deducted'} onClick={() => pick('tds_not_deducted')} onDownload={download('tds_not_deducted', summary.openTdsNotDeducted)} />
      </div>
      <div className="issues-summary-grid issues-summary-grid--five issues-summary-grid--split">
        <SummaryCard tone="danger" icon={AlertOctagon} value={n(summary.openHigh)} label="High Severity"
          active={view === 'high'} onClick={() => pick('high')} onDownload={download('high', summary.openHigh)} />
        <SummaryCard tone="warning" icon={AlertTriangle} value={n(summary.openMedium)} label="Medium Severity"
          active={view === 'medium'} onClick={() => pick('medium')} onDownload={download('medium', summary.openMedium)} />
        <SummaryCard tone="warning" icon={Wrench} value={n(summary.partlyCorrected)} label="Partly Corrected"
          active={view === 'partial'} onClick={() => pick('partial')} onDownload={download('partial', summary.partlyCorrected)} />
        <SummaryCard tone="info" icon={Sparkles} value={n(summary.openNewInLatestRun)} label="New in Latest Run"
          active={view === 'new_latest'} onClick={() => pick('new_latest')} onDownload={download('new_latest', summary.openNewInLatestRun)} />
        <SummaryCard tone="danger" icon={IndianRupee} value={formatCurrency(summary.openTaxImpact)} label="Open Tax Impact"
          active={false} onClick={() => onView('all')} onDownload={download('all', summary.open)} />
      </div>
    </>
  )
}

const NO_BAR_FILTERS = {}

// barFilters: optional filter bar from TDS Analysis (vendor, section, doc_type, ...); applied to cards and list.
// seenInRun: only issues that run raised (a large SAP pull's "This Upload").
export default function IssueHistory({ mode = 'both', initialStatus = 'resolved', refreshKey = null, showCards = false, barFilters = NO_BAR_FILTERS, seenInRun = null } = {}) {
  // Filters are kept for this browser tab (refresh / coming back), per list.
  const stateName = `issue-history-${mode}`
  const [cardView, setCardView] = usePersistedState(`${stateName}.card`, 'all', (v) => Boolean(CARD_FILTERS[v]))
  const [issueTab, setIssueTab] = usePersistedState(`${stateName}.tab`, '', (v) => typeof v === 'string')
  const [summary, setSummary] = useState(null)
  const [status, setStatus] = usePersistedState(`${stateName}.status`, mode === 'both' ? initialStatus : mode,
    (v) => (mode === 'both' ? typeof v === 'string' : v === mode))
  const [latestRunOnly, setLatestRunOnly] = usePersistedState(`${stateName}.latest-run`, false, (v) => typeof v === 'boolean')
  const [searchInput, setSearchInput] = usePersistedState(`${stateName}.search`, '', (v) => typeof v === 'string')
  // Starts from the saved box text, so the first load already uses it.
  const [search, setSearch] = useState(() => searchInput.trim())
  const [resolutionType, setResolutionType] = usePersistedState(`${stateName}.resolution`, '', (v) => typeof v === 'string')
  const [result, setResult] = useState({ items: [], total: 0, counts: { open: 0, resolved: 0 } })
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const [reviewRow, setReviewRow] = useState(null)
  // Line details the issue history does not keep (LDC certificate, WTax type/code,
  // sections), loaded when Review opens so the drawer matches the Issues tab.
  const [reviewDetails, setReviewDetails] = useState(null)
  // Bumped after Match SAP Rows / Not an Issue, so the list and cards reload.
  const [reloadKey, setReloadKey] = useState(0)
  const dispatch = useDispatch()
  const correctionGroups = useSelector(selectCorrectionGroups)
  // Match SAP Rows: the issue being matched, the search over saved SAP lines and the ticked rows (id -> row).
  const [matchIssue, setMatchIssue] = useState(null)
  const [matchMethod, setMatchMethod] = useState('DIFFERENCE_ONLY')
  const [matchRemarks, setMatchRemarks] = useState('')
  const [matchSearch, setMatchSearch] = useState('')
  const [matchResult, setMatchResult] = useState({ items: [], total: 0 })
  const [matchPicked, setMatchPicked] = useState({})
  const [matchRoles, setMatchRoles] = useState({})
  const [matchSaving, setMatchSaving] = useState(false)
  const [notAnIssueTarget, setNotAnIssueTarget] = useState(null)
  const [notAnIssueSaving, setNotAnIssueSaving] = useState(false)
  // Company code and financial year picked in the app header.
  const companyCode = useSelector((state) => state.app.selectedCompanyCode) || ''
  const financialYear = useSelector((state) => state.app.financialYear) || ''
  const barFilterKey = JSON.stringify(barFilters)
  // Page and rows per page, kept across a refresh. The page belongs to the
  // filters it was picked under: any other filter / search / company / FY
  // shows page 1, so no effect has to reset it (one running on load would wipe
  // the saved page).
  const pager = usePager(`issue-history-${mode}`, {
    defaultPageSize: PAGE_SIZE,
    resetKey: JSON.stringify([status, search, resolutionType, latestRunOnly, seenInRun, cardView, issueTab, companyCode, financialYear, barFilterKey]),
  })
  const { page, pageSize, setPage } = pager

  useEffect(() => {
    if (!showCards) return undefined
    let cancelled = false
    issuesService.getTrackedIssueSummary({ companyCode, financialYear, barFilters: JSON.parse(barFilterKey) })
      .then((data) => { if (!cancelled) setSummary(data) })
      .catch(() => { if (!cancelled) setSummary(null) })
    return () => { cancelled = true }
  }, [showCards, refreshKey, reloadKey, companyCode, financialYear, barFilterKey])

  useEffect(() => {
    setReviewDetails(null)
    if (!reviewRow?.id) return undefined
    let cancelled = false
    issuesService.getTrackedIssueDetails(reviewRow.id)
      .then((data) => { if (!cancelled) setReviewDetails(data) })
      .catch(() => { if (!cancelled) setReviewDetails({}) })
    return () => { cancelled = true }
  }, [reviewRow?.id])

  // Wait for typing to pause before asking the server.
  useEffect(() => {
    const timer = setTimeout(() => {
      setSearch(searchInput.trim())
    }, 300)
    return () => clearTimeout(timer)
  }, [searchInput])

  useEffect(() => {
    let cancelled = false
    setLoading(true)
    setError('')
    issuesService.getTrackedIssues({
      status,
      search,
      resolutionType: status === 'resolved' ? resolutionType : '',
      run: latestRunOnly ? 'latest' : '',
      seenInRun,
      ...CARD_FILTERS[cardView],
      issueTab: showCards ? issueTab : '',
      page,
      pageSize,
      companyCode,
      financialYear,
      barFilters: JSON.parse(barFilterKey),
    })
      .then((data) => { if (!cancelled) setResult(data) })
      .catch((err) => { if (!cancelled) setError(err.message || 'Could not load issue history') })
      .finally(() => { if (!cancelled) setLoading(false) })
    return () => { cancelled = true }
  }, [status, search, resolutionType, latestRunOnly, seenInRun, cardView, issueTab, showCards, page, pageSize, refreshKey, reloadKey, companyCode, financialYear, barFilterKey])

  // Match SAP Rows searches the SAP lines saved from every run (the issue may come from an older run).
  useEffect(() => {
    if (!matchIssue) return undefined
    let cancelled = false
    const timer = setTimeout(() => {
      issuesService.getMatchRows({ q: matchSearch.trim(), companyCode: matchIssue.companyCode, excludeDoc: matchIssue.docNo })
        .then((data) => { if (!cancelled) setMatchResult(data) })
        .catch(() => { if (!cancelled) setMatchResult({ items: [], total: 0 }) })
    }, 300)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [matchIssue, matchSearch])

  const matchSelectedIds = useMemo(() => new Set(Object.keys(matchPicked)), [matchPicked])
  // Ticked rows stay listed (and counted) when a new search no longer finds them.
  const matchRows = useMemo(() => {
    const shown = new Set(matchResult.items.map((row) => row.id))
    return [...Object.values(matchPicked).filter((row) => !shown.has(row.id)), ...matchResult.items]
  }, [matchResult, matchPicked])

  function openSapMatch(issue) {
    setMatchIssue(issue)
    setMatchMethod('DIFFERENCE_ONLY')
    setMatchRemarks('')
    setMatchSearch(String(issue.vendorId || issue.vendor || issue.docNo || ''))
    setMatchResult({ items: [], total: 0 })
    setMatchPicked({})
    setMatchRoles({})
  }

  function toggleMatchRow(rowId) {
    const picked = { ...matchPicked }
    const roles = { ...matchRoles }
    if (picked[rowId]) {
      delete picked[rowId]
      delete roles[rowId]
    } else {
      const row = matchRows.find((candidate) => candidate.id === rowId)
      if (!row) return
      roles[rowId] = defaultMatchRole(matchMethod, roles, new Set(Object.keys(picked)))
      picked[rowId] = row
    }
    setMatchPicked(picked)
    setMatchRoles(roles)
  }

  // A new method offers different roles: re-assign ticked rows (first one reverses for Full Reversal).
  function changeMatchMethod(method) {
    setMatchMethod(method)
    const roles = {}
    Object.keys(matchPicked).forEach((id) => {
      roles[id] = defaultMatchRole(method, roles, new Set(Object.keys(roles)))
    })
    setMatchRoles(roles)
  }

  // After a save the issue is resolved: close the drawer and reload the list and cards.
  function afterResolved(group) {
    dispatch(correctionGroupUpdated(group))
    setReviewRow(null)
    setReloadKey((key) => key + 1)
  }

  async function saveSapMatch() {
    if (!matchIssue || matchSaving || matchSelectedIds.size === 0) return
    setMatchSaving(true)
    try {
      const group = await correctionsService.create({
        issue: correctionIssuePayload(matchIssue),
        method: matchMethod,
        remarks: matchRemarks,
        entries: Object.values(matchPicked).map((row) => correctionEntryPayload(row, matchRoles[row.id] || defaultMatchRole(matchMethod, {}, new Set()))),
      })
      toast.success(`SAP rows matched · ${group.groupId}`)
      setMatchIssue(null)
      afterResolved(group)
    } catch (err) {
      toast.error(err.message || 'Could not save the matched rows')
    } finally {
      setMatchSaving(false)
    }
  }

  async function confirmNotAnIssue(reason) {
    if (!notAnIssueTarget || notAnIssueSaving) return
    setNotAnIssueSaving(true)
    try {
      const group = await correctionsService.markNotAnIssue({ issue: correctionIssuePayload(notAnIssueTarget), reason })
      toast.success(`Marked as not an issue · ${group.groupId}`)
      setNotAnIssueTarget(null)
      afterResolved(group)
    } catch (err) {
      toast.error(err.message || 'Could not mark the issue as not an issue')
    } finally {
      setNotAnIssueSaving(false)
    }
  }

  const reviewGroups = useMemo(
    () => (reviewRow ? correctionGroups.filter((group) => groupMatchesIssue(group, reviewRow)) : []),
    [correctionGroups, reviewRow],
  )

  function changeCardView(next) {
    setCardView(next)
    if (next === 'new_latest') setLatestRunOnly(false)
  }

  function changeIssueTab(next) {
    setIssueTab(next)
  }

  function changeStatus(next) {
    setStatus(next)
  }

  // A card's download: every open issue behind its number (company / FY and the
  // filter bar, like the count), read page by page - not only the page on screen.
  const [downloading, setDownloading] = useState(false)
  async function downloadCard(card) {
    if (downloading) return
    setDownloading(true)
    const toastId = toast.loading('Preparing download…')
    try {
      const csv = createCsv(OPEN_ISSUE_CSV_COLUMNS)
      let done = 0
      for (let next = 1; ; next += 1) {
        const data = await issuesService.getTrackedIssues({
          status: 'open',
          ...CARD_FILTERS[card],
          page: next,
          pageSize: EXPORT_PAGE_SIZE,
          companyCode,
          financialYear,
          barFilters: JSON.parse(barFilterKey),
        })
        csv.add(data.items)
        done += data.items.length
        if (data.items.length < EXPORT_PAGE_SIZE || done >= data.total) {
          if (done === 0) {
            toast('No issues to download', { id: toastId })
            return
          }
          break
        }
        toast.loading(`Preparing download… ${done.toLocaleString()} of ${data.total.toLocaleString()} issues`, { id: toastId })
      }
      const scope = [companyCode, String(financialYear).replace(/\s+/g, '')].filter(Boolean).join('-')
      csv.download(`${CARD_FILE_NAMES[card]}${scope ? `-${scope}` : ''}.csv`)
      toast.success(`Downloaded ${done.toLocaleString()} issues`, { id: toastId })
    } catch (err) {
      toast.error(err.message || 'Could not prepare the download', { id: toastId })
    } finally {
      setDownloading(false)
    }
  }

  const isResolved = status === 'resolved'

  return (
    <>
    {showCards && summary && <OpenIssueCards summary={summary} view={cardView} onView={changeCardView} onDownload={downloadCard} />}
    {showCards && summary?.openByIssueTab && <OpenIssueTabs counts={summary.openByIssueTab} active={issueTab} onChange={changeIssueTab} />}
    <div className="table-card issue-history-card">
      <div className="table-card-header">
        <div>
          <div className="table-card-title">
            <History size={15} />{MODE_TEXT[mode].title}
            {mode !== 'both' && <span className="issue-history-count">{(result.counts?.[status] ?? 0).toLocaleString()}</span>}
          </div>
          <div className="table-card-sub">{MODE_TEXT[mode].sub}</div>
          {cardView !== 'all' && (
            <div className="issue-history-card-filter">
              Showing: {CARD_FILTER_LABELS[cardView]}
              <button type="button" onClick={() => changeCardView('all')}>Clear</button>
            </div>
          )}
          {showCards && issueTab && (
            <div className="issue-history-card-filter">
              Showing: {OPEN_ISSUE_TAB_LABELS.get(issueTab)}
              <button type="button" onClick={() => changeIssueTab('')}>Clear</button>
            </div>
          )}
        </div>
      </div>

      <div className="issue-history-toolbar">
        {mode === 'both' && <div className="issue-history-tabs" role="tablist">
          <button type="button" role="tab" aria-selected={!isResolved}
            className={`issue-history-tab ${!isResolved ? 'active' : ''}`} onClick={() => changeStatus('open')}>
            Open <strong>{(result.counts?.open ?? 0).toLocaleString()}</strong>
          </button>
          <button type="button" role="tab" aria-selected={isResolved}
            className={`issue-history-tab ${isResolved ? 'active' : ''}`} onClick={() => changeStatus('resolved')}>
            Resolved <strong>{(result.counts?.resolved ?? 0).toLocaleString()}</strong>
          </button>
        </div>}
        <SearchInput
          wrapperClassName="search-input--fill"
          value={searchInput}
          onChange={setSearchInput}
          placeholder="Search document no. / vendor / PAN"
        />
        <select className="filter-select" value={latestRunOnly ? 'latest' : ''}
          title="Latest run: open issues first raised by it, or issues it resolved"
          onChange={(event) => setLatestRunOnly(event.target.value === 'latest')}>
          <option value="">All runs</option>
          <option value="latest">{isResolved ? 'Resolved in latest run' : 'New in latest run'}</option>
        </select>
        {isResolved && (
          <select className="filter-select" value={resolutionType}
            onChange={(event) => setResolutionType(event.target.value)}>
            {RESOLUTION_OPTIONS.map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        )}
      </div>

      <div className="data-table-wrapper">
        <table className="data-table issue-history-table">
          <thead>
            <tr>
              <th>#</th>
              <th>Vendor Name</th>
              <th>Vendor No.</th>
              <th>PAN</th>
              <th>Doc No.</th>
              <th>Doc Type</th>
              <th>Posting Date</th>
              <th>Section</th>
              <th>Profit Center</th>
              <th>User Name</th>
              <th>Local Amt</th>
              <th>Base Amt</th>
              <th>TDS (₹)</th>
              <th>Rate (Applied → Expected)</th>
              <th>Tax Impact</th>
              <th>Issue</th>
              <th>First Seen</th>
              {isResolved && (
                <>
                  <th>Resolution</th>
                  <th>Correction Docs</th>
                  <th>Resolved On</th>
                </>
              )}
              <th aria-label="Review" />
            </tr>
          </thead>
          <tbody>
            {result.items.map((row, index) => (
              <tr key={row.id} className="data-table-row-clickable" onClick={() => setReviewRow(row)}>
                <td className="issue-history-muted">{((page - 1) * pageSize + index + 1).toLocaleString()}</td>
                <td className="issue-history-vendor">{row.vendor}</td>
                <td className="font-mono issue-history-small">{row.vendorId || '—'}</td>
                <td className="font-mono issue-history-small">{row.vendorPan || '—'}</td>
                <td><DocCell row={row} /></td>
                <td className="font-mono issue-history-small">{row.docType || '—'}</td>
                <td className="issue-history-small">{row.postingDate ? formatDate(row.postingDate) : '—'}</td>
                <td className="font-mono issue-history-small">{row.section || '—'}</td>
                <td className="font-mono issue-history-small">{row.profitCenter || '—'}</td>
                <td className="font-mono issue-history-small">{row.userName || '—'}</td>
                <td className="font-mono issue-history-small issue-history-num">{row.localAmount != null ? formatCurrency(row.localAmount) : '—'}</td>
                <td className="font-mono issue-history-small issue-history-num">{row.baseAmount != null ? formatCurrency(row.baseAmount) : '—'}</td>
                <td className="font-mono issue-history-small issue-history-num">{formatCurrency(Math.abs(Number(row.tdsAmount) || 0))}</td>
                <td className="font-mono issue-history-small">{formatRate(row.appliedRate)} → {formatRate(row.expectedRate)}</td>
                <td className="font-mono issue-history-small issue-history-num">{formatCurrency(row.taxImpact)}</td>
                <td>
                  <span className={`issue-history-pill issue-history-pill--${row.severity === 'high' ? 'open' : 'partial'}`} title={row.description || undefined}>
                    {getIssueTypeText(row)}
                  </span>
                </td>
                <td className="issue-history-small">{formatDate(row.firstSeenAt)}</td>
                {isResolved ? (
                  <>
                    <td>
                      <span className="issue-history-pill" title={row.resolutionNote || undefined}>
                        {RESOLUTION_LABELS[row.resolutionType] || row.resolutionType || '—'}
                      </span>
                    </td>
                    <td><CorrectionDocs docs={row.correctionDocs} /></td>
                    <td className="issue-history-small">{formatDate(row.resolvedAt)}</td>
                  </>
                ) : null}
                <td>
                  <button className="issue-history-review-btn" type="button" onClick={(event) => { event.stopPropagation(); setReviewRow(row) }}>Review</button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        {!loading && !error && result.items.length === 0 && (
          <div className="empty-state">
            <div className="empty-state-title">{isResolved ? 'No resolved issues yet' : 'No open issues'}</div>
            <div className="empty-state-desc">
              {search ? 'Nothing matches this search.' : 'Issues appear here after a file is analysed; later runs resolve them.'}
            </div>
          </div>
        )}
        {error && <div className="empty-state"><div className="empty-state-desc">{error}</div></div>}
      </div>

      <Pagination
        className="issue-history-pager"
        page={page}
        pageSize={pageSize}
        total={result.total || 0}
        onPageChange={setPage}
        onPageSizeChange={pager.setPageSize}
        pageSizeOptions={PAGE_SIZE_OPTIONS}
        disabled={loading}
        hideWhenSingle={false}
        summary={loading ? 'Loading…' : `${(result.total || 0).toLocaleString('en-IN')} issue${result.total === 1 ? '' : 's'}`}
      />

      <IssueDrawer
        open={Boolean(reviewRow)}
        onClose={() => setReviewRow(null)}
        issue={reviewRow ? {
          ...(reviewDetails || {}),
          ...reviewRow,
          id: `${reviewRow.docNo}${reviewRow.lineItem ? ` · Line ${reviewRow.lineItem}` : ''}`,
          plainEnglish: reviewRow.description,
          severity: reviewRow.severity || 'medium',
        } : null}
        resolvedNote={reviewRow?.status === 'resolved' ? reviewRow.resolutionNote : null}
        correctionGroups={reviewGroups}
        onMatchSapRows={reviewRow?.status === 'resolved' ? null : openSapMatch}
        onNotAnIssue={reviewRow?.status === 'resolved' ? null : setNotAnIssueTarget}
      >
        {reviewRow && <TrackingPanel row={reviewRow} hideNote={reviewGroups.length > 0} />}
      </IssueDrawer>

      <MatchSapRowsModal
        issue={matchIssue}
        rows={matchRows}
        matchCount={Math.max(matchResult.total, matchRows.length)}
        saving={matchSaving}
        selectedIds={matchSelectedIds}
        roles={matchRoles}
        method={matchMethod}
        remarks={matchRemarks}
        search={matchSearch}
        onSearch={setMatchSearch}
        onToggle={toggleMatchRow}
        onRoleChange={(rowId, role) => setMatchRoles((prev) => ({ ...prev, [rowId]: role }))}
        onMethodChange={changeMatchMethod}
        onRemarksChange={setMatchRemarks}
        onClose={() => setMatchIssue(null)}
        onSave={saveSapMatch}
        subtitle="Resolve issue from saved SAP entries"
        emptyText="No saved SAP rows match the search."
      />

      <NotAnIssueDialog
        key={notAnIssueTarget?.id || 'none'}
        issue={notAnIssueTarget}
        saving={notAnIssueSaving}
        onClose={() => setNotAnIssueTarget(null)}
        onConfirm={confirmNotAnIssue}
      />
    </div>
    </>
  )
}
