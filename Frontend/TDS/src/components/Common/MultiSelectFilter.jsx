import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronDown, Search } from 'lucide-react'
import { selectedValues } from '@/utils/multiFilter'
import './MultiSelectFilter.css'

// Checkbox dropdown used by the TDS Analysis and Reports filters. `value` is 'all' or an
// array of option values; ticking nothing (or "All") goes back to 'all'.
// Lists longer than SEARCH_FROM options get a search box at the top; at most
// MAX_SHOWN matches are drawn (thousands of vendors), typing narrows them.
const SEARCH_FROM = 7
const MAX_SHOWN = 200

export default function MultiSelectFilter({ allLabel, options, value, disabled = false, disabledTitle, onChange }) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const menuRef = useRef(null)
  const searchRef = useRef(null)
  const searchable = options.length >= SEARCH_FROM
  const selected = selectedValues(value) || []
  const selectedSet = new Set(selected)
  const labelFor = (optionValue) => options.find(([candidate]) => candidate === optionValue)?.[1] || optionValue
  const buttonLabel = selected.length === 0
    ? allLabel
    : selected.length === 1 ? labelFor(selected[0]) : `${selected.length} selected`

  useEffect(() => {
    if (disabled) setOpen(false)
  }, [disabled])

  const matches = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
    if (!words.length) return options
    return options.filter(([optionValue, label]) => {
      const text = `${optionValue} ${label}`.toLowerCase()
      return words.every((word) => text.includes(word))
    })
  }, [options, query])
  const shown = matches.slice(0, MAX_SHOWN)

  useEffect(() => {
    if (!open) return undefined
    setQuery('')
    searchRef.current?.focus()
    function handleOutsideClick(event) {
      if (menuRef.current && !menuRef.current.contains(event.target)) setOpen(false)
    }
    document.addEventListener('mousedown', handleOutsideClick)
    return () => document.removeEventListener('mousedown', handleOutsideClick)
  }, [open])

  function toggle(optionValue) {
    const next = selectedSet.has(optionValue)
      ? selected.filter((item) => item !== optionValue)
      : [...selected, optionValue]
    onChange(next.length ? next : 'all')
  }

  return (
    <div className="case-filter-menu" ref={menuRef}>
      <button
        className={`filter-select case-filter-menu-button ${selected.length ? 'has-selection' : ''}`}
        type="button"
        disabled={disabled}
        title={disabled ? disabledTitle : selected.map(labelFor).join(', ') || undefined}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((next) => !next)}
      >
        <span>{buttonLabel}</span>
        <ChevronDown size={14} />
      </button>
      {open && !disabled && (
        <div className={`case-filter-menu-list ${searchable ? 'searchable-select-list' : ''}`}>
          {searchable && (
            <div className="searchable-select-search">
              <Search size={13} />
              <input
                ref={searchRef}
                type="text"
                value={query}
                placeholder="Search…"
                aria-label={`Search ${allLabel}`}
                onChange={(event) => setQuery(event.target.value)}
                onKeyDown={(event) => {
                  if (event.key === 'Escape') { event.stopPropagation(); setOpen(false) }
                  // Enter ticks the only match left.
                  if (event.key === 'Enter' && matches.length === 1) toggle(matches[0][0])
                }}
              />
            </div>
          )}
          <div className={searchable ? 'searchable-select-options' : undefined} role="listbox" aria-multiselectable="true">
            {!query.trim() && (
            <button
              className={`case-filter-menu-option ${selected.length === 0 ? 'is-active' : ''}`}
              type="button"
              role="option"
              aria-selected={selected.length === 0}
              onClick={() => onChange('all')}
            >
              <input type="checkbox" readOnly tabIndex={-1} checked={selected.length === 0} />
              {allLabel}
            </button>
            )}
            {shown.map(([optionValue, label]) => (
              <button
                className={`case-filter-menu-option ${selectedSet.has(optionValue) ? 'is-active' : ''}`}
                type="button"
                key={optionValue}
                role="option"
                aria-selected={selectedSet.has(optionValue)}
                onClick={() => toggle(optionValue)}
              >
                <input type="checkbox" readOnly tabIndex={-1} checked={selectedSet.has(optionValue)} />
                {label}
              </button>
            ))}
            {searchable && matches.length === 0 && <div className="searchable-select-note">No matches</div>}
            {matches.length > MAX_SHOWN && (
              <div className="searchable-select-note">
                Showing {MAX_SHOWN} of {matches.length.toLocaleString('en-IN')} — type to narrow down
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  )
}
