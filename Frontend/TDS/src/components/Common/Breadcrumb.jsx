import { Link } from 'react-router-dom'
import { HelpCircle } from 'lucide-react'

// Page name -> its section in Help & User Guide (ids in pages/Help/helpContent.jsx).
const HELP_ANCHORS = {
  Dashboard: 'dashboard',
  'TDS Analysis': 'tds-analysis',
  'Threshold Monitoring': 'threshold-monitoring',
  'Correction Center': 'correction-center',
  'LDC Master': 'ldc-master',
  'PAN Verification': 'pan-verification',
  Reports: 'reports',
  Settings: 'settings',
}

// "Home › Page" above each page title; Home goes back to the Dashboard, and
// "How to use this page" opens that page's part of the user guide.
export default function Breadcrumb({ current }) {
  const helpAnchor = HELP_ANCHORS[current]
  return (
    <div className="breadcrumb">
      {current === 'Dashboard'
        ? <span>Home</span>
        : <Link to="/dashboard" className="breadcrumb-link">Home</Link>}
      <span className="breadcrumb-sep">›</span>
      <span className="breadcrumb-current">{current}</span>
      {helpAnchor && (
        <Link to={`/help#${helpAnchor}`} className="breadcrumb-help" title={`How to use ${current}`}>
          <HelpCircle size={12} />How to use this page
        </Link>
      )}
    </div>
  )
}
