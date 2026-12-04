import { useCallback, useEffect, useRef, useState } from 'react'
import { listNotifications, markAllRead, markRead, relTime, unreadCount } from '../lib/api/notify.js'
import '../pages/notifications/notify.css'

export default function NotificationBell({ onOpen }) {
  const [unread, setUnread] = useState(0)
  const [open, setOpen] = useState(false)
  const [items, setItems] = useState(null)
  const [error, setError] = useState(null)
  const [busy, setBusy] = useState(false)
  const wrap = useRef(null)

  const refreshCount = useCallback(async () => {
    try { setUnread((await unreadCount()).unread); setError(null) } catch (e) { setError(e.message) }
  }, [])

  useEffect(() => {
    refreshCount()
    const t = setInterval(() => { if (!document.hidden) refreshCount() }, 30000)
    const vis = () => { if (!document.hidden) refreshCount() }
    document.addEventListener('visibilitychange', vis)
    return () => { clearInterval(t); document.removeEventListener('visibilitychange', vis) }
  }, [refreshCount])

  const loadItems = useCallback(async () => {
    try { setItems((await listNotifications({ limit: 5 })).items); setError(null) } catch (e) { setError(e.message); setItems((x) => x ?? []) }
  }, [])

  useEffect(() => {
    if (!open) return undefined
    loadItems()
    const away = (e) => { if (wrap.current && !wrap.current.contains(e.target)) setOpen(false) }
    const esc = (e) => { if (e.key === 'Escape') setOpen(false) }
    document.addEventListener('mousedown', away); document.addEventListener('keydown', esc)
    return () => { document.removeEventListener('mousedown', away); document.removeEventListener('keydown', esc) }
  }, [open, loadItems])

  const read = async (n) => {
    if (n.is_read) return
    try { await markRead(n.id); await Promise.all([loadItems(), refreshCount()]) } catch (e) { setError(e.message) }
  }
  const readAll = async () => {
    setBusy(true)
    try { await markAllRead(); await Promise.all([loadItems(), refreshCount()]) } catch (e) { setError(e.message) } finally { setBusy(false) }
  }

  return (
    <div className="bell-wrap" ref={wrap}>
      <button className="bell bell-btn" aria-label={`Notifications, ${unread} unread`} aria-haspopup="true" aria-expanded={open}
        onClick={() => setOpen((o) => !o)}>
        <span aria-hidden="true">🔔</span>
        {unread > 0 && <span className="count">{unread > 99 ? '99+' : unread}</span>}
      </button>
      {open && (
        <div className="bell-pop" role="dialog" aria-label="Latest notifications">
          <div className="toolbar" style={{ marginBottom: 6 }}>
            <strong>Notifications</strong>
            <button style={{ marginLeft: 'auto' }} disabled={busy || unread === 0} onClick={readAll}>Mark all read</button>
          </div>
          {error && <p className="nt-small" role="alert">{error}</p>}
          {items === null ? <p className="nt-small" role="status">Loading…</p>
            : items.length === 0 ? <p className="nt-small">No notifications</p>
              : items.map((n) => (
                <button key={n.id} className={`bell-item ${n.is_read ? '' : 'notif-unread'}`} onClick={() => read(n)}
                  title={n.is_read ? '' : 'Click to mark as read'}>
                  <div>{n.subject || n.body}</div>
                  {n.subject && <div className="nt-small">{n.body}</div>}
                  <div className="nt-small">{relTime(n.created_at)}</div>
                </button>))}
          <div className="toolbar" style={{ marginTop: 8, marginBottom: 0 }}>
            <button onClick={() => { setOpen(false); onOpen?.() }}>View all</button>
          </div>
        </div>)}
    </div>)
}
