import { useEffect, useState } from 'react'
import { getCameras, getHealth } from './api.js'
import CameraTile from './CameraTile.jsx'

const POLL_MS = 3000

export default function App() {
  const [cams, setCams] = useState([])
  const [health, setHealth] = useState(null)
  const [error, setError] = useState(null)

  useEffect(() => {
    let stop = false
    const tick = async () => {
      try {
        const [c, h] = await Promise.all([getCameras(), getHealth()])
        if (!stop) { setCams(c); setHealth(h); setError(null) }
      } catch (e) {
        if (!stop) setError(e.status === 401 ? 'Your session expired. Sign in again.' : `Backend unreachable: ${e.message}`)
      }
    }
    tick()
    const id = setInterval(tick, POLL_MS)
    return () => { stop = true; clearInterval(id) }
  }, [])

  return (
    <div className="app">
      <header className="top">
        <h1>CCTV Live — Mech Room</h1>
        <div className="summary">
          {health && <span>{health.live}/{health.total} cameras live</span>}
          {health && <span className={health.mediamtx === 'up' ? 'ok' : 'bad'}>MediaMTX {health.mediamtx}</span>}
        </div>
      </header>
      {error && <div className="banner">{error}</div>}
      <main className="grid">
        {cams.length === 0 && !error && <p className="sub">No cameras are assigned to your account. Ask a platform administrator to link a camera to your organization.</p>}
        {cams.map((c) => <CameraTile key={c.id} cam={c} stale={!!error} />)}
      </main>
    </div>
  )
}
