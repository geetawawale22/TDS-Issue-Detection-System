import { useEffect, useMemo, useRef, useState } from 'react'
import { X, Download, FileSpreadsheet, FileText, CalendarDays } from 'lucide-react'
import DateInput from '@/components/Common/DateInput'
import {
  DATE_BASES, monthLabel, monthRange, monthsIn, rowsInPeriod,
} from '@/utils/reportPeriod'

const FORMATS = {
  csv: { label: 'CSV', icon: Download },
  excel: { label: 'Excel', icon: FileSpreadsheet },
  pdf: { label: 'PDF', icon: FileText },
}

const MODES = [
  { id: 'month', label: 'Month' },
  { id: 'range', label: 'Date range' },
  { id: 'all', label: 'All dates' },
]

// Above this the browser cannot build the workbook (every row is on two sheets).
export const MAX_EXCEL_ROWS = 100_000

/**
 * Asked before every report export: which month or date range to export.
 * `rows` are the report's source rows (they give the months on offer and
 * the "N records" preview); `onExport(period)` does the download.
 *
 * A report whose rows are on the server gives `source` instead of `rows`:
 * { total, months(basis) -> [{ month, count }], count(period) }. Its
 * `onExport(period, onProgress)` then loads the rows, and the dialog shows
 * how far it has come until the promise settles.
 */
export default function ExportPeriodDialog({
  format, reportName, rows, source, initialPeriod, recordLabel = 'records', note, onCancel, onExport,
}) {
  const [mode, setMode] = useState(initialPeriod?.mode ?? 'month')
  const [basis, setBasis] = useState(initialPeriod?.basis ?? 'postingDate')
  const sourceRef = useRef(source)
  sourceRef.current = source
  const onServer = Boolean(source)
  const [serverMonths, setServerMonths] = useState(null) // null while loading
  const [rangeCount, setRangeCount] = useState(null)
  const [error, setError] = useState('')
  const [exported, setExported] = useState(null) // rows loaded so far while an export runs
  const cancelledRef = useRef(false)
  useEffect(() => {
    cancelledRef.current = false
    return () => { cancelledRef.current = true }
  }, [])
  useEffect(() => {
    if (!onServer) return undefined
    let cancelled = false
    setServerMonths(null)
    sourceRef.current.months(basis)
      .then((list) => { if (!cancelled) setServerMonths(list) })
      .catch((err) => { if (!cancelled) { setServerMonths([]); setError(err.message) } })
    return () => { cancelled = true }
  }, [onServer, basis])
  const monthCounts = useMemo(() => new Map((serverMonths || []).map((m) => [m.month, m.count])), [serverMonths])
  const months = useMemo(
    // Oldest month first in the picker.
    () => (onServer ? [...monthCounts.keys()] : monthsIn(rows, basis)).slice().sort(),
    [onServer, monthCounts, rows, basis],
  )
  const [month, setMonth] = useState(
    initialPeriod?.mode === 'month' && initialPeriod.from ? initialPeriod.from.slice(0, 7) : '',
  )
  const [from, setFrom] = useState(initialPeriod?.mode === 'range' ? initialPeriod.from : '')
  const [to, setTo] = useState(initialPeriod?.mode === 'range' ? initialPeriod.to : '')

  // Latest month with data by default, and again if the basis has no such month.
  useEffect(() => {
    if (!months.includes(month)) setMonth(months[months.length - 1] ?? '')
  }, [months, month])

  useEffect(() => {
    const onKey = (e) => { if (e.key === 'Escape') onCancel() }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [onCancel])

  const period = useMemo(() => {
    if (mode === 'month') return month ? { mode, basis, ...monthRange(month) } : null
    // A range needs both dates.
    if (mode === 'range') return from && to ? { mode, basis, from, to } : null
    return { mode: 'all', basis, from: '', to: '' }
  }, [mode, basis, month, from, to])

  const rangeInvalid = mode === 'range' && from && to && from > to
  useEffect(() => {
    if (!onServer || mode !== 'range' || !period || rangeInvalid) return undefined
    let cancelled = false
    setRangeCount(null)
    const timer = setTimeout(() => {
      sourceRef.current.count(period)
        .then((total) => { if (!cancelled) setRangeCount(total) })
        .catch((err) => { if (!cancelled) setError(err.message) })
    }, 300)
    return () => { cancelled = true; clearTimeout(timer) }
  }, [onServer, mode, period, rangeInvalid])

  let count = 0 // null while the server is counting
  if (period && !rangeInvalid) {
    if (!onServer) count = rowsInPeriod(rows, period).length
    else if (mode === 'month') count = serverMonths ? monthCounts.get(month) || 0 : null
    else if (mode === 'range') count = rangeCount
    else count = source.total
  } else if (onServer && mode === 'month' && !serverMonths) count = null
  const tooManyForExcel = onServer && format === 'excel' && count > MAX_EXCEL_ROWS
  const exporting = exported != null

  async function startExport() {
    if (!onServer) {
      onExport(period)
      return
    }
    setError('')
    setExported(0)
    try {
      await onExport(period, (done) => {
        if (cancelledRef.current) throw new Error('Export cancelled.')
        setExported(done)
      })
    } catch (err) {
      if (cancelledRef.current) return
      setError(err.message || 'The export failed.')
      setExported(null)
    }
  }
  const { label: formatLabel, icon: FormatIcon } = FORMATS[format] ?? FORMATS.csv

  let hint = count == null ? 'Counting…' : `${count.toLocaleString()} ${recordLabel} in this period.`
  if (error) hint = error
  else if (exporting) hint = `Preparing the file… ${exported.toLocaleString()} of ${(count || 0).toLocaleString()} ${recordLabel}`
  else if (tooManyForExcel) hint = `${count.toLocaleString()} ${recordLabel} are too many for one Excel file (limit ${MAX_EXCEL_ROWS.toLocaleString()}). Choose a shorter period, or export CSV.`
  else if (mode === 'month' && months.length === 0 && count != null) hint = 'No dated rows to export.'
  else if (mode === 'range' && (!from || !to)) hint = 'Choose both a from date and a to date.'
  else if (rangeInvalid) hint = 'The from date is after the to date.'

  return (
    // Stop clicks here reaching a report viewer behind it, whose backdrop
    // click would close the viewer too.
    <div className="modal-overlay export-period-overlay" onClick={(e) => { e.stopPropagation(); onCancel() }}>
      <div
        className="export-period-card"
        role="dialog"
        aria-modal="true"
        aria-labelledby="export-period-title"
        onClick={(e) => e.stopPropagation()}
      >
        <div className="report-modal-header">
          <div style={{ minWidth: 0 }}>
            <h3 id="export-period-title" className="settings-card-title">Export {formatLabel}</h3>
            <p className="report-modal-desc">{reportName}{note ? ` · ${note}` : ''}</p>
          </div>
          <button className="issue-drawer-close" onClick={onCancel} aria-label="Close">
            <X size={16} />
          </button>
        </div>

        <div className="export-period-body">
          <div className="export-period-label"><CalendarDays size={13} />Which period should be exported?</div>

          <div className="export-period-modes" role="radiogroup" aria-label="Period">
            {MODES.map((m) => (
              <button
                key={m.id}
                type="button"
                role="radio"
                aria-checked={mode === m.id}
                className={`report-tab ${mode === m.id ? 'active' : ''}`}
                onClick={() => setMode(m.id)}
              >
                {m.label}
              </button>
            ))}
          </div>

          {mode !== 'all' && (
            <label className="export-period-field">
              <span>Date based on</span>
              <select className="filter-select" value={basis} onChange={(e) => setBasis(e.target.value)}>
                {DATE_BASES.map((b) => <option key={b.id} value={b.id}>{b.label}</option>)}
              </select>
            </label>
          )}

          {mode === 'month' && (
            <label className="export-period-field">
              <span>Month</span>
              <select className="filter-select" value={month} onChange={(e) => setMonth(e.target.value)} disabled={months.length === 0}>
                {months.map((m) => <option key={m} value={m}>{monthLabel(m)}</option>)}
              </select>
            </label>
          )}

          {mode === 'range' && (
            <div className="export-period-range">
              <label className="export-period-field">
                <span>From</span>
                <DateInput value={from} onChange={(value) => { setFrom(value); if (value && to && to < value) setTo('') }} aria-label="From date" />
              </label>
              <label className="export-period-field">
                <span>To</span>
                <DateInput value={to} min={from || undefined} onChange={setTo} aria-label="To date" />
              </label>
            </div>
          )}

          <p className={`export-period-hint ${count === 0 || tooManyForExcel || error ? 'is-empty' : ''}`}>{hint}</p>
        </div>

        <div className="export-period-actions">
          <button className="btn btn-outline btn-sm" type="button" onClick={onCancel}>Cancel</button>
          <button
            className="btn btn-primary btn-sm"
            type="button"
            disabled={!period || rangeInvalid || !count || tooManyForExcel || exporting}
            onClick={startExport}
          >
            <FormatIcon size={12} />{exporting ? 'Exporting…' : `Export ${formatLabel}`}
          </button>
        </div>
      </div>
    </div>
  )
}
