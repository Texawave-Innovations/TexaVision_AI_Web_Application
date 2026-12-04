import { useCallback, useEffect, useState } from 'react'
import { getCameras, getHealth } from './api.js'
import CameraTile from './CameraTile.jsx'
import './localdash.css'

const POLL_MS = 3000
const PAGE = 6          // cameras per page; the grid adapts to however many are on the page

export default function App({ orgName, isPlatform }) {
  const [cams, setCams] = useState(null)               // null = first load not finished
  const [health, setHealth] = useState(null)
  const [error, setError] = useState(null)
  const [updated, setUpdated] = useState(null)
  const [page, setPage] = useState(0)

  const tick = useCallback(async (isCancelled = () => false) => {
    try {
      const [c, h] = await Promise.all([getCameras(), getHealth()])
      if (!isCancelled()) { setCams(c); setHealth(h); setError(null); setUpdated(new Date()) }
    } catch (e) {
      if (!isCancelled()) setError(e.status === 401 ? 'Your session expired. Sign in again.' : `Backend unreachable: ${e.message}`)
    }
  }, [])
  useEffect(() => {
    let stop = false
    tick(() => stop)
    const id = setInterval(() => tick(() => stop), POLL_MS)
    return () => { stop = true; clearInterval(id) }
  }, [tick])

  // Counts come from the cameras this user may see (the API already filters them by organization), never from a global total.
  const list = cams || []
  const live = list.filter((c) => c.state === 'LIVE').length
  const pages = Math.max(1, Math.ceil(list.length / PAGE))
  const cur = Math.min(page, pages - 1)
  const shown = list.slice(cur * PAGE, cur * PAGE + PAGE)
  const title = isPlatform ? 'All organizations' : orgName || 'Local cameras'
  const mtxOk = health?.mediamtx === 'up'

  return (
    <div className="app cc">
      <header className="cc-top">
        <div>
          <p className="cc-eyebrow">Control center</p>
          <h1>{title}</h1>
          <p className="cc-sub">{isPlatform ? 'Every local camera on this server (Super Admin view)' : 'Live cameras assigned to your organization'}</p>
        </div>
        <ul className="cc-stats" aria-label="Summary">
          <li><b>{cams ? list.length : '–'}</b><span>Cameras</span></li>
          <li className={live ? 'ok' : ''}><b>{cams ? live : '–'}</b><span>Live</span></li>
          <li className={health ? (mtxOk ? 'ok' : 'bad') : ''}><b>{health ? (mtxOk ? 'Up' : 'Down') : '–'}</b><span>Media server</span></li>
          <li><b>{updated ? updated.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }) : '–'}</b><span>Updated</span></li>
        </ul>
      </header>

      {error && (
        <div className="banner cc-banner" role="alert">
          <span>{error}{cams ? ' Showing last known cameras as unknown.' : ''}</span>
          <button onClick={() => tick()}>Retry now</button>
        </div>
      )}

      {cams === null && !error && (
        <div className="cc-grid n-2" aria-busy="true" aria-label="Loading cameras">
          {[0, 1].map((i) => <div key={i} className="cc-card cc-skeleton"><div className="sk sk-line" /><div className="sk sk-view" /><div className="sk sk-line short" /></div>)}
        </div>
      )}

      {cams !== null && list.length === 0 && !error && (
        <div className="cc-empty">
          <span className="cc-empty-ico" aria-hidden="true">▣</span>
          <h2>No cameras assigned</h2>
          <p>{isPlatform ? 'No local cameras are configured on this server.' : 'No local camera is linked to your organization yet. Ask a platform administrator to assign one (Super Admin → Legacy cameras), or add a network camera from Cameras & occupancy.'}</p>
        </div>
      )}

      {shown.length > 0 && (
        <div className={`cc-grid ${shown.length === 1 ? 'n-1' : shown.length === 2 ? 'n-2' : shown.length <= 4 ? 'n-4' : 'n-many'}`}>
          {shown.map((c) => <CameraTile key={c.id} cam={c} stale={!!error} />)}
        </div>
      )}

      {pages > 1 && (
        <nav className="cc-pager" aria-label="Camera pages">
          <button onClick={() => setPage(cur - 1)} disabled={cur === 0}>← Previous</button>
          <span>Page {cur + 1} of {pages} · {list.length} cameras</span>
          <button onClick={() => setPage(cur + 1)} disabled={cur >= pages - 1}>Next →</button>
        </nav>
      )}
    </div>
  )
}
