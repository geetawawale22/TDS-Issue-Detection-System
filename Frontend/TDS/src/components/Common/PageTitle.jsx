import { useEffect } from 'react'
import { useLocation } from 'react-router-dom'

const APP_NAME = 'TDS Intelligence'

// First path segment -> page name, as the sidebar and page headings call it.
const TITLES = {
  login: 'Sign in',
  'forgot-password': 'Forgot password',
  'reset-password': 'Reset password',
  'set-password': 'Set password',
  dashboard: 'Dashboard',
  issues: 'TDS Analysis',
  'threshold-monitoring': 'Threshold Monitoring',
  'correction-center': 'Correction Center',
  'ldc-compliance': 'LDC Master',
  'pan-verification': 'PAN Verification',
  reports: 'Reports',
  settings: 'Settings',
  help: 'Help & User Guide',
}

// Sets the browser tab title ("Dashboard · TDS Intelligence") on every route change.
export default function PageTitle() {
  const { pathname } = useLocation()
  useEffect(() => {
    const page = TITLES[pathname.split('/')[1]]
    document.title = page ? `${page} · ${APP_NAME}` : APP_NAME
  }, [pathname])
  return null
}
