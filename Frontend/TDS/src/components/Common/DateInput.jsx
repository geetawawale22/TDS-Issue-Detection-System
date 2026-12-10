import { useEffect, useRef, useState } from 'react'
import { CalendarDays, ChevronLeft, ChevronRight, X } from 'lucide-react'
import { formatDate, formatMonth } from '@/utils/utils'

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec']

// The browser's own date box shows the date in the laptop's language order
// (mm/dd/yyyy on US-English browsers). This box always shows dd-mm-yyyy
// (mm-yyyy for a month) and still opens the browser's calendar to pick.
// Values stay yyyy-mm-dd / yyyy-mm, the same as the native input.
// A date outside min/max is never accepted, so a To date can't fall before its From date.
export default function DateInput({
  value = '',
  onChange,
  type = 'date',
  min,
  max,
  className = 'filter-input',
  placeholder,
  disabled = false,
  clearable = true,
  'aria-label': ariaLabel,
}) {
  const nativeRef = useRef(null)
  const boxRef = useRef(null)
  const [monthOpen, setMonthOpen] = useState(false)
  const isMonth = type === 'month'
  const text = value ? (isMonth ? formatMonth(value) : formatDate(value)) : ''

  const accept = (next) => {
    if (next && ((min && next < min) || (max && next > max))) return
    onChange(next)
  }

  const open = () => {
    if (disabled) return
    if (isMonth) {
      setMonthOpen((v) => !v)
      return
    }
    const input = nativeRef.current
    try {
      input.showPicker()
    } catch {
      input.focus()
    }
  }

  return (
    <div
      ref={boxRef}
      className={`date-input ${className} ${disabled ? 'is-disabled' : ''}`}
    >
      <button
        type="button"
        className="date-input-display"
        onClick={open}
        disabled={disabled}
        aria-label={ariaLabel}
        aria-haspopup="dialog"
      >
        <span className={text ? 'date-input-text' : 'date-input-placeholder'}>
          {text || placeholder || (isMonth ? 'mm-yyyy' : 'dd-mm-yyyy')}
        </span>
      </button>
      {clearable && value && !disabled && (
        <button type="button" className="date-input-clear" onClick={() => onChange('')} aria-label="Clear date" title="Clear">
          <X size={12} />
        </button>
      )}
      <CalendarDays size={14} className="date-input-icon" aria-hidden="true" />
      {!isMonth && (
        <input
          ref={nativeRef}
          className="date-input-native"
          type="date"
          tabIndex={-1}
          aria-hidden="true"
          value={value || ''}
          min={min || undefined}
          max={max || undefined}
          onChange={(e) => accept(e.target.value)}
        />
      )}
      {isMonth && monthOpen && (
        <MonthPicker
          value={value}
          min={min}
          max={max}
          boxRef={boxRef}
          onPick={(next) => { accept(next); setMonthOpen(false) }}
          onClose={() => setMonthOpen(false)}
        />
      )}
    </div>
  )
}

// Browsers other than Chrome/Edge have no month box, so the month list is our own.
function MonthPicker({ value, min, max, boxRef, onPick, onClose }) {
  const [year, setYear] = useState(() => Number((value || '').slice(0, 4)) || new Date().getFullYear())

  useEffect(() => {
    const onDown = (e) => { if (!boxRef.current?.contains(e.target)) onClose() }
    const onKey = (e) => { if (e.key === 'Escape') onClose() }
    document.addEventListener('mousedown', onDown)
    document.addEventListener('keydown', onKey)
    return () => {
      document.removeEventListener('mousedown', onDown)
      document.removeEventListener('keydown', onKey)
    }
  }, [boxRef, onClose])

  return (
    <div className="date-input-month-pop" role="dialog" aria-label="Pick a month">
      <div className="date-input-month-head">
        <button type="button" onClick={() => setYear((y) => y - 1)} aria-label="Previous year"><ChevronLeft size={14} /></button>
        <strong>{year}</strong>
        <button type="button" onClick={() => setYear((y) => y + 1)} aria-label="Next year"><ChevronRight size={14} /></button>
      </div>
      <div className="date-input-month-grid">
        {MONTHS.map((label, i) => {
          const key = `${year}-${String(i + 1).padStart(2, '0')}`
          const outside = (min && key < min.slice(0, 7)) || (max && key > max.slice(0, 7))
          return (
            <button
              key={key}
              type="button"
              className={key === value ? 'is-selected' : ''}
              disabled={Boolean(outside)}
              onClick={() => onPick(key)}
            >
              {label}
            </button>
          )
        })}
      </div>
    </div>
  )
}
