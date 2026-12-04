import { useEffect, useRef, useState } from 'react'
import { getDetections, getStream, reconnect, setDetection } from './api.js'
import { startWhep } from './whep.js'

const LABEL = { UNKNOWN: 'Unknown', LIVE: 'Live', CONNECTING: 'Connecting', OFFLINE: 'Offline', ERROR: 'Error', NOT_CONFIGURED: 'Not configured' }
const PLAYER = { idle: 'Waiting', new: 'Starting', connecting: 'Connecting', connected: 'Connected', disconnected: 'Disconnected', failed: 'Failed', closed: 'Closed' }

function ago(iso, now) {
  if (!iso) return { text: 'Never', title: '' }
  const t = new Date(iso), s = Math.max(0, Math.round((now - t.getTime()) / 1000))
  const text = s < 10 ? 'Just now' : s < 60 ? `${s}s ago` : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : t.toLocaleDateString()
  return { text, title: t.toLocaleString() }
}

export default function CameraTile({ cam: liveCam, stale = false }) {
  // If the backend is unreachable the last known data is out of date: show UNKNOWN, never a stale LIVE/ERROR.
  const cam = stale
    ? { ...liveCam, state: 'UNKNOWN', message: 'Backend unreachable - status unknown. Start the CCTV backend (START-CCTV.cmd) and reload.', next_retry_seconds: null }
    : liveCam
  const videoRef = useRef(null)
  const tileRef = useRef(null)
  const [playerState, setPlayerState] = useState('idle')
  const [playerError, setPlayerError] = useState(null)
  const [playKey, setPlayKey] = useState(0)            // bump to retry playback without touching the camera
  const [dims, setDims] = useState(null)               // the REAL decoded frame size of the stream
  const [now, setNow] = useState(Date.now())
  const [isFs, setIsFs] = useState(false)
  const [rc, setRc] = useState({ busy: false, msg: '' })
  const live = cam.state === 'LIVE'

  useEffect(() => { const id = setInterval(() => setNow(Date.now()), 15000); return () => clearInterval(id) }, [])
  useEffect(() => {
    const on = () => setIsFs(document.fullscreenElement === tileRef.current)
    document.addEventListener('fullscreenchange', on); return () => document.removeEventListener('fullscreenchange', on)
  }, [])

  // Play only while the backend reports a genuine LIVE stream; otherwise show no video at all.
  useEffect(() => {
    if (!live) { setPlayerState('idle'); setPlayerError(null); setDims(null); return }
    let pc, cancelled = false
    setPlayerState('connecting'); setPlayerError(null)
    ;(async () => {
      try {
        const s = await getStream(cam.id)
        if (!s.available || cancelled) return
        pc = await startWhep(s.whep_url, videoRef.current, (st) => !cancelled && setPlayerState(st), s.token)
      } catch (e) {
        if (!cancelled) { setPlayerState('failed'); setPlayerError(`Playback failed: ${e.message}`) }
      }
    })()
    return () => { cancelled = true; pc?.close(); if (videoRef.current) videoRef.current.srcObject = null }
  }, [live, cam.id, cam.last_connected, playKey])

  const onMeta = () => { const v = videoRef.current; if (v?.videoWidth) setDims({ w: v.videoWidth, h: v.videoHeight }) }

  // AI detections: poll the backend and draw normalized boxes over the (letterboxed) video.
  const canvasRef = useRef(null)
  const [det, setDet] = useState({ counts: {}, status: '', fresh: false, enabled: false })
  const [busy, setBusy] = useState(false)
  const busyRef = useRef(false)
  busyRef.current = busy
  const toggleDetect = async () => {
    setBusy(true)
    try {
      const r = await setDetection(cam.id, !det.enabled)
      setDet((d) => ({ ...d, enabled: r.enabled, fresh: false, counts: {} }))
      if (!r.enabled) draw0()
    } catch (e) { setDet((d) => ({ ...d, status: `toggle failed: ${e.message}` })) }
    setBusy(false)
  }
  const draw0 = () => { const c = canvasRef.current; c?.getContext('2d').clearRect(0, 0, c.width, c.height) }
  useEffect(() => {
    if (!live) { setDet((d) => ({ ...d, counts: {}, status: '', fresh: false })); return }
    let stop = false, timer
    const draw = (boxes) => {
      const c = canvasRef.current, v = videoRef.current
      if (!c || !v) return
      const W = c.clientWidth, H = c.clientHeight, dpr = window.devicePixelRatio || 1
      if (c.width !== W * dpr || c.height !== H * dpr) { c.width = W * dpr; c.height = H * dpr }
      const g = c.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H)
      const vw = v.videoWidth || 16, vh = v.videoHeight || 9
      const s = Math.min(W / vw, H / vh), dw = vw * s, dh = vh * s, ox = (W - dw) / 2, oy = (H - dh) / 2
      g.font = '12px sans-serif'; g.textBaseline = 'top'; g.lineWidth = 2
      for (const b of boxes) {
        const [x1, y1, x2, y2] = b.box
        const x = ox + x1 * dw, y = oy + y1 * dh, w = (x2 - x1) * dw, h = (y2 - y1) * dh
        g.strokeStyle = b.color; g.strokeRect(x, y, w, h)
        const t = `${b.name} ${b.conf.toFixed(2)}`, tw = g.measureText(t).width + 6
        g.fillStyle = b.color; g.fillRect(x, Math.max(0, y - 16), tw, 16)
        g.fillStyle = '#000'; g.fillText(t, x + 3, Math.max(0, y - 16) + 2)
      }
    }
    const tick = async () => {
      try {
        const d = await getDetections(cam.id)
        if (stop) return
        setDet((p) => busyRef.current ? p : { counts: d.counts || {}, status: d.status || '', fresh: !!d.fresh, enabled: !!d.enabled })
        draw(d.enabled && d.fresh ? d.boxes : [])
      } catch { /* backend briefly unreachable */ }
      if (!stop) timer = setTimeout(tick, 250)
    }
    tick()
    return () => { stop = true; clearTimeout(timer); const c = canvasRef.current; c?.getContext('2d').clearRect(0, 0, c.width, c.height) }
  }, [live, cam.id])

  const fullscreen = () => {
    if (document.fullscreenElement) document.exitFullscreen()
    else tileRef.current?.requestFullscreen?.()
  }
  const doReconnect = async () => {
    setRc({ busy: true, msg: '' })
    try { await reconnect(cam.id); setRc({ busy: false, msg: 'Reconnect requested' }) }
    catch (e) { setRc({ busy: false, msg: `Reconnect failed: ${e.message}` }) }
    setTimeout(() => setRc((r) => (r.busy ? r : { busy: false, msg: '' })), 4000)
  }

  const connected = live && playerState === 'connected' && !playerError
  const last = ago(cam.last_connected, now)
  // Presentation only: the box follows the stream's real aspect ratio (never cropped or stretched; object-fit: contain).
  const ar = dims ? `${dims.w} / ${dims.h}` : '16 / 9'
  const tall = dims && dims.h / dims.w > 0.8
  const aiText = !live ? '—' : !det.enabled ? 'Off' : det.fresh
    ? (Object.entries(det.counts).map(([k, n]) => `${n} ${k}`).join(', ') || 'No detections')
    : (det.status || 'Waiting')

  let overlay = null
  if (!live) overlay = { kind: cam.state, title: LABEL[cam.state] ?? cam.state, text: cam.message, retry: cam.next_retry_seconds != null ? `Retrying in ${Math.ceil(cam.next_retry_seconds)}s` : null, spin: cam.state === 'CONNECTING' }
  else if (playerError) overlay = { kind: 'ERROR', title: 'Video unavailable', text: playerError, action: () => setPlayerKey() }
  else if (!connected) overlay = { kind: 'CONNECTING', title: 'Connecting video…', text: 'Opening an authenticated WebRTC session.', spin: true }
  function setPlayerKey() { setPlayKey((k) => k + 1) }

  return (
    <article className={`cc-card state-${cam.state}`} ref={tileRef} aria-label={`Camera ${cam.name}`}>
      <header className="cc-head">
        <div className="cc-title">
          <h2>{cam.name}</h2>
          <p>{[cam.location, cam.model].filter(Boolean).join(' · ')}</p>
        </div>
        <span className={`cc-pill pill-${cam.state}`}><i aria-hidden="true" />{LABEL[cam.state] ?? cam.state}</span>
      </header>

      <div className="cc-view" style={{ '--ar': ar }}>
        <video ref={videoRef} autoPlay muted playsInline onLoadedMetadata={onMeta} onResize={onMeta} className={connected ? '' : 'hidden'} />
        <canvas ref={canvasRef} className="detections" />
        {connected && <span className="cc-chip cc-chip-ai" data-on={det.enabled}>AI {det.enabled ? 'on' : 'off'}</span>}
        {connected && dims && <span className="cc-chip cc-chip-res">{dims.w}×{dims.h}</span>}
        {overlay && (
          <div className={`cc-overlay ov-${overlay.kind}`} role="status">
            {overlay.spin ? <span className="cc-spinner" aria-hidden="true" /> : <span className="cc-ov-icon" aria-hidden="true">{overlay.kind === 'ERROR' ? '!' : '⏻'}</span>}
            <strong>{overlay.title}</strong>
            {overlay.text && <span>{overlay.text}</span>}
            {overlay.retry && <small>{overlay.retry}</small>}
            {overlay.action && <button onClick={overlay.action}>Retry playback</button>}
          </div>
        )}
      </div>
      {tall && connected && <p className="cc-note">This camera sends a {dims.w}×{dims.h} frame (taller than widescreen, as dual-lens cameras do). It is shown uncropped, exactly as the camera delivers it.</p>}

      <dl className="cc-meta">
        <div><dt>IP address</dt><dd>{cam.ip ?? 'not found'}</dd></div>
        <div><dt>Protocol</dt><dd>{cam.protocol.toUpperCase()}</dd></div>
        <div><dt>Last connected</dt><dd title={last.title}>{last.text}</dd></div>
        <div><dt>Player</dt><dd className={`pl-${live ? playerState : 'idle'}`}>{live ? (PLAYER[playerState] ?? playerState) : '—'}</dd></div>
        <div className="wide"><dt>AI detection</dt><dd>{aiText}</dd></div>
      </dl>

      <div className="cc-actions">
        <button onClick={toggleDetect} disabled={!live || busy} className={det.enabled ? 'ai-on' : ''} aria-pressed={det.enabled}>
          AI detect: {det.enabled ? 'On' : 'Off'}
        </button>
        <button onClick={doReconnect} disabled={rc.busy}>{rc.busy ? 'Reconnecting…' : 'Reconnect'}</button>
        <button onClick={fullscreen} disabled={!live}>{isFs ? 'Exit full screen' : 'Full screen'}</button>
        {rc.msg && <span className="cc-toast" role="status">{rc.msg}</span>}
      </div>
    </article>
  )
}
