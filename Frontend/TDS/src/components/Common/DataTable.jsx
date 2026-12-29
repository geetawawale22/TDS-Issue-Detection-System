import { Fragment, memo, useState, useMemo } from 'react'
import { ChevronUp, ChevronDown } from 'lucide-react'
import usePager from '@/hooks/usePager'
import Pagination, { PageButtons } from './Pagination'
import './Common.css'

// Up to 5,000 rows a page (the most any API serves in one page).
export const STANDARD_PAGE_SIZES = [10, 25, 50, 100, 200, 500, 1000, 2000, 5000]

/** Rows-per-page choices: from a tenth of the table's default size up to 5,000. */
export function pageSizeChoices(defaultSize) {
  const choices = STANDARD_PAGE_SIZES.filter((size) => size >= Math.min(10, defaultSize) && size >= defaultSize / 10)
  return [...new Set([...choices, defaultSize])].sort((a, b) => a - b)
}

// What the rows are, cheaply: count plus the first and last row. The saved
// page belongs to this, so new rows (filters, a new run) start at page 1 while
// a refresh that loads the same rows again goes back to the saved page.
function signatureOf(rows) {
  if (!rows?.length) return '0'
  const sig = (row) => {
    if (row == null) return ''
    if (row.id != null) return `#${row.id}`
    try { return JSON.stringify(row).slice(0, 200) } catch { return '?' }
  }
  return `${rows.length}|${sig(rows[0])}|${sig(rows[rows.length - 1])}`
}

// A row of a `rowStep` table: drawn once, not again when something else on the page changes.
const PlainRow = memo(function PlainRow({ row, columns }) {
  return (
    <tr>
      {columns.map((col) => (
        <td key={col.key || col.header} className={col.cellClassName}>
          {col.render ? col.render(row) : row[col.key]}
        </td>
      ))}
    </tr>
  )
})

export default function DataTable({
  columns,
  data,
  onRowClick,
  pageSize: defaultPageSize = 10,
  // Rows-per-page choices; defaults to sizes around `pageSize`.
  pageSizeOptions,
  emptyState = null,
  expandedRowKey,
  renderExpandedRow,
  renderPreHeaderCell,
  // Opt-in, not automatic: several tables on a page can each use DataTable
  // (e.g. Issues' own validation-status tabs), and one floating corner
  // button per paginated table would be visual noise / could stack on top
  // of each other. Pass this only on the one table a page treats as its
  // primary list.
  showFloatingPager = false,
  // Names the table so its page and rows per page are kept (sessionStorage)
  // across a refresh or leaving the page and coming back.
  stateKey,
  // What the rows depend on (filters etc.); a change goes back to page 1.
  // Defaults to a signature of `data`.
  resetKey,
  // Optional (row) => className, e.g. to highlight rows that need attention.
  rowClassName,
  // Rows paged by the server: `data` is the page on show and
  // { total, page, onPageChange, pageSize?, onPageSizeChange?, loading? }
  // come from the caller. With onSort (+ sortKey, sortDir) the server sorts
  // and only columns with `sortable` can be sorted; without it the rows on
  // the page are sorted here.
  server = null,
  // Rows drawn at first; more are added while scrolling down. For wide tables
  // with thousands of rows a page, which take seconds to draw at once. Plain
  // rows only (no onRowClick, expanded row or rowClassName); keep `columns` constant.
  rowStep = null,
  // Optional text in place of the pager's "Showing x–y of z".
  pagerSummary,
}) {
  const dataSignature = useMemo(() => signatureOf(data), [data])
  const pager = usePager(server ? null : stateKey, {
    defaultPageSize,
    resetKey: resetKey ?? dataSignature,
  })
  const serverSorts = Boolean(server?.onSort)
  const [ownSortKey, setSortKey] = useState(null)
  const [ownSortDir, setSortDir] = useState('asc')
  const page = server ? server.page : pager.page
  const pageSize = server ? (server.pageSize ?? defaultPageSize) : pager.pageSize
  const sortKey = serverSorts ? server.sortKey : ownSortKey
  const sortDir = serverSorts ? server.sortDir : ownSortDir
  const canSort = (col) => Boolean(col.key) && (!serverSorts || Boolean(col.sortable))
  const setPage = server ? server.onPageChange : pager.setPage
  const setPageSize = server ? server.onPageSizeChange : pager.setPageSize
  const sizeOptions = pageSizeOptions ?? pageSizeChoices(defaultPageSize)

  const sorted = useMemo(() => {
    if (serverSorts || !sortKey) return data
    const sortColumn = columns.find((col) => col.key === sortKey)
    const valueForSort = (row) => sortColumn?.sortValue ? sortColumn.sortValue(row) : row[sortKey]
    return [...data].sort((a, b) => {
      const av = valueForSort(a), bv = valueForSort(b)
      if (av === bv) return 0
      if (av == null) return 1
      if (bv == null) return -1
      const cmp = String(av).localeCompare(String(bv), undefined, { numeric: true, sensitivity: 'base' })
      return sortDir === 'asc' ? cmp : -cmp
    })
  }, [columns, data, sortKey, sortDir, serverSorts])

  const totalRows = server ? server.total : sorted.length
  const totalPages = Math.max(1, Math.ceil(totalRows / pageSize))
  // A saved page past the end (fewer rows now) shows the last page.
  const currentPage = Math.min(Math.max(1, page), totalPages)

  const pageData = server ? sorted : sorted.slice((currentPage - 1) * pageSize, currentPage * pageSize)

  // New rows start again from the first `rowStep`.
  const [drawn, setDrawn] = useState({ rows: null, count: 0 })
  const drawnCount = !rowStep ? pageData.length : drawn.rows === pageData ? drawn.count : rowStep
  const drawnRows = drawnCount < pageData.length ? pageData.slice(0, drawnCount) : pageData

  function drawMoreNearEnd(e) {
    const { scrollHeight, scrollTop, clientHeight } = e.currentTarget
    if (scrollHeight - scrollTop - clientHeight < 1500) setDrawn({ rows: pageData, count: drawnCount + rowStep })
  }

  // Columns sharing a `group` get one merged header cell above them (e.g.
  // "TDS Applicable" over Section / Rate / Amount). Off unless a column sets it.
  const groupSpans = useMemo(() => {
    if (!columns.some((col) => col.group)) return null
    const spans = []
    for (const col of columns) {
      const last = spans[spans.length - 1]
      if (last && col.group && last.group === col.group) last.size += 1
      else spans.push({ group: col.group || null, size: 1, className: col.groupClassName })
    }
    return spans
  }, [columns])

  function handleSort(key) {
    if (!key) return
    if (serverSorts) {
      server.onSort(key, sortKey === key && sortDir === 'asc' ? 'desc' : 'asc')
      return
    }
    if (sortKey === key) setSortDir((d) => d === 'asc' ? 'desc' : 'asc')
    else { setSortKey(key); setSortDir('asc') }
  }

  return (
    <div className="data-table-flex">
      <div className="data-table-wrapper" onScroll={drawnCount < pageData.length ? drawMoreNearEnd : undefined}>
        <table className="data-table">
          <thead>
            {renderPreHeaderCell && (
              <tr className="data-table-preheader-row">
                {columns.map((col) => (
                  <th key={`preheader-${col.key || col.header}`}>
                    {renderPreHeaderCell(col)}
                  </th>
                ))}
              </tr>
            )}
            {groupSpans && (
              <tr className="data-table-group-row">
                {groupSpans.map((span, i) => (
                  <th key={`group-${i}`} colSpan={span.size} className={span.group ? `data-table-group-cell ${span.className || ''}`.trim() : undefined}>
                    {span.group || ''}
                  </th>
                ))}
              </tr>
            )}
            <tr className={groupSpans ? 'data-table-grouped-header-row' : undefined}>
              {columns.map((col) => (
                <th
                  key={col.key || col.header}
                  onClick={() => canSort(col) && handleSort(col.key)}
                  style={{ cursor: canSort(col) ? 'pointer' : 'default' }}
                  className={col.headerClassName}
                >
                  <div style={{ display: 'flex', alignItems: 'center', gap: 4 }}>
                    {col.header}
                    {col.key && sortKey === col.key && (
                      sortDir === 'asc'
                        ? <ChevronUp size={11} />
                        : <ChevronDown size={11} />
                    )}
                  </div>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {pageData.length === 0 ? (
              <tr>
                <td colSpan={columns.length} style={{ padding: 0 }}>
                  {emptyState ?? <div className="data-table-empty">No data found</div>}
                </td>
              </tr>
            ) : (
              drawnRows.map((row, i) => {
                const rowKey = row.id ?? i
                if (rowStep) return <PlainRow key={rowKey} row={row} columns={columns} />
                const isExpanded = renderExpandedRow && expandedRowKey === rowKey
                return (
                  <Fragment key={rowKey}>
                    <tr
                      className={[onRowClick && 'data-table-row-clickable', rowClassName?.(row)].filter(Boolean).join(' ') || undefined}
                      onClick={() => onRowClick && onRowClick(row)}
                      style={{ cursor: onRowClick ? 'pointer' : 'default' }}
                    >
                      {columns.map((col) => (
                        <td key={col.key || col.header} className={col.cellClassName}>
                          {col.render ? col.render(row, (currentPage - 1) * pageSize + i) : row[col.key]}
                        </td>
                      ))}
                    </tr>
                    {isExpanded && (
                      <tr>
                        <td colSpan={columns.length} style={{ padding: 0 }}>
                          {renderExpandedRow(row)}
                        </td>
                      </tr>
                    )}
                  </Fragment>
                )
              })
            )}
          </tbody>
        </table>
      </div>

      {/* Fixed to the bottom-right of the screen (not scroll-position
          dependent) for as long as this table — often 50+ rows tall — is on
          the page, so switching pages never requires scrolling down to
          reach the "real" pagination bar first. Opt-in via
          showFloatingPager (see prop docs above) so it only appears on a
          page's one primary table, not every paginated table at once. */}
      {showFloatingPager && totalPages > 1 && (
        <div className="table-pagination-float">
          <div className="table-pagination-float-inner">
            <PageButtons page={currentPage} totalPages={totalPages} onPageChange={setPage} disabled={server?.loading} />
          </div>
        </div>
      )}

      <Pagination
        page={currentPage}
        pageSize={pageSize}
        total={totalRows}
        onPageChange={setPage}
        onPageSizeChange={setPageSize}
        pageSizeOptions={setPageSize ? sizeOptions : null}
        disabled={Boolean(server?.loading)}
        summary={pagerSummary}
      />
    </div>
  )
}
