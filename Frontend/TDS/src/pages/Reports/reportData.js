import { useEffect, useRef, useState } from 'react'
import reportsService, { reportParams } from '@/services/reportsService'
import usePager from '@/hooks/usePager'
import { saveBlob } from '@/utils/csvExport'
import { createWorkbook } from '@/utils/xlsxWriter'
import { CATEGORY_REPORT_COLUMNS, REPORT_CATEGORIES, categoryWorkbook } from '@/utils/reportBuilders'
import { ISSUE_STATUS_COLUMNS, issueStatusWorkbook, prepareIssueStatusRows } from '@/utils/issueStatusReport'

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

  // The kept page can be past the end (the view has fewer rows now): the
  // server then sends no rows, so go to the last page there is.
  const settled = !state.loading && !state.error && state.viewKey === viewKey
  const lastPage = Math.max(1, Math.ceil((state.totals.total || 0) / pageSize))
  const { setPage } = pager
  useEffect(() => {
    if (settled && state.items.length === 0 && page > lastPage) setPage(lastPage)
  }, [settled, state.items.length, page, lastPage]) // eslint-disable-line react-hooks/exhaustive-deps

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
    // Every row: the categories, one after the other.
    allTabs: REPORT_CATEGORIES.map((c) => c.id),
    prepare: (rows) => rows,
    workbook: categoryWorkbook,
  },
  'issue-status': {
    columns: ISSUE_STATUS_COLUMNS,
    allTabs: ['all'],
    prepare: (rows) => prepareIssueStatusRows(rows),
    workbook: issueStatusWorkbook,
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

/** One tab as a workbook with a single sheet. */
function tabWorkbook(book, sheetName, columns) {
  const sheet = book.sheet(sheetName, columns)
  let count = 0
  return {
    add(rows) {
      const before = count
      sheet.add(rows.map((row, i) => ({ ...row, serial: before + i + 1 })))
      count += rows.length
    },
    finish() {},
  }
}

/**
 * Download a saved report for one period as Excel: every sheet, or with
 * `tab` ({ view, sheetName }) only that tab with its filters. Rows go into the
 * file as each page arrives, so lakhs of rows do not fill the browser's memory.
 */
export async function exportReport({ kind, scope, period, filename, tab, onProgress }) {
  const report = REPORTS[kind]
  const params = reportParams({ ...scope, period })
  const book = createWorkbook()
  const sheets = tab ? tabWorkbook(book, tab.sheetName, report.columns) : report.workbook(book)
  let done = 0
  await reportsService.eachPage(kind, params, tab?.view ?? {}, tab ? [tab.view.tab] : report.allTabs, (items) => {
    sheets.add(report.prepare(items))
    done += items.length
    onProgress(done)
  })
  sheets.finish()
  saveBlob(filename, book.finish())
}
