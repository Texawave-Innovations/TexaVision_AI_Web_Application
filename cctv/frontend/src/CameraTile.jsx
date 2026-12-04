import { useEffect, useRef, useState } from 'react'
import { getDetections, getStream, reconnect, setDetection } from './api.js'
import { startWhep } from './whep.js'

const LABEL = { UNKNOWN: 'UNKNOWN', LIVE: 'LIVE', CONNECTING: 'CONNECTING', OFFLINE: 'OFFLINE', ERROR: 'ERROR', NOT_CONFIGURED: 'NOT CONFIGURED' }

function fmtTime(iso) {
  return iso ? new Date(iso).toLocaleString() : 'never'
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
  const live = cam.state === 'LIVE'

  // Play only while the backend reports a genuine LIVE stream; otherwise show no video at all.
  useEffect(() => {
    if (!live) { setPlayerState('idle'); setPlayerError(null); return }
    let pc, cancelled = false
    ;(async () => {
      try {
        const s = await getStream(cam.id)
        if (!s.available || cancelled) return
        pc = await startWhep(s.whep_url, videoRef.current, (st) => !cancelled && setPlayerState(st), s.token)
        setPlayerError(null)
      } catch (e) {
        if (!cancelled) setPlayerError(`Playback failed: ${e.message}`)
      }
    })()
    return () => { cancelled = true; pc?.close(); if (videoRef.current) videoRef.current.srcObject = null }
  }, [live, cam.id, cam.last_connected])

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

  const showMessage = !live || playerError
  return (
    <article className={`tile state-${cam.state}`} ref={tileRef}>
      <header className="tile-head">
        <div>
          <h2>{cam.name}</h2>
          <p className="sub">{cam.model} · ID {cam.device_id} · FW {cam.firmware}</p>
        </div>
        <span className={`badge badge-${cam.state}`}>{LABEL[cam.state] ?? cam.state}</span>
      </header>

      <div className="viewport">
        <video ref={videoRef} autoPlay muted playsInline className={live && !playerError ? '' : 'hidden'} />
        <canvas ref={canvasRef} className="detections" />
        {showMessage && (
          <div className="overlay">
            <strong>{live ? 'Stream error' : LABEL[cam.state]}</strong>
            <span>{playerError || cam.message}</span>
            {cam.next_retry_seconds != null && !live && <small>Retrying in {Math.ceil(cam.next_retry_seconds)}s</small>}
          </div>
        )}
      </div>

      <footer className="tile-foot">
        <dl>
          <div><dt>IP (by MAC)</dt><dd>{cam.ip ?? 'not found'}</dd></div>
          <div><dt>Last connected</dt><dd>{fmtTime(cam.last_connected)}</dd></div>
          <div><dt>Protocol</dt><dd>{cam.protocol.toUpperCase()}</dd></div>
          <div><dt>AI</dt><dd>{!live ? '-' : !det.enabled ? 'OFF' : det.fresh
            ? (Object.entries(det.counts).map(([k, n]) => `${n} ${k}`).join(', ') || 'no detections')
            : (det.status || 'waiting')}</dd></div>
          <div><dt>Player</dt><dd>{live ? playerState : '—'}</dd></div>
        </dl>
        <div className="actions">
          <button onClick={toggleDetect} disabled={!live || busy} className={det.enabled ? 'ai-on' : ''}>
            AI Detect: {det.enabled ? 'ON' : 'OFF'}
          </button>
          <button onClick={() => reconnect(cam.id)}>Reconnect</button>
          <button onClick={fullscreen} disabled={!live}>Full screen</button>
        </div>
      </footer>
    </article>
  )
}
