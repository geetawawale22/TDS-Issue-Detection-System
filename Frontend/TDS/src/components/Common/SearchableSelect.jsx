import { useEffect, useMemo, useRef, useState } from 'react'
import { ChevronDown, Search } from 'lucide-react'
import './MultiSelectFilter.css'

// Long lists (thousands of vendor codes) are only drawn up to this many matches;
// typing narrows them.
const MAX_SHOWN = 200

// Single-choice dropdown with a search box at the top of its list.
// `options` is [[value, label], ...]; `value` is 'all' or one option value.
export default function SearchableSelect({
  allLabel, options, value, onChange, disabled = false, placeholder = 'Search…', 'aria-label': ariaLabel,
}) {
  const [open, setOpen] = useState(false)
  const [query, setQuery] = useState('')
  const [active, setActive] = useState(0)
  const rootRef = useRef(null)
  const searchRef = useRef(null)
  const listRef = useRef(null)

  const selectedLabel = value === 'all' ? allLabel : options.find(([optionValue]) => optionValue === value)?.[1] ?? value

  const matches = useMemo(() => {
    const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean)
    if (!words.length) return options
    return options.filter(([optionValue, label]) => {
      const text = `${optionValue} ${label}`.toLowerCase()
      return words.every((word) => text.includes(word))
    })
  }, [options, query])
  const shown = matches.slice(0, MAX_SHOWN)
  // "All" sits first while nothing is typed.
  const items = query.trim() ? shown : [['all', allLabel], ...shown]

  useEffect(() => {
    if (!open) return undefined
    setQuery('')
    searchRef.current?.focus()
    function handleOutsideClick(event) {
      if (rootRef.current && !rootRef.current.contains(event.target)) setOpen(false)
    }
    document.addEventListener('mousedown', handleOutsideClick)
    return () => document.removeEventListener('mousedown', handleOutsideClick)
  }, [open])

  useEffect(() => {
    if (disabled) setOpen(false)
  }, [disabled])

  // Start on the current choice; after typing, on the first match.
  useEffect(() => {
    const index = items.findIndex(([optionValue]) => optionValue === value)
    setActive(query.trim() || index < 0 ? 0 : index)
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, query])

  useEffect(() => {
    listRef.current?.querySelector(`[data-index="${active}"]`)?.scrollIntoView({ block: 'nearest' })
  }, [active, open])

  function choose(optionValue) {
    onChange(optionValue)
    setOpen(false)
  }

  function handleKeyDown(event) {
    if (event.key === 'ArrowDown') {
      event.preventDefault()
      setActive((index) => Math.min(index + 1, items.length - 1))
    } else if (event.key === 'ArrowUp') {
      event.preventDefault()
      setActive((index) => Math.max(index - 1, 0))
    } else if (event.key === 'Enter') {
      event.preventDefault()
      if (items[active]) choose(items[active][0])
    } else if (event.key === 'Escape') {
      event.stopPropagation()
      setOpen(false)
    }
  }

  return (
    <div className="case-filter-menu" ref={rootRef}>
      <button
        className={`filter-select case-filter-menu-button ${value !== 'all' ? 'has-selection' : ''}`}
        type="button"
        disabled={disabled}
        title={String(selectedLabel ?? '')}
        aria-label={ariaLabel}
        aria-haspopup="listbox"
        aria-expanded={open}
        onClick={() => setOpen((next) => !next)}
      >
        <span>{selectedLabel}</span>
        <ChevronDown size={14} />
      </button>
      {open && !disabled && (
        <div className="case-filter-menu-list searchable-select-list">
          <div className="searchable-select-search">
            <Search size={13} />
            <input
              ref={searchRef}
              type="text"
              value={query}
              placeholder={placeholder}
              aria-label={ariaLabel ? `Search ${ariaLabel}` : 'Search'}
              onChange={(event) => setQuery(event.target.value)}
              onKeyDown={handleKeyDown}
            />
          </div>
          <div className="searchable-select-options searchable-select-single" role="listbox" ref={listRef}>
            {items.map(([optionValue, label], index) => (
              <button
                className={`case-filter-menu-option ${optionValue === value ? 'is-active' : ''} ${index === active ? 'is-focused' : ''}`}
                type="button"
                key={optionValue}
                data-index={index}
                role="option"
                aria-selected={optionValue === value}
                title={label}
                onMouseEnter={() => setActive(index)}
                onClick={() => choose(optionValue)}
              >
                {label}
              </button>
            ))}
            {items.length === 0 && <div className="searchable-select-note">No matches</div>}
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
