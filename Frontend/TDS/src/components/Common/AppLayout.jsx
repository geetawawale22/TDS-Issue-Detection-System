import { Suspense, useEffect, useRef } from 'react'
import { Outlet } from 'react-router-dom'
import { useDispatch, useSelector } from 'react-redux'
import Sidebar from '@/components/Sidebar/Sidebar'
import Navbar from '@/components/Navbar/Navbar'
import PageLoader, { GlobalPageLoader } from '@/components/Common/PageLoader'
import {
  toggleSidebar, setSidebarCollapsed, setDataSourceLabel, setLastSyncTime, setSyncStatus, setFinancialYear,
} from '@/redux/slices/appSlice'
import { clearUpload, uploadSucceeded } from '@/redux/slices/issuesSlice'
import { cachedUploadRestored, store } from '@/redux/store'
import { loadCorrectionRegister } from '@/redux/correctionRegister'
import issuesService from '@/services/issuesService'
import { resumeSapAnalysisJob } from '@/utils/sapAnalysisJob'
import { formatDateTime } from '@/utils/utils'
import './AppLayout.css'

const MOBILE_BREAKPOINT = 768

export default function AppLayout() {
  const dispatch = useDispatch()
  const collapsed = useSelector((s) => s.app.sidebarCollapsed)
  const wasMobileRef = useRef(typeof window !== 'undefined' && window.innerWidth <= MOBILE_BREAKPOINT)

  // The sidebar's collapsed/open default is only computed once, at initial
  // load (see appSlice's initialSidebarCollapsed). Without this, resizing
  // the window or rotating a tablet after load leaves the sidebar stuck in
  // whatever state it started in — e.g. wide-open and overlapping content
  // if it started as a desktop tab that got narrowed.
  // The correction register lives in the backend; load it once after login so
  // TDS Analysis shows which issues are already corrected.
  useEffect(() => {
    loadCorrectionRegister(dispatch).catch(() => {
      // Pages still work without it; Correction Center retries and shows the error.
    })
  }, [dispatch])

  // A SAP data API analysis started before a refresh or page change keeps
  // being followed, and its result loads when it finishes.
  useEffect(() => { resumeSapAnalysisJob(dispatch) }, [dispatch])

  // This browser keeps a copy of the last upload (localStorage / IndexedDB).
  // If its run is no longer in the database (e.g. clear_analysis.py ran),
  // drop the copy so TDS Analysis and the Dashboard don't show stale data.
  const cachedRunId = useSelector((s) => s.issues.uploadMeta?.tracking?.runId ?? null)
  const checkedRunRef = useRef(null)
  useEffect(() => {
    if (!cachedRunId || checkedRunRef.current === cachedRunId) return
    checkedRunRef.current = cachedRunId
    issuesService.ruleRunExists(cachedRunId)
      .then((exists) => {
        // Kept, or another analysis (e.g. the latest from the server) is already on screen.
        if (exists || store.getState().issues.uploadMeta?.tracking?.runId !== cachedRunId) return
        dispatch(clearUpload())
        dispatch(setDataSourceLabel('No SAP data loaded'))
        dispatch(setLastSyncTime('Not yet'))
        dispatch(setSyncStatus('idle'))
      })
      .catch(() => {
        // Backend unreachable: keep the copy rather than blank the page.
      })
  }, [cachedRunId, dispatch])

  // The latest analysis stays on screen across refreshes and sign-ins. The
  // browser's copy is gone after a sign-out, on another machine, and never
  // has a scheduled SAP pull, so on opening the app the newest analysis of the
  // user's companies is loaded from the server (scoped to them there) when this
  // browser has none or an older one. It opens like a large SAP pull: every
  // page reads its rows from the server.
  useEffect(() => {
    let cancelled = false
    cachedUploadRestored
      .then(() => issuesService.getLatestAnalysis())
      .then(async (analysis) => {
        const serverRunId = analysis?.tracking?.runId
        if (cancelled || !serverRunId) return
        const localRunId = store.getState().issues.uploadMeta?.tracking?.runId ?? null
        if (localRunId === serverRunId) return
        // A newer copy here (an analysis just run) stays, unless its run was deleted.
        if (localRunId && localRunId > serverRunId && await issuesService.ruleRunExists(localRunId).catch(() => true)) return
        if (cancelled) return
        dispatch(uploadSucceeded(analysis))
        dispatch(setDataSourceLabel(analysis.fileName || 'SAP data'))
        dispatch(setSyncStatus('synced'))
        // With no FY picked in this session, show the analysis's FY so its rows aren't hidden.
        if (analysis.financialYear && !sessionStorage.getItem('tds_selected_financial_year')) {
          dispatch(setFinancialYear(analysis.financialYear))
        }
      })
      .catch(() => { /* backend unreachable: keep what this browser has */ })
    return () => { cancelled = true }
  }, [dispatch])

  // "Last analysed": the newest run's date and time from the server, so it is
  // right after a reload, on another machine, and for scheduled SAP pulls.
  // Re-read when the company changes, after a new run, and on coming back to the tab.
  const selectedCompanyCode = useSelector((s) => s.app.selectedCompanyCode)
  useEffect(() => {
    let cancelled = false
    const load = () => {
      issuesService.getLastRun(selectedCompanyCode || '')
        .then((run) => {
          if (cancelled) return
          dispatch(setLastSyncTime(run?.createdAt ? formatDateTime(run.createdAt) : 'Not yet'))
        })
        .catch(() => { /* backend unreachable: keep what is shown */ })
    }
    load()
    const onVisible = () => { if (document.visibilityState === 'visible') load() }
    document.addEventListener('visibilitychange', onVisible)
    return () => {
      cancelled = true
      document.removeEventListener('visibilitychange', onVisible)
    }
  }, [dispatch, selectedCompanyCode, cachedRunId])

  useEffect(() => {
    function handleResize() {
      const isMobile = window.innerWidth <= MOBILE_BREAKPOINT
      if (isMobile !== wasMobileRef.current) {
        wasMobileRef.current = isMobile
        dispatch(setSidebarCollapsed(isMobile))
      }
    }
    window.addEventListener('resize', handleResize)
    return () => window.removeEventListener('resize', handleResize)
  }, [dispatch])

  return (
    <div className="app-shell">
      <aside className={`sidebar-column ${collapsed ? 'collapsed' : ''}`}>
        <Sidebar />
      </aside>
      {/* Mobile-only backdrop: tapping outside the open drawer closes it. Hidden via CSS above 768px. */}
      {!collapsed && (
        <div className="sidebar-backdrop" onClick={() => dispatch(toggleSidebar())} />
      )}
      <div className="main-column">
        <header className="top-header">
          <Navbar />
        </header>
        <main className="page-scroll-area">
          <Suspense fallback={<PageLoader />}>
            <Outlet />
          </Suspense>
        </main>
        <GlobalPageLoader />
      </div>
    </div>
  )
}
