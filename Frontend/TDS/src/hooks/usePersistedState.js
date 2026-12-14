import { useState } from 'react'

// useState whose value is kept in sessionStorage, so a page's filters survive
// a refresh or leaving the page and coming back. sessionStorage (not
// localStorage): it lasts until the browser tab is closed, like the table page
// (hooks/usePager). Keys start with "tds." so sign-out clears them
// (utils/clearUserData.js). Values must be JSON (strings, numbers, arrays, objects).
const PREFIX = 'tds.state.'

export function readPersisted(key, fallback) {
  try {
    const raw = window.sessionStorage.getItem(PREFIX + key)
    if (raw != null) return JSON.parse(raw)
  } catch {
    // Storage blocked or bad JSON: start from the default.
  }
  return fallback
}

export function writePersisted(key, value) {
  try {
    if (value === undefined) window.sessionStorage.removeItem(PREFIX + key)
    else window.sessionStorage.setItem(PREFIX + key, JSON.stringify(value))
  } catch {
    // Storage full or blocked: the value just isn't kept.
  }
}

/**
 * [value, setValue] like useState, restored from sessionStorage under `key`.
 * `isValid(saved)` can reject a stored value (e.g. an option that no longer
 * exists); the initial value is used instead.
 */
export default function usePersistedState(key, initial, isValid = null) {
  const [value, setValue] = useState(() => {
    const fallback = typeof initial === 'function' ? initial() : initial
    const saved = readPersisted(key, undefined)
    if (saved === undefined) return fallback
    if (isValid && !isValid(saved)) return fallback
    return saved
  })

  function update(next) {
    setValue((prev) => {
      const resolved = typeof next === 'function' ? next(prev) : next
      writePersisted(key, resolved)
      return resolved
    })
  }

  return [value, update]
}

// Links (Dashboard → TDS Analysis with ?severity=…) apply their filters on
// arrival. After a browser refresh the URL still has them, but the user may
// have changed filters since; on the first mount after a page load, a link
// whose filters were already applied in this tab is not applied again.
const firstMountSeen = new Set()

/** True only the first time it is asked for `name` since the page loaded. */
export function isFirstMountAfterLoad(name) {
  if (firstMountSeen.has(name)) return false
  firstMountSeen.add(name)
  return true
}
