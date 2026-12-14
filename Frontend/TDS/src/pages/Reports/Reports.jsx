import { useEffect, useMemo, useRef, useState } from 'react'
import usePersistedState from '@/hooks/usePersistedState'
import Breadcrumb from '@/components/Common/Breadcrumb'
import { useSelector } from 'react-redux'
import {
  FileBarChart, FileSpreadsheet, FileText, Eye, Download, Search, Users, IdCard, LayoutList,
  SlidersHorizontal, RotateCcw, ClipboardCheck,
} from 'lucide-react'
import LiveDataBadge from '@/components/Common/LiveDataBadge'
import ReportViewModal from '@/components/Common/ReportViewModal'
import ExportPeriodDialog from '@/components/Common/ExportPeriodDialog'
import MultiSelectFilter from '@/components/Common/MultiSelectFilter'
import DateInput from '@/components/Common/DateInput'
import SearchableSelect from '@/components/Common/SearchableSelect'
import CategoryReportModal from './CategoryReportModal'
import IssueStatusReportModal from './IssueStatusReportModal'
import { selectFyScopedIssues, selectIsLive } from '@/redux/slices/issuesSlice'
import reportsService, { reportParams } from '@/services/reportsService'
import { downloadCsv, downloadExcel, downloadPdf } from '@/utils/csvExport'
import { buildVendorMonthlyReport, buildPanLevelReport, categoryTabs } from '@/utils/reportBuilders'
import { issueStatusTabs } from '@/utils/issueStatusReport'
import { exportReport as exportSavedReport, exportSource, useServerData } from './reportData'
import { filterIncludes } from '@/utils/multiFilter'
import { formatCurrency, formatDate } from '@/utils/utils'
import { periodFileSuffix, rowsInPeriod } from '@/utils/reportPeriod'
import SearchInput from '@/components/Common/SearchInput'
import '@/components/Common/Common.css'
import './Reports.css'

const typeColors = {
  Trend:     { bg: 'var(--color-primary-50)', text: 'var(--color-primary)' },
  Vendor:    { bg: '#FEF3C7', text: '#92400E' },
  Exception: { bg: '#FEE2E2', text: 'var(--color-primary-dark)' },
  PAN:       { bg: '#EFF6FF', text: '#1E40AF' },
  Status:    { bg: '#ECFDF5', text: '#047857' },
}

// Issue-based reports, rebuilt from the issues in the export period.
const ISSUE_REPORT_BUILDERS = {
  'vendor-monthly': buildVendorMonthlyReport,
  'pan-level': buildPanLevelReport,
}

// Reports with their own viewer and a multi-sheet Excel (no PDF).
const SAVED_REPORT_KINDS = new Set(['category', 'issue-status'])

const EMPTY_FILTERS = { dateFrom: '', dateTo: '', month: '', companyCodes: 'all', vendorCode: 'all', section: 'all', search: '' }

function rowDateKey(row) {
  return String(row.postingDate || row.date || '').slice(0, 10)
}

function matchesFilters(row, filters) {
  const dateKey = rowDateKey(row)
  if (filters.dateFrom && (!dateKey || dateKey < filters.dateFrom)) return false
  if (filters.dateTo && (!dateKey || dateKey > filters.dateTo)) return false
  if (filters.month && dateKey.slice(0, 7) !== filters.month) return false
  if (!filterIncludes(filters.companyCodes, String(row.companyCode || ''))) return false
  if (filters.vendorCode !== 'all' && row.vendorId !== filters.vendorCode) return false
  if (filters.section !== 'all' && row.section !== filters.section) return false
  // Search box: the same fields the saved reports search.
  const q = String(filters.search || '').trim().toLowerCase()
  if (q) {
    const text = [row.docNo, row.vendor, row.vendorId, row.vendorPan, row.section, row.category, row.issueTypeLabel]
      .filter(Boolean).join(' ').toLowerCase()
    if (!text.includes(q)) return false
  }
  return true
}

// "01-04-2025 to 30-06-2025" from the rows actually in the report.
function periodOf(rows) {
  let min = ''
  let max = ''
  for (const row of rows) {
    const key = rowDateKey(row)
    if (!key) continue
    if (!min || key < min) min = key
    if (!max || key > max) max = key
  }
  return dateSpan(min, max)
}

function dateSpan(min, max) {
  if (!min) return null
  return min === max ? formatDate(min) : `${formatDate(min)} to ${formatDate(max)}`
}

// A saved filter set is used only if it has every field, as text or a list.
const validSavedFilters = (saved) => Boolean(saved) && typeof saved === 'object'
  && Object.keys(EMPTY_FILTERS).every((key) => typeof saved[key] === 'string' || Array.isArray(saved[key]))

export default function Reports() {
  const [search, setSearch] = usePersistedState('reports.search', '')
  const [openReportId, setOpenReportId] = useState(null)
  // { reportId, format } while the export period dialog is open.
  const [exportRequest, setExportRequest] = useState(null)
  const isLive = useSelector(selectIsLive)
  const allIssues = useSelector(selectFyScopedIssues)
  const fileName = useSelector((s) => s.issues.uploadMeta?.fileName)
  // A new analysis saves new lines and issues: reload the saved reports after it.
  const trackingRunId = useSelector((s) => s.issues.uploadMeta?.tracking?.runId ?? null)
  const selectedCompanyCode = useSelector((s) => s.app.selectedCompanyCode) || ''
  const availableCompanyCodes = useSelector((s) => s.app.availableCompanyCodes)
  const financialYear = useSelector((s) => s.app.financialYear) || ''

  // The Company filter starts from the company picked in the header and
  // follows it when the header changes; any mix of companies can be picked here.
  const headerCompanies = selectedCompanyCode ? [selectedCompanyCode] : 'all'
  // Kept for this browser tab, so a refresh or coming back keeps them.
  const [filters, setFilters] = usePersistedState('reports.filters', () => ({ ...EMPTY_FILTERS, companyCodes: headerCompanies }), validSavedFilters)
  // Only a change in the header resets the companies: opening the page must
  // not overwrite companies restored above.
  const headerCompanyRef = useRef(selectedCompanyCode)
  useEffect(() => {
    if (headerCompanyRef.current === selectedCompanyCode) return
    headerCompanyRef.current = selectedCompanyCode
    setFilters((prev) => ({ ...prev, companyCodes: selectedCompanyCode ? [selectedCompanyCode] : 'all' }))
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [selectedCompanyCode])

  // Search box: what is typed shows at once; the reports reload once typing pauses.
  const [searchDraft, setSearchDraft] = useState(() => filters.search)
  useEffect(() => { setSearchDraft(filters.search) }, [filters.search])
  useEffect(() => {
    if (searchDraft === filters.search) return undefined
    const timer = setTimeout(() => setFilters((prev) => ({ ...prev, search: searchDraft })), 400)
    return () => clearTimeout(timer)
  }, [searchDraft, filters.search])

  // Saved data (every run): counts and totals from the server under the page's
  // filters; the viewers and exports load rows a page at a time.
  // A date range applies only once both From and To are picked; one date alone filters nothing yet.
  const dateRangeReady = Boolean(filters.dateFrom && filters.dateTo)
  const dateRangePending = Boolean(filters.dateFrom || filters.dateTo) && !dateRangeReady
  const appliedFilters = useMemo(
    () => (dateRangeReady ? filters : { ...filters, dateFrom: '', dateTo: '' }), [filters, dateRangeReady],
  )
  const scope = useMemo(() => ({ financialYear, filters: appliedFilters }), [financialYear, appliedFilters])
  const scopeParams = useMemo(() => reportParams(scope), [scope])
  const savedCategory = useServerData((p) => reportsService.getSummary('category', p), scopeParams, trackingRunId)
  const savedIssues = useServerData((p) => reportsService.getSummary('issue-status', p), scopeParams, trackingRunId)
  const optionParams = useMemo(
    () => ({ financial_year: financialYear, company: scopeParams.company }), [financialYear, scopeParams],
  )
  const savedOptions = useServerData(reportsService.getOptions, optionParams, trackingRunId).data

  const companyOptions = useMemo(() => {
    const codes = new Set((availableCompanyCodes || []).filter(Boolean))
    for (const code of savedOptions?.companies || []) codes.add(String(code))
    for (const row of allIssues) if (row.companyCode) codes.add(String(row.companyCode))
    return [...codes].sort().map((code) => [code, code])
  }, [availableCompanyCodes, savedOptions, allIssues])

  const vendorOptions = useMemo(() => {
    const byCode = new Map(savedOptions?.vendors || [])
    for (const row of allIssues) {
      if (!filterIncludes(filters.companyCodes, String(row.companyCode || ''))) continue
      if (row.vendorId && row.vendorId !== '—' && !byCode.has(row.vendorId)) byCode.set(row.vendorId, row.vendor)
    }
    return [...byCode.entries()].sort((a, b) => a[0].localeCompare(b[0]))
  }, [savedOptions, allIssues, filters.companyCodes])

  const sectionOptions = useMemo(() => (
    [...new Set([...(savedOptions?.sections || []), ...allIssues.map((r) => r.section)].filter((s) => s && s !== '—'))].sort()
  ), [savedOptions, allIssues])

  // The starting point is the company picked in the header, not "all companies":
  // Reset goes back to it, and only changes made here count as report filters.
  const defaultFilters = useMemo(
    () => ({ ...EMPTY_FILTERS, companyCodes: selectedCompanyCode ? [selectedCompanyCode] : 'all' }),
    [selectedCompanyCode],
  )
  const hasFilters = Object.keys(EMPTY_FILTERS).some((key) => String(appliedFilters[key]) !== String(defaultFilters[key]))
  const vendorSelectOptions = useMemo(() => vendorOptions.map(([code, name]) => (
    [code, name && name !== code ? `${code} (${name})` : code]
  )), [vendorOptions])
  const sectionSelectOptions = useMemo(() => sectionOptions.map((section) => [section, section]), [sectionOptions])
  // Date range and Month are one filter: only one of them applies at a time.
  const [periodMode, setPeriodMode] = usePersistedState('reports.period-mode', () => (filters.month ? 'month' : 'date'), (v) => v === 'month' || v === 'date')
  const changePeriodMode = (mode) => {
    setPeriodMode(mode)
    // Drop the other mode's values so they don't keep filtering out of sight.
    setFilters((prev) => (mode === 'month' ? { ...prev, dateFrom: '', dateTo: '' } : { ...prev, month: '' }))
  }

  const issues = useMemo(() => allIssues.filter((r) => matchesFilters(r, appliedFilters)), [allIssues, appliedFilters])
  const categoryTabList = useMemo(() => categoryTabs(savedCategory.data), [savedCategory.data])
  const statusTabList = useMemo(() => issueStatusTabs(savedIssues.data), [savedIssues.data])

  // File names say which companies and FY the report covers.
  const scopeSuffix = useMemo(() => {
    const companies = Array.isArray(filters.companyCodes) ? `-${filters.companyCodes.join('-')}` : ''
    return `${companies}${financialYear ? `-${String(financialYear).replace(/\s+/g, '')}` : ''}`
  }, [filters.companyCodes, financialYear])

  const reportDefs = useMemo(() => {
    const fileBase = (fileName || 'report').replace(/\.[^.]+$/, '')
    const dataPeriod = periodOf(issues)
    const period = !isLive
      ? 'Awaiting SAP analysis'
      : dataPeriod || (fileName ? `SAP - ${fileName}` : 'Latest SAP analysis')
    const savedPeriod = (saved, none) => (saved.loading
      ? 'Loading saved data…'
      : `${dateSpan(saved.data?.dateFrom, saved.data?.dateTo) || none} · all runs`)

    return [
      {
        id: 'category',
        kind: 'category',
        name: 'TDS Category Report',
        type: 'Exception',
        icon: LayoutList,
        description: 'Every saved transaction (all runs, selected FY) by business category - Properly Deducted, Not Applicable, Short, Excess, LDC, Not Deducted, 100% / Partial TDS on Advance - with TDS applicable vs deducted.',
        period: savedPeriod(savedCategory, 'No saved lines'),
        filenameBase: `tds-category-report${scopeSuffix}`,
        rowCount: categoryTabList[0].count,
        preparing: Boolean(savedCategory.data?.preparing),
        linesWithoutReport: savedCategory.data?.linesWithoutReport || 0,
        loadError: savedCategory.error,
      },
      {
        id: 'issue-status',
        kind: 'issue-status',
        name: 'Open Issues & Correction Status',
        type: 'Status',
        icon: ClipboardCheck,
        description: 'Every saved issue (all runs, each once) - open, partly corrected or resolved - with its age from the posting date, how it was resolved, the correction documents and the tax still pending. Summaries by age, category and vendor.',
        period: savedPeriod(savedIssues, 'No saved issues'),
        filenameBase: `tds-issue-status${scopeSuffix}`,
        rowCount: statusTabList[0].count,
        loadError: savedIssues.error,
      },
      {
        id: 'vendor-monthly',
        name: 'Vendor-wise Month-on-Month',
        type: 'Vendor',
        icon: Users,
        description: 'Issue count and tax impact per vendor, broken down by month.',
        period, filenameBase: `${fileBase}-vendor-month-on-month`, ...buildVendorMonthlyReport(issues),
      },
      {
        id: 'pan-level',
        name: 'PAN-Level Report',
        type: 'PAN',
        icon: IdCard,
        description: 'Issues grouped by vendor PAN rather than vendor code - surfaces one vendor operating under multiple codes.',
        period, filenameBase: `${fileBase}-pan-level`, ...buildPanLevelReport(issues),
      },
    ]
  }, [issues, savedCategory, categoryTabList, savedIssues, statusTabList, scopeSuffix, isLive, fileName])

  const filtered = reportDefs.filter((r) =>
    r.name.toLowerCase().includes(search.toLowerCase()) ||
    r.type.toLowerCase().includes(search.toLowerCase())
  )

  const openReport = reportDefs.find((r) => r.id === openReportId) ?? null
  const exportReport = exportRequest ? reportDefs.find((r) => r.id === exportRequest.reportId) ?? null : null

  // Every export asks for a month or date range first (ExportPeriodDialog);
  // the report is then built from the rows in that period only.
  async function runExport(period, onProgress) {
    const { format } = exportRequest
    const report = exportReport
    const base = `${report.filenameBase}${periodFileSuffix(period)}`
    if (SAVED_REPORT_KINDS.has(report.kind)) {
      await exportSavedReport({
        kind: report.kind, scope, period, format, filename: `${base}.${format === 'excel' ? 'xlsx' : 'csv'}`, onProgress,
      })
    } else {
      const { columns, rows } = ISSUE_REPORT_BUILDERS[report.id](rowsInPeriod(issues, period))
      if (format === 'csv') downloadCsv(`${base}.csv`, columns, rows)
      else if (format === 'excel') downloadExcel(`${base}.xlsx`, columns, rows)
      else downloadPdf(`${base}.pdf`, report.name, columns, rows)
    }
    setExportRequest(null)
  }

  const scopeText = `${Array.isArray(filters.companyCodes) ? `Company ${filters.companyCodes.join(', ')}` : 'All companies'}${financialYear ? ` · ${financialYear}` : ''}`

  return (
    <div>
      <div className="page-header">
        <div>
          <Breadcrumb current="Reports" />
          <h1 className="page-title">Reports</h1>
        </div>
        <div className="issues-header-actions">
          <LiveDataBadge />
          <div className="reports-search-wrapper">
            <Search size={14} className="reports-search-icon" />
            <SearchInput
              className="reports-search"
              placeholder="Search reports..."
              value={search}
              onChange={setSearch}
            />
          </div>
        </div>
      </div>

      <div className="filter-bar reports-filter-bar">
        <div className="filter-bar-top">
          <div className="filter-bar-label">
            <SlidersHorizontal size={14} />Report Filters
          </div>
          {hasFilters && <span className="reports-filter-state">Applied to every report</span>}
          {dateRangePending && (
            <span className="reports-filter-state reports-filter-state--pending">
              Pick both From and To dates to apply the date range
            </span>
          )}
          <SearchInput
            wrapperClassName="reports-data-search"
            value={searchDraft}
            onChange={setSearchDraft}
            onKeyDown={(event) => { if (event.key === 'Enter') setFilters((prev) => ({ ...prev, search: searchDraft })) }}
            placeholder="Search doc no, vendor code / name, PAN, section…"
            aria-label="Search the data in every report"
          />
        </div>
        <div className="filter-bar-controls reports-filter-controls">
          <div className="reports-filter-control">
            <span>Company Code</span>
            <MultiSelectFilter
              allLabel="All Company Codes"
              options={companyOptions}
              value={filters.companyCodes}
              onChange={(next) => setFilters((prev) => ({ ...prev, companyCodes: next }))}
            />
          </div>
          <label className="reports-filter-control">
            <span>Filter By</span>
            <select className="filter-select" value={periodMode} onChange={(e) => changePeriodMode(e.target.value)}>
              <option value="date">Date Range</option>
              <option value="month">Month</option>
            </select>
          </label>
          {periodMode === 'date' ? (
            <>
              <label className="reports-filter-control">
                <span>From Date</span>
                <DateInput value={filters.dateFrom} onChange={(value) => setFilters((prev) => ({ ...prev, month: '', dateFrom: value, dateTo: value && prev.dateTo && prev.dateTo < value ? '' : prev.dateTo }))} />
              </label>
              <label className="reports-filter-control">
                <span>To Date</span>
                <DateInput value={filters.dateTo} min={filters.dateFrom || undefined} onChange={(value) => setFilters((prev) => ({ ...prev, month: '', dateTo: value }))} />
              </label>
            </>
          ) : (
            <label className="reports-filter-control reports-filter-control-wide">
              <span>Month</span>
              <DateInput type="month" value={filters.month} onChange={(value) => setFilters((prev) => ({ ...prev, month: value, dateFrom: '', dateTo: '' }))} />
            </label>
          )}
          {/* div, not label: the dropdown holds its own search box and buttons. */}
          <div className="reports-filter-control">
            <span>Vendor Code</span>
            <SearchableSelect
              aria-label="Vendor Code"
              allLabel="All Vendor Codes"
              placeholder="Search code or vendor name…"
              options={vendorSelectOptions}
              value={filters.vendorCode}
              onChange={(value) => setFilters((prev) => ({ ...prev, vendorCode: value }))}
            />
          </div>
          <div className="reports-filter-control">
            <span>Section</span>
            <SearchableSelect
              aria-label="Section"
              allLabel="All Sections"
              placeholder="Search section…"
              options={sectionSelectOptions}
              value={filters.section}
              onChange={(value) => setFilters((prev) => ({ ...prev, section: value }))}
            />
          </div>
          <button
            className="filter-reset-btn reports-filter-reset"
            type="button"
            disabled={!hasFilters && !dateRangePending}
            onClick={() => setFilters(defaultFilters)}
          >
            <RotateCcw size={12} />Reset
          </button>
        </div>
      </div>

      {filtered.length === 0 ? (
        <div className="empty-state">
          <div className="empty-state-icon"><FileBarChart size={20} /></div>
          <div className="empty-state-title">No reports found</div>
          <div className="empty-state-desc">Try a different search term.</div>
        </div>
      ) : (
        <div className="reports-grid">
          {filtered.map((report) => {
            const Icon = report.icon ?? FileBarChart
            const tc = typeColors[report.type] ?? typeColors.Trend
            const isCategory = report.kind === 'category'
            const isIssueStatus = report.kind === 'issue-status'
            const isSaved = SAVED_REPORT_KINDS.has(report.kind)
            const rowCount = report.rowCount ?? report.rows.length
            const noRows = rowCount === 0
            return (
              <div key={report.id} className={`report-card ${isCategory ? 'report-card--featured' : ''}`}>
                <div className="report-card-header">
                  <div className="report-icon-box" style={{ background: tc.bg }}>
                    <Icon size={18} style={{ color: tc.text }} />
                  </div>
                  <div className="report-type-tag" style={{ background: tc.bg, color: tc.text }}>
                    {isCategory ? 'Category-wise' : report.type}
                  </div>
                </div>
                <h3 className="report-name">{report.name}</h3>
                <p className="report-desc">{report.description}</p>
                {isSaved && report.loadError && <p className="report-notice">{report.loadError}</p>}
                {isCategory && report.preparing && (
                  <p className="report-notice">
                    Saved lines are being prepared for this report (once after an update). Counts may be incomplete for a few minutes.
                  </p>
                )}
                {isCategory && report.linesWithoutReport > 0 && (
                  <p className="report-notice">
                    {report.linesWithoutReport.toLocaleString()} saved SAP line{report.linesWithoutReport === 1 ? ' was' : 's were'} analysed before this report used saved data and {report.linesWithoutReport === 1 ? 'is' : 'are'} not included. Analyse {report.linesWithoutReport === 1 ? 'its' : 'their'} file again on TDS Analysis to add {report.linesWithoutReport === 1 ? 'it' : 'them'}.
                  </p>
                )}
                {isCategory && rowCount > 0 && (
                  <div className="report-category-chips">
                    {categoryTabList.slice(1).filter((t) => t.count > 0).map((t) => (
                      <span key={t.id} className="report-category-chip">
                        {t.label} <strong>{t.count.toLocaleString()}</strong>
                      </span>
                    ))}
                  </div>
                )}
                {isIssueStatus && rowCount > 0 && (
                  <div className="report-category-chips">
                    {statusTabList.slice(1).map((t) => (
                      <span key={t.id} className="report-category-chip">
                        {t.label} <strong>{t.count.toLocaleString()}</strong>
                      </span>
                    ))}
                    <span className="report-category-chip">
                      Pending tax <strong>{formatCurrency(savedIssues.data?.totals?.pendingImpact || 0)}</strong>
                    </span>
                  </div>
                )}
                <div className="report-meta">
                  <span>{report.period}</span>
                  <span className="font-mono">{rowCount.toLocaleString()} rows</span>
                </div>
                <div className="report-actions">
                  <button
                    className="btn btn-outline btn-sm report-action-btn"
                    type="button"
                    disabled={isSaved && noRows}
                    onClick={() => setOpenReportId(report.id)}
                  >
                    <Eye size={12} />View
                  </button>
                  <button
                    className="btn btn-outline btn-sm report-action-btn"
                    type="button"
                    disabled={noRows}
                    onClick={() => setExportRequest({ reportId: report.id, format: 'csv' })}
                  >
                    <Download size={12} />CSV
                  </button>
                  <button
                    className="btn btn-outline btn-sm report-action-btn"
                    type="button"
                    disabled={noRows}
                    onClick={() => setExportRequest({ reportId: report.id, format: 'excel' })}
                    title={isCategory ? 'Summary, All and one sheet per category' : isIssueStatus ? 'Summaries by age, category and vendor, then one sheet per status' : undefined}
                  >
                    <FileSpreadsheet size={12} />Excel
                  </button>
                  {!isSaved && (
                    <button
                      className="btn btn-outline btn-sm report-action-btn"
                      type="button"
                      disabled={noRows}
                      onClick={() => setExportRequest({ reportId: report.id, format: 'pdf' })}
                    >
                      <FileText size={12} />PDF
                    </button>
                  )}
                </div>
              </div>
            )
          })}
        </div>
      )}

      {openReport?.kind === 'category' && (
        <CategoryReportModal
          title={openReport.name}
          description={`${openReport.period} · ${scopeText}${hasFilters ? ' · report filters applied' : ''}`}
          scope={scope}
          summary={savedCategory.data}
          filenameBase={openReport.filenameBase}
          onClose={() => setOpenReportId(null)}
        />
      )}
      {openReport?.kind === 'issue-status' && (
        <IssueStatusReportModal
          title={openReport.name}
          description={`${openReport.period} · ${scopeText}${hasFilters ? ' · report filters applied' : ''} · age counted from the posting date`}
          scope={scope}
          summary={savedIssues.data}
          filenameBase={openReport.filenameBase}
          onClose={() => setOpenReportId(null)}
        />
      )}
      {openReport && !SAVED_REPORT_KINDS.has(openReport.kind) && (
        <ReportViewModal
          title={openReport.name}
          description={openReport.description}
          columns={openReport.columns}
          rows={openReport.rows}
          filenameBase={openReport.filenameBase}
          onClose={() => setOpenReportId(null)}
          onExport={(format) => setExportRequest({ reportId: openReport.id, format })}
        />
      )}
      {exportReport && (
        <ExportPeriodDialog
          format={exportRequest.format}
          reportName={exportReport.name}
          note={exportReport.kind === 'category' && exportRequest.format === 'excel'
            ? 'Summary, All and one sheet per category'
            : exportReport.kind === 'issue-status' && exportRequest.format === 'excel'
              ? 'Summaries by age, category and vendor, then one sheet per status'
              : undefined}
          rows={issues}
          source={SAVED_REPORT_KINDS.has(exportReport.kind) ? exportSource(exportReport.kind, scope, exportReport.rowCount) : undefined}
          recordLabel={exportReport.kind === 'category' ? 'transactions' : 'issues'}
          onCancel={() => setExportRequest(null)}
          onExport={runExport}
        />
      )}
    </div>
  )
}
