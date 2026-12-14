import toast from 'react-hot-toast'
import { uploadSucceeded } from '@/redux/slices/issuesSlice'
import { setDataSourceLabel, setLastSyncTime, setSyncStatus, setFinancialYear, ALL_FINANCIAL_YEARS } from '@/redux/slices/appSlice'
import { formatDateTime, getFinancialYear } from '@/utils/utils'

/** Every FY the result's rows are posted in. A large SAP pull sends no rows, only its FYs. */
function resultFinancialYears(result) {
  if (Array.isArray(result.financialYears)) return result.financialYears
  const years = new Set()
  for (const row of result.validationRows || []) {
    const fy = getFinancialYear(row.postingDate || row.date)
    if (fy) years.add(fy)
  }
  if (!years.size && result.financialYear) years.add(result.financialYear)
  return [...years]
}

/**
 * The header FY after an analysis loads, so none of its rows are hidden:
 * "All years" stays; otherwise the data's one FY, or "All years" when it
 * covers several (or has no posting dates).
 */
function financialYearFor(result, current) {
  if (current === ALL_FINANCIAL_YEARS) return current
  const years = resultFinancialYears(result)
  return years.length === 1 ? years[0] : ALL_FINANCIAL_YEARS
}

/**
 * Load a TDS analysis result (Excel upload or SAP data API) into the app so
 * every page shows it, and toast a summary.
 */
export function applyAnalysisResult(dispatch, result, sourceLabel) {
  dispatch(uploadSucceeded(result))
  // Show every FY the data covers, so its rows aren't hidden by an FY selected earlier.
  dispatch((innerDispatch, getState) => {
    const current = getState().app.financialYear ?? ALL_FINANCIAL_YEARS
    const financialYear = financialYearFor(result, current)
    if (financialYear !== current) innerDispatch(setFinancialYear(financialYear))
  })
  dispatch(setSyncStatus('synced'))
  dispatch(setLastSyncTime(formatDateTime(new Date())))
  dispatch(setDataSourceLabel(sourceLabel))

  const stats = result.stats || {}
  const tracking = result.tracking
  const trackingText = tracking && !tracking.error
    ? ` · ${tracking.newIssues.toLocaleString()} new · ${tracking.resolvedIssues.toLocaleString()} resolved since last run`
    : ''
  // "Issues found" counts every issue the rules raised, including ones a
  // correction already resolved (now or in an earlier run), so say how many
  // of them are still open.
  const found = Number(stats.issuesFound) || 0
  const open = stats.openIssues ?? found
  const alreadyCorrected = Math.max(0, found - open)
  const foundText = alreadyCorrected > 0
    ? `${found.toLocaleString()} issues found (${open.toLocaleString()} open, ${alreadyCorrected.toLocaleString()} already corrected)`
    : `${found.toLocaleString()} issues found`
  toast.success(
    `Processed ${stats.transactionsBuilt?.toLocaleString?.() ?? stats.transactionsBuilt} transactions · ${foundText}${trackingText}`,
    { duration: 5000 },
  )
  if (tracking?.error) toast.error(tracking.error)
  // The analysis still loads, but Document / GL Ledger won't have this run's lines.
  if (tracking?.ledgerError) toast.error(`${tracking.ledgerError} Document Ledger and GL Ledger won't show it; the backend console has the reason.`, { duration: 10000 })
}
