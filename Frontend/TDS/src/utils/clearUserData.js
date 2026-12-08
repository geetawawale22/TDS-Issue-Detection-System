// What this browser keeps of a user's work: the last upload / SAP pull
// (localStorage + IndexedDB), LDC page and SAP Data API panel state, the SAP
// job being followed, and the company / FY picked. Cleared on sign-out, and on
// sign-in when it belongs to another user, so the next person on a shared
// browser never sees it. Every app key starts with "tds_" or "tds.".
import { clearCachedUpload } from './uploadCache'

// Id of the user the data in this browser belongs to.
const DATA_OWNER_KEY = 'tds_data_owner'
const APP_KEY = /^tds[_.]/

function removeAppKeys(storage) {
  try {
    Object.keys(storage).filter((key) => APP_KEY.test(key)).forEach((key) => storage.removeItem(key))
  } catch {
    // Storage blocked: nothing was kept there either.
  }
}

/** Removes every app key (sign-in token included) and the IndexedDB upload copy. */
export async function clearUserData() {
  removeAppKeys(window.localStorage)
  removeAppKeys(window.sessionStorage)
  await clearCachedUpload()
}

export function readDataOwner() {
  try {
    return window.localStorage.getItem(DATA_OWNER_KEY)
  } catch {
    return null
  }
}

export function writeDataOwner(userId) {
  try {
    window.localStorage.setItem(DATA_OWNER_KEY, String(userId))
  } catch {
    // Storage blocked: the next sign-in clears whatever is there.
  }
}
