import { Link, useLocation } from 'react-router-dom'
import { Compass, LayoutGrid, HelpCircle } from 'lucide-react'
import '@/components/Common/Common.css'

// Shown inside the app layout for a URL that matches no page (signed-in users;
// signed-out users are sent to the login page first).
export default function NotFound() {
  const { pathname } = useLocation()
  return (
    <div className="empty-state" style={{ minHeight: 'calc(100vh - 160px)', justifyContent: 'center' }}>
      <div className="empty-state-icon"><Compass size={20} /></div>
      <div className="empty-state-title">Page not found</div>
      <div className="empty-state-desc">
        There is no page at <span className="font-mono">{pathname}</span>. The link may be old or mistyped.
      </div>
      <div style={{ display: 'flex', gap: 8, flexWrap: 'wrap', justifyContent: 'center' }}>
        <Link to="/dashboard" className="btn btn-primary" style={{ textDecoration: 'none' }}><LayoutGrid size={14} />Go to Dashboard</Link>
        <Link to="/help" className="btn btn-outline" style={{ textDecoration: 'none' }}><HelpCircle size={14} />Help &amp; User Guide</Link>
      </div>
    </div>
  )
}
