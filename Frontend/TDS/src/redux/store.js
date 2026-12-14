import { configureStore } from '@reduxjs/toolkit'
import authReducer from './slices/authSlice'
import appReducer, { setDataSourceLabel, setFinancialYear, setLastSyncTime, setSyncStatus } from './slices/appSlice'
import issuesReducer, { FILTER_FIELDS, SAVED_FILTERS_KEY, readCachedLastUpload, restoreLastUpload } from './slices/issuesSlice'
import { dominantFinancialYear } from '@/utils/utils'

export const store = configureStore({
  reducer: {
    auth: authReducer,
    app: appReducer,
    issues: issuesReducer,
  },
  // Redux Toolkit's development checks walk the whole state on every action.
  // With a 75k-row SAP pull in the store that took ~1.5s on load and ~100ms
  // per action under `vite` dev (machine 2). They never run in a production
  // build, so turning them off changes no behaviour.
  middleware: (getDefaultMiddleware) => getDefaultMiddleware({
    immutableCheck: false,
    serializableCheck: false,
  }),
})

// Keep the TDS Analysis / Dashboard filters for this tab (read back in issuesSlice).
let savedFilterValues = null
store.subscribe(() => {
  const issues = store.getState().issues
  const values = FILTER_FIELDS.map((field) => issues[field])
  if (savedFilterValues && values.every((value, i) => value === savedFilterValues[i])) return
  savedFilterValues = values
  try {
    sessionStorage.setItem(SAVED_FILTERS_KEY, JSON.stringify(Object.fromEntries(FILTER_FIELDS.map((field, i) => [field, values[i]]))))
  } catch {
    // Storage blocked: filters just aren't kept across a refresh.
  }
})

// Uploads too large for localStorage are kept in IndexedDB, which can only be
// read asynchronously, so bring the last one back once the store exists.
// Settles once that read is done, so the latest-analysis check (AppLayout)
// compares with the copy actually kept here.
export const cachedUploadRestored = typeof window !== 'undefined' && !store.getState().issues.uploadMeta
  ? readCachedLastUpload().then((cached) => {
    if (!cached || store.getState().issues.uploadMeta) return
    store.dispatch(restoreLastUpload(cached))
    store.dispatch(setDataSourceLabel(cached.uploadMeta?.fileName || 'SAP data'))
    store.dispatch(setLastSyncTime('Earlier'))
    store.dispatch(setSyncStatus('synced'))
    // Same as a small saved upload: with no FY picked this session, follow
    // the upload's FY so its rows aren't hidden.
    if (!sessionStorage.getItem('tds_selected_financial_year')) {
      const financialYear = dominantFinancialYear(cached.uploadMeta?.validationRows || [])
      if (financialYear) store.dispatch(setFinancialYear(financialYear))
    }
  })
  : Promise.resolve()
