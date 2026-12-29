import { useMemo, useState } from 'react'
import { X, FileSpreadsheet } from 'lucide-react'
import DataTable from '@/components/Common/DataTable'
import { ScreenLoader } from '@/components/Common/PageLoader'
import SearchInput from '@/components/Common/SearchInput'
import DateInput from '@/components/Common/DateInput'
import ExportPeriodDialog from '@/components/Common/ExportPeriodDialog'
import StatusBadge from '@/components/Common/StatusBadge'
import reportsService, { reportParams } from '@/services/reportsService'
import { formatCurrency } from '@/utils/utils'
import { CATEGORY_REPORT_COLUMNS, categoryTabs, rowStatusLabel } from '@/utils/reportBuilders'
import { DATE_BASES, periodFileSuffix } from '@/utils/reportPeriod'
import { exportReport, exportSource, useDebounced, useReportRows, useServerData } from './reportData'

const STATUS_TONES = { passed: 'success', issue: 'danger', corrected: 'success', insufficient: 'warning', skipped: 'neutral' }

const STATUS_FILTERS = [
  { id: 'all', label: 'All Statuses' },
  { id: 'issue', label: 'Open Issues' },
  { id: 'corrected', label: 'Resolved' },
  { id: 'passed', label: 'Correct' },
  { id: 'review', label: 'Insufficient / TDS Not Applicable' },
]

const PAGE_SIZE = 200

// Columns the server can sort by (SORT_COLUMNS in backend services/category_report.py).
const SORTABLE = new Set([
  'category', 'companyCode', 'vendorCode', 'vendorName', 'billDate', 'basicAmount', 'postingDate',
  'docNo', 'lineItem', 'applicableAmount', 'deductedAmount', 'status',
])

const toneClass = (col) => (col.tone ? `data-table-tone-${col.tone}` : undefined)

// On-screen columns = the business workbook's columns (CATEGORY_REPORT_COLUMNS),
// so the table and Excel match.
const TABLE_COLUMNS = CATEGORY_REPORT_COLUMNS.map((col) => ({
  key: col.id,
  header: col.label,
  group: col.group,
  groupClassName: toneClass(col),
  headerClassName: [col.numeric && 'report-col-num', toneClass(col)].filter(Boolean).join(' ') || undefined,
  cellClassName: [col.numeric ? 'report-col-num' : col.wide ? 'report-col-wide' : 'report-col', toneClass(col)].filter(Boolean).join(' '),
  sortable: SORTABLE.has(col.id),
  render: col.id === 'status'
    ? (r) => <StatusBadge label={rowStatusLabel(r)} tone={STATUS_TONES[r.status] ?? 'neutral'} />
    : col.id === 'remark'
      ? (r) => <div className="report-remark" title={r.remark || ''}>{r.remark || '—'}</div>
      : (r) => {
          const v = col.value(r)
          return v == null || v === '' ? <span className="report-muted">—</span> : v
        },
}))

/**
 * TDS Category Report viewer: one tab per business category, matching
 * the scenario workbook. The date range applies to the tabs, the table and
 * both Excel downloads: every tab as its own sheet, or only the tab (with its
 * search / status filter) on screen. Rows come from the server a page at a
 * time; `scope` is the Reports page's financial year and filters, `summary`
 * its counts.
 */
export default function CategoryReportModal({ title, description, scope, summary, filenameBase, onClose }) {
  const [activeTab, setActiveTab] = useState('')
  const [statusFilter, setStatusFilter] = useState('all')
  const [search, setSearch] = useState('')
  const [dateField, setDateField] = useState('postingDate')
  const [dateFrom, setDateFrom] = useState('')
  const [dateTo, setDateTo] = useState('')

  // The range applies only once both dates are picked.
  const hasDateRange = Boolean(dateFrom && dateTo)
  const anyDate = Boolean(dateFrom || dateTo)
  const period = hasDateRange ? { mode: 'range', basis: dateField, from: dateFrom, to: dateTo } : undefined
  const params = useMemo(
    () => reportParams({ ...scope, period: hasDateRange ? { mode: 'range', basis: dateField, from: dateFrom, to: dateTo } : undefined }),
    [scope, hasDateRange, dateField, dateFrom, dateTo],
  )
  // Counted for the date range so the tabs cover only the chosen period.
  const periodSummary = useServerData((p) => reportsService.getSummary('category', p), params, null, hasDateRange)
  const tabs = categoryTabs(hasDateRange ? periodSummary.data : summary)
  const tab = tabs.find((t) => t.id === activeTab) ?? tabs[0]

  const [exportOf, setExportOf] = useState(null) // 'tab' | 'all' while the period dialog is open

  const debouncedSearch = useDebounced(search.trim())
  const view = useMemo(() => ({ tab: tab.id, status: statusFilter, search: debouncedSearch }), [tab.id, statusFilter, debouncedSearch])
  const rows = useReportRows('category', params, view, PAGE_SIZE)
  const total = rows.server.total

  const fileTab = tab.sheet.toLowerCase().replace(/[^a-z0-9]+/g, '-')

  // The export dialog chooses the period itself (pre-filled with the range
  // set above), so exports start from the whole report, not the view.
  // 'tab': this tab with its search / status filter. 'all': every tab.
  const allTabs = categoryTabs(summary)
  const allTotal = allTabs.reduce((sum, t) => sum + t.count, 0)
  const viewIsFiltered = statusFilter !== 'all' || Boolean(debouncedSearch)
  const tabCount = useServerData(
    () => reportsService.count('category', reportParams(scope), view), [scope, view], null,
    exportOf === 'tab' && viewIsFiltered && hasDateRange,
  )
  const tabTotal = !viewIsFiltered
    ? (allTabs.find((t) => t.id === tab.id)?.count ?? 0)
    : hasDateRange ? tabCount.data ?? null : total

  async function runExport(exportPeriod, onProgress) {
    const suffix = periodFileSuffix(exportPeriod)
    const tabOnly = exportOf === 'tab'
    await exportReport({
      kind: 'category',
      scope,
      period: exportPeriod,
      filename: `${filenameBase}${tabOnly ? `-${fileTab}` : ''}${suffix}.xlsx`,
      tab: tabOnly ? { view, sheetName: tab.sheet } : undefined,
      onProgress,
    })
    setExportOf(null)
  }

  return (
    <div className="modal-overlay" onClick={onClose}>
      <div className="report-modal-card report-modal-card--wide" onClick={(e) => e.stopPropagation()}>
        <div className="report-modal-header">
          <div style={{ minWidth: 0 }}>
            <h3 className="settings-card-title">{title}</h3>
            {description && <p className="report-modal-desc">{description}</p>}
          </div>
          <button className="issue-drawer-close" onClick={onClose} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <div className="report-tabs" role="tablist" aria-label="Report categories">
          {tabs.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={t.id === tab.id}
              className={`report-tab ${t.id === tab.id ? 'active' : ''}`}
              onClick={() => setActiveTab(t.id)}
            >
              {t.label}
              <span className="report-tab-count">{t.count.toLocaleString()}</span>
            </button>
          ))}
        </div>

        <div className="report-modal-toolbar">
          <div className="report-modal-filters">
            <SearchInput
              className="report-modal-search"
              placeholder="Search doc, vendor, PAN, GL, remark..."
              value={search}
              onChange={setSearch}
            />
            <select className="filter-select" value={statusFilter} onChange={(e) => setStatusFilter(e.target.value)}>
              {STATUS_FILTERS.map((s) => <option key={s.id} value={s.id}>{s.label}</option>)}
            </select>
            <div className="report-modal-dates" role="group" aria-label="Date range">
              <select className="filter-select" value={dateField} onChange={(e) => setDateField(e.target.value)} aria-label="Date to filter on">
                {DATE_BASES.map((f) => <option key={f.id} value={f.id}>{f.label}</option>)}
              </select>
              <DateInput
                value={dateFrom}
                onChange={(value) => { setDateFrom(value); if (value && dateTo && dateTo < value) setDateTo('') }}
                aria-label="From date"
              />
              <span className="report-muted">to</span>
              <DateInput
                value={dateTo}
                min={dateFrom || undefined}
                onChange={setDateTo}
                aria-label="To date"
              />
              {anyDate && !hasDateRange && <span className="report-muted">Pick both dates to apply</span>}
              {anyDate && (
                <button className="btn btn-outline btn-sm" type="button" onClick={() => { setDateFrom(''); setDateTo('') }}>
                  Clear
                </button>
              )}
            </div>
            <span className="report-modal-count">
              {rows.loading ? 'Loading… ' : ''}
              {total.toLocaleString()} row{total === 1 ? '' : 's'}
              {' · '}Open issues {(rows.totals.issues || 0).toLocaleString()}
              {' · '}Short (+) / Excess (−) {formatCurrency(rows.totals.difference || 0)}
            </span>
          </div>
          <div className="report-modal-export-actions">
            <button
              className="btn btn-outline btn-sm"
              type="button"
              disabled={allTotal === 0}
              onClick={() => setExportOf('tab')}
              title="Download this tab (with the search and status filter) for a month or date range"
            >
              <FileSpreadsheet size={12} />Excel (this tab)
            </button>
            <button
              className="btn btn-outline btn-sm"
              type="button"
              disabled={allTotal === 0}
              onClick={() => setExportOf('all')}
              title="Summary and one sheet per category, for a month or date range"
            >
              <FileSpreadsheet size={12} />Excel (all tabs)
            </button>
          </div>
        </div>

        <div className="report-modal-table">
          <DataTable
            columns={TABLE_COLUMNS}
            data={rows.items}
            pageSize={PAGE_SIZE}
            server={rows.server}
            rowStep={100}
            emptyState={rows.loading ? <div className="data-table-empty" /> : (
              <div className="empty-state">
                <div className="empty-state-title">{rows.error ? 'Could not load the transactions' : 'No transactions in this category'}</div>
                <div className="empty-state-desc">{rows.error || `Nothing in the current filters falls under ${tab.label}.`}</div>
              </div>
            )}
          />
        </div>
      </div>

      {rows.loading && <ScreenLoader label="Loading transactions…" />}

      {exportOf && (
        <ExportPeriodDialog
          reportName={title}
          note={exportOf === 'tab'
            ? `${tab.label} tab${search.trim() || statusFilter !== 'all' ? ', search / status filter applied' : ''}`
            : 'Summary and one sheet per category'}
          source={exportSource('category', scope, exportOf === 'tab' ? tabTotal : allTotal, exportOf === 'tab' ? view : {})}
          recordLabel="transactions"
          initialPeriod={period}
          onCancel={() => setExportOf(null)}
          onExport={runExport}
        />
      )}
    </div>
  )
}
