import { useState } from 'react'

// Page and rows-per-page of a paginated table, kept in sessionStorage so a
// refresh, or leaving the page and coming back, shows the same rows again.
// sessionStorage, not localStorage: it lasts until the browser tab is closed.
// Keys start with "tds." so sign-out clears them (utils/clearUserData.js).
const PREFIX = 'tds.pager.'
// Fallback when storage is blocked, so paging still works for the visit.
const memory = new Map()

function read(stateKey) {
  if (!stateKey) return {}
  try {
    const raw = window.sessionStorage.getItem(PREFIX + stateKey)
    if (raw) return JSON.parse(raw) || {}
  } catch {
    // Storage blocked or bad JSON: fall back to memory.
  }
  return memory.get(stateKey) || {}
}

function write(stateKey, value) {
  if (!stateKey) return
  memory.set(stateKey, value)
  try {
    window.sessionStorage.setItem(PREFIX + stateKey, JSON.stringify(value))
  } catch {
    // Storage blocked: memory keeps it for this visit.
  }
}

/**
 * { page, pageSize, setPage, setPageSize } for one table.
 *
 * stateKey   names the table ("pan-verification"); without one nothing is
 *            stored and the page lives only as long as the component.
 * resetKey   what the rows depend on (filters, search, company / FY, or a
 *            signature of the data). The saved page belongs to the resetKey
 *            it was chosen under: a different resetKey shows page 1, and the
 *            saved page comes back once the same resetKey does - e.g. after a
 *            refresh, when the rows have loaded again. No effect has to reset
 *            the page, so nothing can wipe it while data is still loading.
 */
export default function usePager(stateKey, { defaultPageSize = 10, resetKey = '' } = {}) {
  const [saved, setSaved] = useState(() => read(stateKey))
  const [savedFor, setSavedFor] = useState(stateKey)
  let current = saved
  if (savedFor !== stateKey) {
    // A different table (e.g. another tab of the same page): load its own state.
    current = read(stateKey)
    setSavedFor(stateKey)
    setSaved(current)
  }

  const key = String(resetKey ?? '')
  const pageSize = Number(current.pageSize) > 0 ? Number(current.pageSize) : defaultPageSize
  const page = current.resetKey === key && Number(current.page) > 0 ? Number(current.page) : 1

  function update(next) {
    setSaved(next)
    write(stateKey, next)
  }

  function setPage(next) {
    const value = typeof next === 'function' ? next(page) : next
    update({ ...current, page: Math.max(1, Math.floor(Number(value)) || 1), pageSize, resetKey: key })
  }

  function setPageSize(size) {
    // A new page size starts at page 1: the old page number points at other rows.
    update({ ...current, page: 1, pageSize: Number(size), resetKey: key })
  }

  return { page, pageSize, setPage, setPageSize }
}
