import { useEffect, useRef, useState } from 'react'
import reportsService, { reportParams } from '@/services/reportsService'
import usePager from '@/hooks/usePager'
import { createCsv, downloadWorkbook } from '@/utils/csvExport'
import {
  CATEGORY_REPORT_COLUMNS, REPORT_CATEGORIES, buildCategoryReport, categoryReportSheets,
} from '@/utils/reportBuilders'
import {
  ISSUE_STATUS_COLUMNS, buildIssueStatusReport, issueStatusSheets, prepareIssueStatusRows,
} from '@/utils/issueStatusReport'

/** A value that follows `value` once it has stopped changing for `delay` ms (search boxes). */
export function useDebounced(value, delay = 400) {
  const [settled, setSettled] = useState(value)
  useEffect(() => {
    const timer = setTimeout(() => setSettled(value), delay)
    return () => clearTimeout(timer)
  }, [value, delay])
  return settled
}

/** Server data for `params` (compared by value); `reloadKey` reloads it. Keeps the last data while loading. */
export function useServerData(load, params, reloadKey = null, enabled = true) {
  const [state, setState] = useState({ data: null, loading: enabled, error: '' })
  const key = JSON.stringify(params)
  const loadRef = useRef(load)
  loadRef.current = load
  useEffect(() => {
    if (!enabled) return undefined
    let cancelled = false
    setState((prev) => ({ ...prev, loading: true, error: '' }))
    loadRef.current(JSON.parse(key))
      .then((data) => { if (!cancelled) setState({ data, loading: false, error: '' }) })
      .catch((err) => { if (!cancelled) setState({ data: null, loading: false, error: err.message || 'Could not load the saved data' }) })
    return () => { cancelled = true }
  }, [key, reloadKey, enabled])
  return state
}

/**
 * One page of a saved report for a DataTable with `server`. The page belongs
 * to the view (tab, filters, search) and sort: another view starts on page 1,
 * and its totals are worked out once, not again for every page. Page and rows
 * per page are kept across a refresh (hooks/usePager).
 */
export function useReportRows(kind, params, view, defaultPageSize) {
  const viewKey = JSON.stringify([kind, params, view])
  const [sorting, setSorting] = useState({ sortKey: null, sortDir: 'asc' })
  const { sortKey, sortDir } = sorting
  const pager = usePager(`report-${kind}`, {
    defaultPageSize,
    resetKey: JSON.stringify([viewKey, sortKey, sortDir]),
  })
  const { page, pageSize } = pager
  const [state, setState] = useState({ viewKey: '', items: [], totals: {}, loading: true, error: '' })
  const totalsKeyRef = useRef('')
  useEffect(() => {
    let cancelled = false
    const [, viewParams, viewFilters] = JSON.parse(viewKey)
    const wantTotals = totalsKeyRef.current !== viewKey
    setState((prev) => ({ ...prev, loading: true, error: '' }))
    reportsService.getRows(kind, viewParams, {
      ...viewFilters, page, page_size: pageSize, sort: sortKey || '', descending: sortDir === 'desc', totals: wantTotals,
    })
      .then(({ items, ...totals }) => {
        if (cancelled) return
        if (wantTotals) totalsKeyRef.current = viewKey
        setState((prev) => ({ viewKey, items, totals: wantTotals ? totals : prev.totals, loading: false, error: '' }))
      })
      .catch((err) => {
        if (cancelled) return
        totalsKeyRef.current = ''
        setState({ viewKey, items: [], totals: {}, loading: false, error: err.message || 'Could not load the rows' })
      })
    return () => { cancelled = true }
  }, [kind, viewKey, page, pageSize, sortKey, sortDir])
  return {
    ...state,
    server: {
      total: state.totals.total || 0,
      page,
      pageSize,
      onPageChange: pager.setPage,
      onPageSizeChange: pager.setPageSize,
      loading: state.loading,
      sortKey,
      sortDir,
      onSort: (key, dir) => setSorting({ sortKey: key, sortDir: dir }),
    },
  }
}

const REPORTS = {
  category: {
    columns: CATEGORY_REPORT_COLUMNS,
    // "All" is every category, one after the other.
    tabsOf: (tab) => (tab === 'all' ? REPORT_CATEGORIES.map((c) => c.id) : [tab]),
    prepare: (rows) => rows,
    sheets: (rows) => categoryReportSheets(buildCategoryReport(rows)),
  },
  'issue-status': {
    columns: ISSUE_STATUS_COLUMNS,
    tabsOf: (tab) => [tab],
    prepare: (rows) => prepareIssueStatusRows(rows),
    sheets: (rows) => issueStatusSheets(buildIssueStatusReport(rows)),
  },
}

/** What ExportPeriodDialog needs to know about a report's rows on the server. */
export function exportSource(kind, scope, total, view = {}) {
  const params = (period) => reportParams({ ...scope, period })
  return {
    total,
    months: (basis) => reportsService.getMonths(kind, params({ mode: 'all', basis }), view),
    count: (period) => reportsService.count(kind, params(period), view),
  }
}

/** Download a saved report for one period: CSV of a view, or the Excel workbook with every sheet. */
export async function exportReport({ kind, scope, period, format, filename, view = {}, onProgress }) {
  const report = REPORTS[kind]
  const params = reportParams({ ...scope, period })
  let done = 0
  if (format === 'csv') {
    const csv = createCsv(report.columns)
    await reportsService.eachPage(kind, params, view, report.tabsOf(view.tab || 'all'), (items) => {
      csv.add(report.prepare(items).map((row, i) => ({ ...row, serial: done + i + 1 })))
      done += items.length
      onProgress(done)
    })
    csv.download(filename)
    return
  }
  const rows = []
  await reportsService.eachPage(kind, params, {}, report.tabsOf('all'), (items) => {
    for (const row of items) rows.push(row)
    done += items.length
    onProgress(done)
  })
  downloadWorkbook(filename, report.sheets(report.prepare(rows)))
}
