import { useId, useState } from 'react'
import { ChevronLeft, ChevronRight } from 'lucide-react'
import './Common.css'

const fmt = (n) => Number(n).toLocaleString('en-IN')

/** Page numbers to show: first, last, and the current page with one either side; gaps as '…'. */
export function pageList(current, totalPages, delta = 1) {
  const pages = []
  for (let i = 1; i <= totalPages; i++) {
    if (i === 1 || i === totalPages || (i >= current - delta && i <= current + delta)) pages.push(i)
    else if (pages[pages.length - 1] !== '…') pages.push('…')
  }
  return pages
}

/** ‹ 1 … 4 5 6 … 100 › - or ‹ Page N › when the total is not known. */
export function PageButtons({ page, totalPages, onPageChange, disabled = false, hasMore = false }) {
  const last = totalPages ?? null
  return (
    <>
      <button
        type="button"
        className="table-page-btn"
        disabled={disabled || page <= 1}
        onClick={() => onPageChange(page - 1)}
        aria-label="Previous page"
        title="Previous page"
      >
        <ChevronLeft size={13} />
      </button>
      {last == null
        ? <span className="table-page-current">Page {fmt(page)}</span>
        : pageList(page, last).map((p, i) => (
            p === '…'
              ? <span key={`gap-${i}`} className="table-page-gap">…</span>
              : <button
                  key={`page-${p}`}
                  type="button"
                  className={`table-page-btn ${page === p ? 'active' : ''}`}
                  disabled={disabled}
                  aria-current={page === p ? 'page' : undefined}
                  onClick={() => page !== p && onPageChange(p)}
                >{fmt(p)}</button>
          ))}
      <button
        type="button"
        className="table-page-btn"
        disabled={disabled || (last == null ? !hasMore : page >= last)}
        onClick={() => onPageChange(page + 1)}
        aria-label="Next page"
        title="Next page"
      >
        <ChevronRight size={13} />
      </button>
    </>
  )
}

/**
 * Pager bar used under every paginated table:
 *   Showing 1–100 of 7,400 · Rows per page [100] · ‹ 1 … 74 … 74 › · Go to page [__] Go
 *
 * total        rows in all pages; null when the source cannot say (the SAP
 *              preview), then `hasMore` says whether a next page exists.
 * summary      optional text in place of "Showing x–y of z".
 * hideWhenSingle  hide the bar when everything fits on the smallest page size.
 */
export default function Pagination({
  page,
  pageSize,
  total,
  onPageChange,
  onPageSizeChange,
  pageSizeOptions,
  disabled = false,
  hasMore = false,
  summary,
  hideWhenSingle = true,
  className = '',
}) {
  const id = useId()
  const [draft, setDraft] = useState('')
  const knownTotal = total != null
  const totalPages = knownTotal ? Math.max(1, Math.ceil(total / pageSize)) : null
  const current = knownTotal ? Math.min(Math.max(1, page), totalPages) : Math.max(1, page)
  const options = pageSizeOptions?.length
    ? [...new Set([...pageSizeOptions, pageSize])].sort((a, b) => a - b)
    : null

  if (hideWhenSingle && knownTotal) {
    const smallest = options ? options[0] : pageSize
    if (total <= smallest && totalPages <= 1) return null
  }

  const canJump = knownTotal ? totalPages > 1 : (current > 1 || hasMore)

  function jump() {
    const wanted = parseInt(draft, 10)
    setDraft('')
    if (!Number.isFinite(wanted)) return
    const target = Math.max(1, knownTotal ? Math.min(wanted, totalPages) : wanted)
    if (target !== current) onPageChange(target)
  }

  const first = (current - 1) * pageSize + 1
  const info = summary ?? (
    knownTotal
      ? (total === 0 ? 'No results' : `Showing ${fmt(first)}–${fmt(Math.min(current * pageSize, total))} of ${fmt(total)}`)
      : `Page ${fmt(current)}`
  )

  return (
    <div className={`table-pagination ${className}`.trim()}>
      <span className="table-pagination-info">{info}</span>
      <div className="table-pagination-right">
        {options && onPageSizeChange && (
          <label className="table-page-size" htmlFor={`${id}-size`}>
            Rows per page
            <select
              id={`${id}-size`}
              value={pageSize}
              disabled={disabled}
              onChange={(e) => onPageSizeChange(Number(e.target.value))}
            >
              {options.map((size) => <option key={size} value={size}>{fmt(size)}</option>)}
            </select>
          </label>
        )}
        <div className="table-pagination-controls">
          <PageButtons
            page={current}
            totalPages={totalPages}
            onPageChange={onPageChange}
            disabled={disabled}
            hasMore={hasMore}
          />
        </div>
        {canJump && (
          <div className="table-page-jump">
            <label htmlFor={`${id}-jump`}>Go to page</label>
            <input
              id={`${id}-jump`}
              type="number"
              inputMode="numeric"
              min={1}
              max={totalPages ?? undefined}
              value={draft}
              placeholder={knownTotal ? `1–${totalPages}` : String(current)}
              disabled={disabled}
              onChange={(e) => setDraft(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === 'Enter') { e.preventDefault(); jump() }
              }}
            />
            <button type="button" className="table-page-btn" disabled={disabled || draft === ''} onClick={jump}>Go</button>
          </div>
        )}
      </div>
    </div>
  )
}
