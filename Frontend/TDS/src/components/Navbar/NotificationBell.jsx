import { useCallback, useEffect, useRef, useState } from 'react'
import { useNavigate } from 'react-router-dom'
import { Bell, BadgePercent, CalendarClock, IdCard, FileSearch, CheckCheck } from 'lucide-react'
import notificationsService from '@/services/notificationsService'
import './NotificationBell.css'

// Unread count is checked this often while the tab is visible.
const POLL_MS = 60 * 1000

const TYPE_ICONS = {
  run_summary: FileSearch,
  ldc_utilization: BadgePercent,
  ldc_expiry: CalendarClock,
  pan_problems: IdCard,
}

function timeAgo(iso) {
  if (!iso) return ''
  const then = new Date(iso)
  const minutes = Math.round((Date.now() - then.getTime()) / 60000)
  if (minutes < 1) return 'just now'
  if (minutes < 60) return `${minutes} min ago`
  const hours = Math.round(minutes / 60)
  if (hours < 24) return `${hours} h ago`
  const days = Math.round(hours / 24)
  if (days < 7) return `${days} d ago`
  return then.toLocaleDateString('en-IN', { day: '2-digit', month: 'short', year: 'numeric' })
}

export default function NotificationBell() {
  const navigate = useNavigate()
  const [open, setOpen] = useState(false)
  const [unread, setUnread] = useState(0)
  const [items, setItems] = useState(null) // null: not loaded yet
  const [error, setError] = useState('')
  const rootRef = useRef(null)

  const refreshCount = useCallback(() => {
    if (document.visibilityState !== 'visible') return
    notificationsService.unreadCount()
      .then(setUnread)
      .catch(() => { /* keep the last count; the next poll retries */ })
  }, [])

  // Poll the unread count, and check again whenever the tab comes back into view.
  useEffect(() => {
    refreshCount()
    const timer = setInterval(refreshCount, POLL_MS)
    document.addEventListener('visibilitychange', refreshCount)
    return () => {
      clearInterval(timer)
      document.removeEventListener('visibilitychange', refreshCount)
    }
  }, [refreshCount])

  // Load the list each time the dropdown opens.
  useEffect(() => {
    if (!open) return
    let cancelled = false
    setError('')
    notificationsService.list()
      .then((data) => {
        if (cancelled) return
        setItems(data.items)
        setUnread(data.unreadCount)
      })
      .catch((err) => { if (!cancelled) setError(err.message || 'Could not load notifications.') })
    return () => { cancelled = true }
  }, [open])

  useEffect(() => {
    if (!open) return
    function handlePointerDown(e) {
      if (rootRef.current && !rootRef.current.contains(e.target)) setOpen(false)
    }
    function handleKeyDown(e) {
      if (e.key === 'Escape') setOpen(false)
    }
    document.addEventListener('mousedown', handlePointerDown)
    document.addEventListener('keydown', handleKeyDown)
    return () => {
      document.removeEventListener('mousedown', handlePointerDown)
      document.removeEventListener('keydown', handleKeyDown)
    }
  }, [open])

  function openItem(item) {
    setOpen(false)
    if (!item.read) {
      setItems((list) => list?.map((n) => (n.id === item.id ? { ...n, read: true } : n)))
      setUnread((count) => Math.max(0, count - 1))
      notificationsService.markRead(item.id).then(setUnread).catch(() => {})
    }
    if (item.link) navigate(item.link)
  }

  function markAllRead() {
    setItems((list) => list?.map((n) => ({ ...n, read: true })))
    setUnread(0)
    notificationsService.markAllRead().catch(() => refreshCount())
  }

  const badge = unread > 99 ? '99+' : String(unread)

  return (
    <div className="notif-bell" ref={rootRef}>
      <button
        type="button"
        className="navbar-icon-btn"
        title="Notifications"
        aria-label={unread ? `Notifications, ${unread} unread` : 'Notifications'}
        aria-haspopup="true"
        aria-expanded={open}
        onClick={() => setOpen((o) => !o)}
      >
        <Bell size={16} />
        {unread > 0 && <span className="notif-badge">{badge}</span>}
      </button>

      {open && (
        <div className="notif-dropdown" role="dialog" aria-label="Notifications">
          <div className="notif-header">
            <span className="notif-header-title">Notifications</span>
            {unread > 0 && (
              <button type="button" className="notif-mark-all" onClick={markAllRead}>
                <CheckCheck size={13} />Mark all as read
              </button>
            )}
          </div>

          <div className="notif-list">
            {error ? (
              <div className="notif-empty">{error}</div>
            ) : items === null ? (
              <div className="notif-empty">Loading…</div>
            ) : items.length === 0 ? (
              <div className="notif-empty">
                No notifications yet. They appear here after each analysis run.
              </div>
            ) : (
              items.map((item) => {
                const Icon = TYPE_ICONS[item.type] || Bell
                return (
                  <button
                    key={item.id}
                    type="button"
                    className={`notif-item ${item.read ? '' : 'is-unread'}`}
                    onClick={() => openItem(item)}
                  >
                    <span className={`notif-icon notif-icon--${item.level}`}><Icon size={14} /></span>
                    <span className="notif-body">
                      <span className="notif-title">{item.title}</span>
                      <span className="notif-message">{item.message}</span>
                      <span className="notif-time">{timeAgo(item.createdAt)}</span>
                    </span>
                    {!item.read && <span className="notif-dot" aria-label="Unread" />}
                  </button>
                )
              })
            )}
          </div>
        </div>
      )}
    </div>
  )
}
