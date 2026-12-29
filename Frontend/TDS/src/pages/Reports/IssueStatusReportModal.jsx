import { useMemo, useState } from 'react'
import { X, FileSpreadsheet } from 'lucide-react'
import DataTable from '@/components/Common/DataTable'
import { ScreenLoader } from '@/components/Common/PageLoader'
import SearchInput from '@/components/Common/SearchInput'
import ExportPeriodDialog from '@/components/Common/ExportPeriodDialog'
import StatusBadge from '@/components/Common/StatusBadge'
import { reportParams } from '@/services/reportsService'
import { formatCurrency } from '@/utils/utils'
import { periodFileSuffix } from '@/utils/reportPeriod'
import { AGE_BUCKETS, ISSUE_STATUS_COLUMNS, issueStatusTabs, prepareIssueStatusRows } from '@/utils/issueStatusReport'
import { exportReport, exportSource, useDebounced, useReportRows } from './reportData'

const STATUS_TONES = { open: 'danger', partial: 'warning', resolved: 'success' }
const PAGE_SIZE = 200

// Columns the server cannot sort by (the rest are SORT_COLUMNS in backend services/issue_status_report.py).
const NOT_SORTABLE = new Set(['serial', 'status', 'ageDays', 'ageBucket', 'correctionDocs', 'remark'])

const TABLE_COLUMNS = ISSUE_STATUS_COLUMNS.map((col) => ({
  key: col.id,
  header: col.label,
  headerClassName: col.numeric ? 'report-col-num' : undefined,
  cellClassName: col.numeric ? 'report-col-num' : col.wide ? 'report-col-wide' : 'report-col',
  sortable: !NOT_SORTABLE.has(col.id),
  render: col.id === 'status'
    ? (r) => <StatusBadge label={col.value(r)} tone={STATUS_TONES[r.statusGroup] ?? 'neutral'} />
    : col.id === 'remark'
      ? (r) => <div className="report-remark" title={col.value(r)}>{col.value(r) || '—'}</div>
      : (r) => {
          const v = col.value(r)
          return v == null || v === '' ? <span className="report-muted">—</span> : v
        },
}))

/**
 * Open Issues & Correction Status viewer: All / Open / Partly Corrected /
 * Resolved tabs, an age strip (click a bucket to show only those issues),
 * CSV of the tab on screen and an Excel workbook with the summaries. Rows come
 * from the server a page at a time; `scope` is the Reports page's financial
 * year and filters, `summary` its counts.
 */
export default function IssueStatusReportModal({ title, description, scope, summary, filenameBase, onClose }) {
  const [activeTab, setActiveTab] = useState('all')
  const [ageFilter, setAgeFilter] = useState(null)
  const [search, setSearch] = useState('')
  const [exportOf, setExportOf] = useState(null) // 'tab' | 'all' while the period dialog is open

  const tabs = issueStatusTabs(summary)
  const tab = tabs.find((t) => t.id === activeTab) ?? tabs[0]
  const allTotal = tabs[0].count

  const params = useMemo(() => reportParams(scope), [scope])
  const debouncedSearch = useDebounced(search.trim())
  const view = useMemo(() => ({ tab: tab.id, age: ageFilter || '', search: debouncedSearch }), [tab.id, ageFilter, debouncedSearch])
  const rows = useReportRows('issue-status', params, view, PAGE_SIZE)
  const items = useMemo(() => prepareIssueStatusRows(rows.items), [rows.items])
  const total = rows.server.total

  // Pending issues (open + partly corrected) per age bucket, for the strip.
  const pendingByAge = useMemo(() => new Map(
    (summary?.ageRows || []).map((row) => [row.id, row.open + row.partial]),
  ), [summary])

  async function runExport(period, onProgress) {
    const suffix = periodFileSuffix(period)
    const tabOnly = exportOf === 'tab'
    const fileTab = tab.id === 'all' ? 'all' : tab.sheet.toLowerCase().replace(/[^a-z0-9]+/g, '-')
    await exportReport({
      kind: 'issue-status',
      scope,
      period,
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

        <div className="report-tabs" role="tablist" aria-label="Issue status">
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

        <div className="report-age-strip" role="group" aria-label="Pending issues by age (from posting date)">
          <span className="report-age-strip-label">Pending by age</span>
          {AGE_BUCKETS.map((bucket) => (
            <button
              key={bucket.id}
              type="button"
              className={`report-category-chip report-age-chip ${ageFilter === bucket.id ? 'active' : ''}`}
              onClick={() => setAgeFilter((current) => (current === bucket.id ? null : bucket.id))}
              title={ageFilter === bucket.id ? 'Click again to show every age' : 'Show only issues of this age'}
            >
              {bucket.label} <strong>{(pendingByAge.get(bucket.id) || 0).toLocaleString()}</strong>
            </button>
          ))}
        </div>

        <div className="report-modal-toolbar">
          <div className="report-modal-filters">
            <SearchInput
              className="report-modal-search"
              placeholder="Search doc, vendor, PAN, issue, correction doc..."
              value={search}
              onChange={setSearch}
            />
            <span className="report-modal-count">
              {rows.loading ? 'Loading… ' : ''}
              {total.toLocaleString()} issue{total === 1 ? '' : 's'}
              {' · '}Pending tax impact {formatCurrency(rows.totals.pendingImpact || 0)}
            </span>
          </div>
          <div className="report-modal-export-actions">
            <button
              className="btn btn-outline btn-sm"
              type="button"
              disabled={allTotal === 0}
              onClick={() => setExportOf('tab')}
              title="Download this tab (with the search and age filter) for a month or date range"
            >
              <FileSpreadsheet size={12} />Excel (this tab)
            </button>
            <button
              className="btn btn-outline btn-sm"
              type="button"
              disabled={allTotal === 0}
              onClick={() => setExportOf('all')}
              title="Summaries by age, category and vendor, then one sheet per status"
            >
              <FileSpreadsheet size={12} />Excel (all tabs)
            </button>
          </div>
        </div>

        <div className="report-modal-table">
          <DataTable
            columns={TABLE_COLUMNS}
            data={items}
            pageSize={PAGE_SIZE}
            server={rows.server}
            rowStep={100}
            emptyState={rows.loading ? <div className="data-table-empty" /> : (
              <div className="empty-state">
                <div className="empty-state-title">{rows.error ? 'Could not load the issues' : 'No issues here'}</div>
                <div className="empty-state-desc">{rows.error || `Nothing in the current filters is ${tab.label.toLowerCase()}.`}</div>
              </div>
            )}
          />
        </div>
      </div>

      {rows.loading && <ScreenLoader label="Loading issues…" />}

      {exportOf && (
        <ExportPeriodDialog
          reportName={title}
          note={exportOf === 'tab'
            ? `${tab.label} tab${search.trim() || ageFilter ? ', search / age filter applied' : ''}`
            : 'Summaries by age, category and vendor, then one sheet per status'}
          source={exportSource('issue-status', scope, exportOf === 'tab' ? total : allTotal, exportOf === 'tab' ? view : {})}
          recordLabel="issues"
          onCancel={() => setExportOf(null)}
          onExport={runExport}
        />
      )}
    </div>
  )
}
