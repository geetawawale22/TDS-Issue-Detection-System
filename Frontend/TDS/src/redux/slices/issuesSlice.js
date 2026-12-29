import { createSlice, current, isDraft } from '@reduxjs/toolkit'
import { clearCachedUpload, readCachedUpload, writeCachedUpload } from '@/utils/uploadCache'
import {
  deriveIssuesByType,
  deriveIssuesBySection,
  deriveTopVendors,
  deriveDashboardKpis,
  deriveMonthlyTrend,
  deriveSectionMonthlyTrend,
  topVendorRows,
} from '@/utils/liveAnalytics'
import { formatDate, getFinancialYear } from '@/utils/utils'
import {
  findCorrectionForIssue,
  stripLeadingZeros,
  groupMatchesIssue,
  groupOriginalLine,
  indexCorrectionGroups,
  isActiveCorrection,
  sameDocumentLine,
} from '@/utils/correctionMatching'

const LAST_UPLOAD_STORAGE_KEY = 'tds_last_upload_results'
const LDC_UTILIZATION_STORAGE_KEY = 'tds_ldc_utilization_results'
const LAST_UPLOAD_SCHEMA_VERSION = 6
// localStorage holds ~5 MB per origin and an upload row serialises to 1–2 KB,
// so anything past this many rows can never be saved. Skipping the attempt
// avoids stringifying tens of MB on every upload and correction.
const LAST_UPLOAD_MAX_ROWS = 10000


// Drop correction flags the register no longer backs. A manual (MANUAL)
// resolution exists only because of a correction group, so without an active
// group the issue is open again; any other saved resolution still stands.
function stripCorrection(issue) {
  if (!issue.correctionGroupId) return issue
  const {
    correctionGroupId, correctionMethod, correctionStatus, isMatchedSapCorrection, ...rest
  } = issue
  const keptResolution = rest.resolutionType && !USER_RESOLUTIONS.has(rest.resolutionType)
  return { ...rest, status: keptResolution ? 'resolved' : 'open' }
}

// Resolutions a user made; each exists only while its correction group is active.
const USER_RESOLUTIONS = new Set(['MANUAL', 'NOT_AN_ISSUE'])

function notAnIssueNote(group) {
  const who = group.createdBy?.name || 'a user'
  const when = group.createdAt ? ` on ${formatDate(group.createdAt)}` : ''
  return `Not an issue — marked by ${who}${when}: ${group.remarks || 'no reason given'} (${group.groupId})`
}

// Active "Not an issue" groups: their issues are resolved and a row whose
// issues are all resolved now counts as passed (as the server does).
function applyNotAnIssue(state, groups = []) {
  const byDoc = new Map()
  groups.filter((group) => group.method === 'NOT_AN_ISSUE' && isActiveCorrection(group)).forEach((group) => {
    const doc = stripLeadingZeros(group.originalDocumentNumber)
    if (doc) byDoc.set(doc, [...(byDoc.get(doc) || []), group])
  })
  if (!byDoc.size) return false
  const groupFor = (item) => (byDoc.get(stripLeadingZeros(item?.docNo)) || []).find((group) => groupMatchesIssue(group, item))

  const marked = new Map()  // rowIndex -> severity of the issue marked on it
  const markedLines = []    // lines of marked issues without a rowIndex (older uploads)
  state.uploadedIssues = state.uploadedIssues.map((issue) => {
    const group = groupFor(issue)
    if (!group) return issue
    if (issue.rowIndex != null) marked.set(issue.rowIndex, issue.severity)
    else markedLines.push({ group, severity: issue.severity })
    return issue.resolutionType === 'NOT_AN_ISSUE'
      ? issue
      : { ...issue, status: 'resolved', resolutionType: 'NOT_AN_ISSUE', resolutionNote: notAnIssueNote(group) }
  })
  const rows = state.uploadMeta?.validationRows
  if (!rows) return true
  const openIssues = state.uploadedIssues.filter((issue) => issue.status !== 'resolved')
  const openRows = new Set(openIssues.map((issue) => issue.rowIndex).filter((index) => index != null))
  let changed = false
  const nextRows = rows.map((row) => {
    if (row.status !== 'issue') return row
    let severity
    let group
    if (row.rowIndex != null && marked.has(row.rowIndex)) {
      if (openRows.has(row.rowIndex)) return row
      severity = marked.get(row.rowIndex)
      group = groupFor(row)
    } else {
      const hit = markedLines.find((line) => sameDocumentLine(groupOriginalLine(line.group), row))
      if (!hit || openIssues.some((issue) => issue.rowIndex == null && sameDocumentLine(issue, row))) return row
      severity = hit.severity
      group = hit.group
    }
    if (!group) return row
    changed = true
    return {
      ...row,
      status: 'passed',
      originalReason: row.reason,
      originalSeverity: severity,
      reason: notAnIssueNote(group),
      resolutionType: 'NOT_AN_ISSUE',
    }
  })
  if (changed) state.uploadMeta.validationRows = nextRows
  return true
}

function applyCorrectionRegisterToIssues(issues = [], correctionGroups = []) {
  const index = indexCorrectionGroups(correctionGroups.filter(isActiveCorrection))
  return issues.map((cachedIssue) => {
    const issue = stripCorrection(cachedIssue)
    const match = findCorrectionForIssue(index, issue)
    if (!match) return issue
    return {
      ...issue,
      status: 'resolved',
      correctionGroupId: match.group.groupId,
      correctionMethod: match.group.method,
      correctionStatus: match.group.status,
      ...(match.isCorrectionRow ? { isMatchedSapCorrection: true } : {}),
    }
  })
}

// After a group is undone or rejected, reopen what its manual resolution
// closed in the upload on screen (issues and their SAP rows).
function reopenForCorrection(state, group) {
  state.uploadedIssues = state.uploadedIssues.map((issue) => (
    issue.status === 'resolved' && USER_RESOLUTIONS.has(issue.resolutionType) && groupMatchesIssue(group, issue)
      ? { ...issue, status: 'open', resolutionType: null, resolutionNote: null }
      : issue
  ))
  const rows = state.uploadMeta?.validationRows
  if (!rows) return
  const original = groupOriginalLine(group)
  state.uploadMeta.validationRows = rows.map((row) => {
    if (!sameDocumentLine(original, row)) return row
    const matchedBack = row.status === 'corrected' && row.resolutionType === 'MANUAL'
    // "Not an issue" moved the row to Passed; undoing it puts the row back under Issues.
    const notAnIssueBack = row.status === 'passed' && row.resolutionType === 'NOT_AN_ISSUE'
    if (!matchedBack && !notAnIssueBack) return row
    const { originalSeverity, ...rest } = row
    return {
      ...(notAnIssueBack ? rest : row),
      status: 'issue',
      reason: row.originalReason || row.reason,
      resolutionType: null,
      correctionDocs: null,
    }
  })
}

function upsertCorrectionGroup(groups = [], group) {
  const others = groups.filter((existing) => existing.id !== group.id)
  return [group, ...others]
}

function readLastUpload() {
  if (typeof window === 'undefined') return null
  try {
    const raw = window.localStorage.getItem(LAST_UPLOAD_STORAGE_KEY)
    if (!raw) return null
    const parsed = JSON.parse(raw)
    if (!Array.isArray(parsed.uploadedIssues)) return null
    if (parsed.schemaVersion !== LAST_UPLOAD_SCHEMA_VERSION) return null
    return parsed
  } catch {
    return null
  }
}

function saveLastUpload(state) {
  if (typeof window === 'undefined') return
  try {
    window.localStorage.setItem(LDC_UTILIZATION_STORAGE_KEY, JSON.stringify({
      ldcUtilization: state.uploadMeta?.ldcUtilization || [],
    }))
  } catch {
    // LDC utilization is a small convenience cache; upload analysis remains the source of truth.
  }
  // Reducers pass an Immer draft, which is revoked once the reducer returns;
  // snapshot it so the async IndexedDB write below still has the data.
  const snapshot = isDraft(state) ? current(state) : state
  const payload = {
    schemaVersion: LAST_UPLOAD_SCHEMA_VERSION,
    uploadedIssues: snapshot.uploadedIssues,
    uploadMeta: snapshot.uploadMeta,
  }
  const rowCount = (payload.uploadedIssues?.length || 0)
    + (payload.uploadMeta?.validationRows?.length || 0)
    + (payload.uploadMeta?.caseLedger?.length || 0)
  if (rowCount <= LAST_UPLOAD_MAX_ROWS) {
    try {
      window.localStorage.setItem(LAST_UPLOAD_STORAGE_KEY, JSON.stringify(payload))
      clearCachedUpload()
      return
    } catch {
      // Over the localStorage quota after all; fall through to IndexedDB.
    }
  }
  // Too large for localStorage: keep it in IndexedDB so a reload or the
  // session-expired redirect doesn't blank the page.
  window.localStorage.removeItem(LAST_UPLOAD_STORAGE_KEY)
  writeCachedUpload(payload)
}

function clearLastUpload() {
  if (typeof window === 'undefined') return
  window.localStorage.removeItem(LAST_UPLOAD_STORAGE_KEY)
  window.localStorage.removeItem(LDC_UTILIZATION_STORAGE_KEY)
  clearCachedUpload()
}

/** Large uploads live in IndexedDB; read them back once the app has started. */
export async function readCachedLastUpload() {
  const cached = await readCachedUpload()
  if (!cached || !Array.isArray(cached.uploadedIssues)) return null
  if (cached.schemaVersion !== LAST_UPLOAD_SCHEMA_VERSION) return null
  return cached
}


function readLastLdcUtilization() {
  if (typeof window === 'undefined') return []
  try {
    const parsed = JSON.parse(window.localStorage.getItem(LDC_UTILIZATION_STORAGE_KEY) || 'null')
    return Array.isArray(parsed?.ldcUtilization) ? parsed.ldcUtilization : []
  } catch {
    return []
  }
}

const lastUpload = readLastUpload()

// Filter bars of TDS Analysis and the Dashboard, kept for this browser tab so a
// refresh keeps them (store.js saves them on change). "tds." prefix: cleared
// on sign-out (utils/clearUserData.js).
export const SAVED_FILTERS_KEY = 'tds.state.issue-filters'
export const FILTER_FIELDS = [
  'searchQuery', 'vendorFilter', 'sectionFilter', 'severityFilter', 'statusFilter',
  'issueTypeFilter', 'profitCenterFilter', 'issueDateFromFilter', 'issueDateToFilter',
  'dashboardDateFromFilter', 'dashboardDateToFilter', 'dashboardMonthFilter',
  'dashboardVendorCodeFilter', 'dashboardVendorNameFilter', 'dashboardSectionFilter',
  'dashboardIssueTypeFilter', 'dashboardTdsDeductionFilter', 'dashboardSearchFilter',
]

function readSavedFilters() {
  if (typeof window === 'undefined') return {}
  try {
    const saved = JSON.parse(window.sessionStorage.getItem(SAVED_FILTERS_KEY) || 'null')
    if (!saved || typeof saved !== 'object') return {}
    // Only known fields, each a string or a list (multi-select) as the bars set them.
    return Object.fromEntries(FILTER_FIELDS
      .filter((field) => typeof saved[field] === 'string' || Array.isArray(saved[field]))
      .map((field) => [field, saved[field]]))
  } catch {
    return {}
  }
}
const initialState = {
  searchQuery:     '',
  vendorFilter:    'all',
  sectionFilter:   'all',
  severityFilter:  'all',
  statusFilter:    'all',
  issueTypeFilter: 'all',
  profitCenterFilter: 'all',
  issueDateFromFilter: '',
  issueDateToFilter:   '',
  dashboardDateFromFilter:   '',
  dashboardDateToFilter:     '',
  dashboardMonthFilter:      '',
  dashboardVendorCodeFilter: 'all',
  dashboardVendorNameFilter: 'all',
  dashboardSectionFilter:    'all',
  dashboardIssueTypeFilter:  'all',
  dashboardTdsDeductionFilter: 'all',
  // Free text from the Dashboard search box: doc no, vendor code / name, PAN, section, issue type.
  dashboardSearchFilter: '',
  // Filters picked earlier in this browser tab replace the defaults above.
  ...readSavedFilters(),
  // Saved issues of every run (tracked_issues) as the Dashboard shows them:
  // { cells, topVendors } added up on the server under the Dashboard filters.
  // null until loaded; the Dashboard then falls back to the latest upload's issues.
  trackedDashboard: null,
  // Dropdowns and open issue count for one company / FY: { scope, vendors, sections, open }.
  trackedOptions: null,
  selectedIssueId: null,
  drawerOpen:      false,

  dataSource: lastUpload ? 'upload' : 'empty',
  // Correction flags are re-applied once the register loads from the backend.
  uploadedIssues: lastUpload?.uploadedIssues || [],
  uploadMeta: lastUpload?.uploadMeta || null,
  correctionGroups: [],
  correctionGroupsLoaded: false,
  uploadStatus: 'idle',
  uploadProgress: 0,
  uploadError: null,
}

const issuesSlice = createSlice({
  name: 'issues',
  initialState,
  reducers: {
    setTrackedDashboard: (state, action) => {
      const data = action.payload
      state.trackedDashboard = data && {
        // Shaped like issues (see cellCount in liveAnalytics); mid-month, so no time zone moves it.
        cells: (data.cells || []).map(({ month, count, ...cell }) => ({ ...cell, date: month ? `${month}-15` : null, cellCount: count })),
        topVendors: data.topVendors || [],
      }
    },
    setTrackedOptions: (state, action) => {
      const { vendors = [], ...options } = action.payload
      state.trackedOptions = {
        ...options,
        vendors: vendors.map(({ vendorCode, supplierNames }) => ({ vendorCode, supplierName: supplierLabel(supplierNames) })),
      }
    },
    setSearchQuery:    (state, action) => { state.searchQuery     = action.payload },
    setVendorFilter:   (state, action) => { state.vendorFilter    = action.payload },
    setSectionFilter:  (state, action) => { state.sectionFilter   = action.payload },
    setSeverityFilter: (state, action) => { state.severityFilter  = action.payload },
    setStatusFilter:   (state, action) => { state.statusFilter    = action.payload },
    setIssueTypeFilter:(state, action) => { state.issueTypeFilter = action.payload },
    setProfitCenterFilter: (state, action) => { state.profitCenterFilter = action.payload },
    setIssueDateRange: (state, action) => {
      state.issueDateFromFilter = action.payload.from
      state.issueDateToFilter = action.payload.to
    },
    // Date range and Month are one filter: setting one clears the other.
    setDashboardDateFromFilter:   (state, action) => { state.dashboardDateFromFilter   = action.payload; state.dashboardMonthFilter = '' },
    setDashboardDateToFilter:     (state, action) => { state.dashboardDateToFilter     = action.payload; state.dashboardMonthFilter = '' },
    setDashboardMonthFilter:      (state, action) => {
      state.dashboardMonthFilter = action.payload
      state.dashboardDateFromFilter = ''
      state.dashboardDateToFilter = ''
    },
    setDashboardVendorCodeFilter: (state, action) => { state.dashboardVendorCodeFilter = action.payload },
    setDashboardVendorNameFilter: (state, action) => { state.dashboardVendorNameFilter = action.payload },
    setDashboardSectionFilter:    (state, action) => { state.dashboardSectionFilter    = action.payload },
    setDashboardIssueTypeFilter:  (state, action) => { state.dashboardIssueTypeFilter  = action.payload },
    setDashboardTdsDeductionFilter: (state, action) => { state.dashboardTdsDeductionFilter = action.payload },
    setDashboardSearchFilter:     (state, action) => { state.dashboardSearchFilter     = action.payload },
    openDrawer:       (state, action) => { state.selectedIssueId = action.payload; state.drawerOpen = true },
    closeDrawer:      (state)         => { state.drawerOpen      = false },
    resetFilters:     (state)         => {
      state.searchQuery = ''; state.vendorFilter = 'all'; state.sectionFilter = 'all';
      state.severityFilter = 'all'; state.statusFilter = 'all';
      state.issueTypeFilter = 'all';
      state.issueDateFromFilter = ''; state.issueDateToFilter = '';
      state.profitCenterFilter = 'all';
    },
    resetDashboardFilters: (state) => {
      state.dashboardDateFromFilter = ''
      state.dashboardDateToFilter = ''
      state.dashboardMonthFilter = ''
      state.dashboardVendorCodeFilter = 'all'
      state.dashboardVendorNameFilter = 'all'
      state.dashboardSectionFilter = 'all'
      state.dashboardIssueTypeFilter = 'all'
      state.dashboardTdsDeductionFilter = 'all'
      state.dashboardSearchFilter = ''
    },

    uploadStarted: (state) => {
      state.uploadStatus = 'uploading'
      state.uploadProgress = 0
      state.uploadError = null
    },
    uploadProgress: (state, action) => {
      state.uploadProgress = action.payload
      if (action.payload >= 100) state.uploadStatus = 'processing'
    },
    uploadSucceeded: (state, action) => {
      const payload = action.payload
      state.dataSource = 'upload'
      // The API sends the issue message once as `description`; the UI also reads it as `plainEnglish`.
      const issues = (payload.issues || []).map((issue) => (
        issue.plainEnglish === undefined ? { ...issue, plainEnglish: issue.description } : issue
      ))
      state.uploadedIssues = applyCorrectionRegisterToIssues(issues, state.correctionGroups || [])
      state.uploadMeta = {
        uploadId: payload.uploadId,
        fileName: payload.fileName,
        companyCode: payload.companyCode,
        stats: payload.stats,
        vendors: payload.vendors || [],
        sections: payload.sections || [],
        thresholdVendors: payload.thresholdVendors || [],
        ldcUtilization: payload.ldcUtilization || [],
        tdsCases: payload.tdsCases || [],
        caseStats: payload.caseStats || {},
        caseLedger: payload.caseLedger || [],
        validationRows: payload.validationRows || [],
        unrecognizedColumns: payload.unrecognizedColumns || [],
        errors: payload.errors || [],
        // Comparison with earlier runs (new / resolved since last run), see tracked_issues.
        tracking: payload.tracking || null,
        // Large SAP data API pull: only totals here; its issues and lines are read from the server.
        serverOnly: Boolean(payload.serverOnly),
      }
      state.uploadStatus = 'ready'
      state.uploadProgress = 100
      state.uploadError = null
      state.selectedIssueId = null
      state.drawerOpen = false
      state.searchQuery = ''
      state.vendorFilter = 'all'
      state.sectionFilter = 'all'
      state.severityFilter = 'all'
      state.statusFilter = 'all'
      state.issueTypeFilter = 'all'
      state.issueDateFromFilter = ''
      state.issueDateToFilter = ''
      state.profitCenterFilter = 'all'
      state.dashboardDateFromFilter = ''
      state.dashboardDateToFilter = ''
      state.dashboardMonthFilter = ''
      state.dashboardVendorCodeFilter = 'all'
      state.dashboardVendorNameFilter = 'all'
      state.dashboardSectionFilter = 'all'
      state.dashboardIssueTypeFilter = 'all'
      state.dashboardTdsDeductionFilter = 'all'
      state.dashboardSearchFilter = ''
      saveLastUpload(state)
    },
    // Register loaded from the backend: re-apply it to the upload on screen.
    setCorrectionGroups: (state, action) => {
      state.correctionGroups = action.payload || []
      state.correctionGroupsLoaded = true
      state.uploadedIssues = applyCorrectionRegisterToIssues(state.uploadedIssues, state.correctionGroups)
      applyNotAnIssue(state, state.correctionGroups)
    },
    // A group was saved, undone, approved or rejected (server response).
    correctionGroupUpdated: (state, action) => {
      const group = action.payload
      if (!group?.id) return
      state.correctionGroups = upsertCorrectionGroup(state.correctionGroups, group)
      if (!isActiveCorrection(group)) reopenForCorrection(state, group)
      state.uploadedIssues = applyCorrectionRegisterToIssues(state.uploadedIssues, state.correctionGroups)
      if (group.method === 'NOT_AN_ISSUE') {
        if (isActiveCorrection(group)) applyNotAnIssue(state, [group])
        // Keep the moved row across a refresh of this browser's copy of the upload.
        if (state.uploadMeta && !state.uploadMeta.serverOnly) saveLastUpload(state)
      }
    },
    uploadFailed: (state, action) => {
      state.uploadStatus = 'error'
      state.uploadError = action.payload || 'Upload failed'
      state.uploadProgress = 0
    },
    // Upload read back from IndexedDB after start-up. Ignored if a new upload
    // already landed while the cache was being read.
    restoreLastUpload: (state, action) => {
      if (state.uploadMeta) return
      const cached = action.payload
      state.dataSource = 'upload'
      state.uploadMeta = cached.uploadMeta
      // Until the register has loaded, keep the cached flags; setCorrectionGroups re-applies them.
      state.uploadedIssues = state.correctionGroupsLoaded
        ? applyCorrectionRegisterToIssues(cached.uploadedIssues || [], state.correctionGroups)
        : cached.uploadedIssues || []
    },
    clearUpload: (state) => {
      state.dataSource = 'empty'
      state.uploadedIssues = []
      state.uploadMeta = null
      state.uploadStatus = 'idle'
      state.uploadProgress = 0
      state.uploadError = null
      state.selectedIssueId = null
      state.drawerOpen = false
      clearLastUpload()
    },
  },
})

export const {
  setTrackedDashboard, setTrackedOptions,
  setSearchQuery, setVendorFilter, setSectionFilter, setSeverityFilter,
  setStatusFilter, setIssueTypeFilter, setIssueDateRange, setProfitCenterFilter, setDashboardDateFromFilter,
  setDashboardDateToFilter, setDashboardMonthFilter, setDashboardVendorCodeFilter,
  setDashboardVendorNameFilter, setDashboardSectionFilter, setDashboardIssueTypeFilter,
  setDashboardTdsDeductionFilter, setDashboardSearchFilter,
  openDrawer, closeDrawer, resetFilters, resetDashboardFilters,
  uploadStarted, uploadProgress, uploadSucceeded, uploadFailed, restoreLastUpload, clearUpload,
  setCorrectionGroups, correctionGroupUpdated,
} = issuesSlice.actions

export function selectIsLive(state) {
  return state.issues.dataSource === 'upload'
}

/** Scope uploaded rows to the global company. */
function scopeToCompany(rows, state) {
  if (state.issues.dataSource !== 'upload') return rows
  const { selectedCompanyCode } = state.app
  return selectedCompanyCode
    ? rows.filter((row) => row.companyCode === selectedCompanyCode)
    : rows
}

/** Scope rows to the company and Indian financial year picked in the app header. */
function scopeRowsToCompanyAndFY(rows, state) {
  const { selectedCompanyCode, financialYear } = state.app
  const companyRows = selectedCompanyCode
    ? rows.filter((row) => row.companyCode === selectedCompanyCode)
    : rows
  return companyRows.filter((row) => {
    if (!financialYear) return true
    // By posting date, as the server filters saved issues, lines and rows:
    // a row without one is in no FY (only "All years" shows it).
    const rowDate = row.date || row.postingDate
    return Boolean(rowDate) && getFinancialYear(rowDate) === financialYear
  })
}

/** Upload rows are scoped only once a file is loaded (sample data is not). */
function scopeToCompanyAndFY(rows, state) {
  if (state.issues.dataSource !== 'upload') return rows
  return scopeRowsToCompanyAndFY(rows, state)
}

/** Upload issues in the header's financial year, every company (Reports filters companies itself). */
export function selectFyScopedIssues(state) {
  const rows = state.issues.uploadedIssues
  if (state.issues.dataSource !== 'upload') return rows
  return scopeRowsToCompanyAndFY(rows, { ...state, app: { ...state.app, selectedCompanyCode: '' } })
}

export function selectActiveIssues(state) {
  return scopeToCompanyAndFY(state.issues.uploadedIssues, state)
}

export function selectActiveValidationRows(state) {
  return scopeToCompanyAndFY(state.issues.uploadMeta?.validationRows || [], state)
}

export function selectActiveCaseLedger(state) {
  const { dataSource } = state.issues
  const { selectedCompanyCode, financialYear } = state.app
  const rows = state.issues.uploadMeta?.caseLedger || []
  if (dataSource !== 'upload') return rows

  return rows.flatMap((row) => {
    if (selectedCompanyCode && row.companyCode !== selectedCompanyCode) return []
    const events = (row.events || []).filter((event) => {
      if (!financialYear) return true
      const eventYear = event.postingDate && event.postingDate !== '—'
        ? getFinancialYear(event.postingDate)
        : row.financialYear
          ? String(row.financialYear).startsWith('FY ') ? String(row.financialYear) : `FY ${row.financialYear}`
          : null
      return eventYear === financialYear
    })
    if (!events.length) return []
    const sumAmount = (types) => events.reduce((sum, event) =>
      sum + (types.includes(event.eventType) ? Math.abs(Number(event.amount) || 0) : 0), 0)
    const netAmount = events.reduce((sum, event) => sum + (Number(event.amount) || 0), 0)
    const invoiceAmount = sumAmount(['INVOICE'])
    const advanceAmount = sumAmount(['ADVANCE_PAYMENT'])
    const paymentAmount = sumAmount(['PAYMENT'])
    const creditAmount = sumAmount(['CREDIT_MEMO'])
    const reversalAmount = sumAmount(['REVERSAL'])
    const adjustmentAmount = sumAmount(['DEBIT_NOTE', 'TRANSFER_POSTING', 'TDS_PAYMENT', 'JOURNAL', 'PROVISION', 'SUPPORTING', 'UNKNOWN'])
    const openAmount = Math.max(0, invoiceAmount + advanceAmount - paymentAmount - creditAmount - reversalAmount - adjustmentAmount)
    const openItem = Boolean(row.openItem)
    const issueCount = events.reduce((sum, event) => sum + (event.issues?.length || 0), 0)
    const status = issueCount ? 'ISSUE' : openItem ? 'OPEN' : Math.abs(netAmount) <= 1 ? 'BALANCED' : 'OPEN'
    return [{
      ...row,
      events,
      eventCount: events.length,
      issueCount,
      invoiceAmount,
      advanceAmount,
      paymentAmount,
      creditAmount,
      reversalAmount,
      baseAmount: events.reduce((sum, event) => sum + (['INVOICE', 'ADVANCE_PAYMENT'].includes(event.eventType) ? Math.abs(Number(event.baseAmount) || 0) : 0), 0),
      adjustmentAmount,
      debitAmount: events.reduce((sum, event) => sum + (Number(event.amount) > 0 ? Number(event.amount) : 0), 0),
      netAmount,
      tdsAmount: events.reduce((sum, event) => sum + (Number(event.tdsAmount) || 0), 0),
      openAmount,
      openItem,
      status,
    }]
  })
}

export function selectActiveVendors(state) {
  return [...new Set(selectActiveIssues(state).map((i) => i.vendor).filter(Boolean))].sort()
}

export function selectActiveSections(state) {
  return [...new Set(selectActiveIssues(state).map((i) => i.section).filter(Boolean))].sort()
}

/** "Acme Ltd", or "Acme Ltd +1" when a vendor code is saved under several names. */
export function supplierLabel(supplierNames) {
  const names = [...supplierNames].filter(Boolean).sort()
  return names.length > 1 ? `${names[0]} +${names.length - 1}` : names[0] || ''
}

function vendorCodeOptionsFrom(issues) {
  const byCode = new Map()
  for (const issue of issues) {
    if (!issue.vendorId) continue
    if (!byCode.has(issue.vendorId)) byCode.set(issue.vendorId, new Set())
    if (issue.vendor) byCode.get(issue.vendorId).add(issue.vendor)
  }

  return [...byCode.entries()]
    .map(([vendorCode, supplierNames]) => ({ vendorCode, supplierName: supplierLabel(supplierNames) }))
    .sort((a, b) => a.vendorCode.localeCompare(b.vendorCode))
}

export function issueDateKey(issue) {
  if (!issue?.date) return ''
  const d = new Date(issue.date)
  if (Number.isNaN(d.getTime())) return String(issue.date).slice(0, 10)
  return d.toISOString().slice(0, 10)
}

// Dashboard search box: the same fields the server searches (doc no, vendor
// code / name, PAN, section, issue type), case-insensitive "contains".
function matchesDashboardSearch(row, search) {
  const q = String(search ?? '').trim().toLowerCase()
  if (!q) return true
  return [row.docNo, row.vendorId, row.vendor, row.vendorPan, row.section, row.category, row.issueTypeLabel]
    .filter(Boolean).join(' ').toLowerCase().includes(q)
}

// The Dashboard date range applies only once both From and To are picked.
function dashboardDateRange(issues) {
  const ready = Boolean(issues.dashboardDateFromFilter && issues.dashboardDateToFilter)
  return ready ? [issues.dashboardDateFromFilter, issues.dashboardDateToFilter] : ['', '']
}

function hasDashboardFilters(state) {
  return Boolean(
    dashboardDateRange(state.issues)[0]
    || state.issues.dashboardMonthFilter
    || state.issues.dashboardVendorCodeFilter !== 'all'
    || state.issues.dashboardVendorNameFilter !== 'all'
    || state.issues.dashboardSectionFilter !== 'all'
    || state.issues.dashboardIssueTypeFilter !== 'all'
    || state.issues.dashboardTdsDeductionFilter !== 'all'
    || Boolean((state.issues.dashboardSearchFilter || '').trim())
  )
}

function isTdsDeducted(row) {
  return Math.abs(Number(row?.tdsAmount || 0)) > 0
}

function matchesTdsDeductionFilter(row, filter) {
  if (filter === 'deducted') return isTdsDeducted(row)
  if (filter === 'not_deducted') return !isTdsDeducted(row)
  return true
}

/** Company and financial year picked in the app header, as a key. */
export function selectTrackedScope(state) {
  return `${state.app.selectedCompanyCode || ''}|${state.app.financialYear || ''}`
}

/** Whether the Dashboard counts the saved issues of every run (else the latest upload's). */
export function selectUsesTrackedIssues(state) {
  return Boolean(state.issues.trackedDashboard)
}

export function selectDashboardSections(state) {
  if (selectUsesTrackedIssues(state)) return state.issues.trackedOptions?.sections || []
  return [...new Set(selectActiveIssues(state).map((i) => i.section).filter(Boolean))].sort()
}

export function selectDashboardVendorCodeOptions(state) {
  if (selectUsesTrackedIssues(state)) return state.issues.trackedOptions?.vendors || []
  return vendorCodeOptionsFrom(selectActiveIssues(state))
}

/**
 * Issues the Dashboard counts: every saved issue across runs (each once, open
 * and resolved) once loaded, so yesterday's and today's issues add up; until
 * then, the latest upload's issues. The saved ones come as cells the server
 * already filtered and added up.
 */
export function selectDashboardIssues(state) {
  if (selectUsesTrackedIssues(state)) return state.issues.trackedDashboard.cells
  const {
    dashboardMonthFilter,
    dashboardVendorCodeFilter,
    dashboardVendorNameFilter,
    dashboardSectionFilter,
    dashboardIssueTypeFilter,
    dashboardTdsDeductionFilter,
    dashboardSearchFilter,
  } = state.issues

  const [dashboardDateFromFilter, dashboardDateToFilter] = dashboardDateRange(state.issues)

  return selectActiveIssues(state).filter((issue) => {
    if (!matchesTdsDeductionFilter(issue, dashboardTdsDeductionFilter)) return false
    if (!matchesDashboardSearch(issue, dashboardSearchFilter)) return false
    const dateKey = issueDateKey(issue)
    if (dashboardDateFromFilter && (!dateKey || dateKey < dashboardDateFromFilter)) return false
    if (dashboardDateToFilter && (!dateKey || dateKey > dashboardDateToFilter)) return false
    if (dashboardMonthFilter && dateKey.slice(0, 7) !== dashboardMonthFilter) return false
    if (dashboardVendorCodeFilter !== 'all' && issue.vendorId !== dashboardVendorCodeFilter) return false
    if (dashboardVendorNameFilter !== 'all' && issue.vendor !== dashboardVendorNameFilter) return false
    if (dashboardSectionFilter !== 'all' && issue.section !== dashboardSectionFilter) return false
    if (dashboardIssueTypeFilter !== 'all') {
      const rowTypes = [issue.issueTypeLabel, issue.category, issue.issueType, ...(issue.otherCategories || [])].filter(Boolean)
      if (!rowTypes.includes(dashboardIssueTypeFilter)) return false
    }
    return true
  })
}

/**
 * Deducted / not-deducted row counts from the upload's validation rows,
 * scoped by company and the dashboard date/vendor/section filters. The TDS
 * deduction filter itself is not applied so both counts stay visible.
 */
export function selectDashboardTdsDeductionCounts(state) {
  const {
    dashboardMonthFilter,
    dashboardVendorCodeFilter,
    dashboardVendorNameFilter,
    dashboardSectionFilter,
    dashboardSearchFilter,
  } = state.issues

  const [dashboardDateFromFilter, dashboardDateToFilter] = dashboardDateRange(state.issues)
  const rows = selectActiveValidationRows(state).filter((row) => {
    if (!matchesDashboardSearch(row, dashboardSearchFilter)) return false
    const dateKey = issueDateKey(row)
    if (dashboardDateFromFilter && (!dateKey || dateKey < dashboardDateFromFilter)) return false
    if (dashboardDateToFilter && (!dateKey || dateKey > dashboardDateToFilter)) return false
    if (dashboardMonthFilter && dateKey.slice(0, 7) !== dashboardMonthFilter) return false
    if (dashboardVendorCodeFilter !== 'all' && row.vendorId !== dashboardVendorCodeFilter) return false
    if (dashboardVendorNameFilter !== 'all' && row.vendor !== dashboardVendorNameFilter) return false
    if (dashboardSectionFilter !== 'all' && row.section !== dashboardSectionFilter) return false
    return true
  })

  const deducted = rows.filter(isTdsDeducted).length
  return { deducted, notDeducted: rows.length - deducted }
}

export function selectDashboardKpis(state) {
  const issues = selectDashboardIssues(state)
  if (selectUsesTrackedIssues(state)) {
    // Issue counts cover every run; transactions are only known for the latest file.
    const kpis = deriveDashboardKpis(issues, null)
    return {
      ...kpis,
      transactions: state.issues.uploadMeta?.stats?.transactionsBuilt ?? state.issues.uploadMeta?.stats?.rowsRead ?? 0,
      partlyCorrected: issues.reduce((sum, cell) => sum + (cell.partlyCorrected || 0), 0),
      isLive: true,
    }
  }
  // The upload's transactionsBuilt total covers the WHOLE file — only a
  // valid denominator for compliance-style math when Company/FY scoping
  // or dashboard filters haven't narrowed the issue set down from that total.
  const stats = !hasDashboardFilters(state) && issues.length === state.issues.uploadedIssues.length
    ? state.issues.uploadMeta?.stats || null
    : null
  return deriveDashboardKpis(issues, stats)
}

export function selectIssuesBySection(state) {
  return deriveIssuesBySection(selectDashboardIssues(state))
}

export function selectIssuesByType(state) {
  return deriveIssuesByType(selectDashboardIssues(state))
}

export function selectTopVendors(state) {
  if (selectUsesTrackedIssues(state)) {
    return topVendorRows(state.issues.trackedDashboard.topVendors.map(({ vendor, count }) => [vendor, count]))
  }
  return deriveTopVendors(selectDashboardIssues(state))
}

export function selectMonthlyTrend(state) {
  return deriveMonthlyTrend(selectDashboardIssues(state))
}

export function selectSectionMonthlyTrend(state) {
  return deriveSectionMonthlyTrend(selectDashboardIssues(state))
}

export function selectLdcUtilization(state) {
  const rows = scopeToCompany(state.issues.uploadMeta?.ldcUtilization || readLastLdcUtilization(), state)
  if (state.issues.dataSource !== 'upload' || !state.app.financialYear) return rows

  return rows.map((row) => {
    if (!Array.isArray(row.monthlyUsage) || row.monthlyUsage.length === 0) {
      return row.financialYear
        ? (scopeToCompanyAndFY([row], state)[0] || null)
        : row // Older saved uploads did not include monthly usage by year.
    }
    return ldcRowForFinancialYear(row, state.app.financialYear)
  }).filter(Boolean)
}

/** One LDC utilization row (with monthlyUsage) limited to the months of ``financialYear``. */
export function ldcRowForFinancialYear(row, financialYear) {
  if (!financialYear || !Array.isArray(row.monthlyUsage) || row.monthlyUsage.length === 0) return row
  const monthlyUsage = row.monthlyUsage.filter((month) =>
    getFinancialYear(`${month.monthKey}-01`) === financialYear,
  )
  const used = monthlyUsage.reduce((sum, month) => sum + Number(month.used || 0), 0)
  const limit = Number(row.limit)
  const utilization = Number.isFinite(limit) && limit > 0 ? Math.round((used / limit) * 10000) / 100 : null
  const status = utilization == null ? 'safe'
    : utilization > 100 ? 'over_utilized'
      : utilization >= 100 ? 'exhausted'
        : utilization >= 90 ? 'high_warning'
          : utilization >= 80 ? 'warning' : 'safe'
  const statusLabel = status === 'over_utilized' ? 'LDC Over-utilized'
    : status === 'exhausted' ? 'LDC Limit Exhausted'
      : status === 'high_warning' ? 'LDC Limit 90% Utilized — High Warning'
        : status === 'warning' ? 'LDC Limit 80% Utilized — Warning' : 'Within LDC Limit'
  return {
    ...row,
    used,
    transactions: monthlyUsage.reduce((sum, month) => sum + Number(month.transactions || 0), 0),
    monthlyUsage,
    available: Number.isFinite(limit) && limit > 0 ? limit - used : null,
    utilization,
    status,
    statusLabel,
  }
}

export function selectCorrectionGroups(state) {
  return state.issues.correctionGroups || []
}

export default issuesSlice.reducer
