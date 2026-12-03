import { useEffect } from 'react'
import { useDispatch, useSelector } from 'react-redux'
import issuesService from '@/services/issuesService'
import {
  selectActiveIssues, selectTrackedScope, selectUsesTrackedIssues, setTrackedOptions,
} from '@/redux/slices/issuesSlice'

/**
 * Compact pill shown on page headers when SAP upload results are active.
 * Once saved issues are loaded it counts open issues across every run;
 * otherwise the latest upload's issues.
 */
export default function LiveDataBadge() {
  const dispatch = useDispatch()
  const dataSource = useSelector((s) => s.issues.dataSource)
  const meta = useSelector((s) => s.issues.uploadMeta)
  const hasTracked = useSelector(selectUsesTrackedIssues)
  const options = useSelector((s) => s.issues.trackedOptions)
  const scope = useSelector(selectTrackedScope)
  const companyCode = useSelector((s) => s.app.selectedCompanyCode) || ''
  const financialYear = useSelector((s) => s.app.financialYear) || ''
  const activeIssues = useSelector(selectActiveIssues)
  const isCurrent = options?.scope === scope

  // The company / FY changed on another page: count again for the new one.
  useEffect(() => {
    if (!hasTracked || isCurrent) return undefined
    let cancelled = false
    issuesService.getDashboardOptions({ companyCode, financialYear })
      .then((data) => { if (!cancelled) dispatch(setTrackedOptions({ ...data, scope })) })
      .catch(() => { /* no badge until it can be counted */ })
    return () => { cancelled = true }
  }, [dispatch, hasTracked, isCurrent, scope, companyCode, financialYear])

  if (hasTracked) {
    if (!isCurrent) return null
    return (
      <span className="live-data-badge" title="Open issues saved across every run">
        Live SAP · {options.open.toLocaleString()} open issues
      </span>
    )
  }

  if (dataSource !== 'upload' || !meta) return null

  return (
    <span className="live-data-badge" title={meta.fileName || 'SAP upload'}>
      Live SAP · {activeIssues.length.toLocaleString()} issues
    </span>
  )
}
