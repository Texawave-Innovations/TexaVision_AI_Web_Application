import { useEffect, useRef, useState } from 'react'
import { detections, reconnectCamera, setCameraDetection, streamInfo } from '../../lib/saasApi.js'
import { startWhep } from '../../whep.js'
import { videoContentRect } from '../../lib/videoRect.js'

// Live view for a platform (database) camera. Mirrors the original CameraTile behaviour (WHEP video + AI boxes)
// but talks to the tenant-scoped /api/v1 endpoints. The original CameraTile is left untouched.
export default function LiveTile({ cam, onDelete, onTest, overlay = null, extra = null }) {
  const state = cam.runtime?.state ?? 'OFFLINE'
  const live = state === 'LIVE'
  const videoRef = useRef(null)
  const canvasRef = useRef(null)
  const [playerState, setPlayerState] = useState('idle')
  const [playerError, setPlayerError] = useState(null)
  const [det, setDet] = useState({ counts: {}, status: '', fresh: false, enabled: cam.ai_detection_enabled })
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    if (!live) { setPlayerState('idle'); setPlayerError(null); return }
    let pc, cancelled = false
    ;(async () => {
      try {
        const s = await streamInfo(cam.id)
        if (!s.available || cancelled) return
        pc = await startWhep(s.whep_url, videoRef.current, (st) => !cancelled && setPlayerState(st), s.token)
        setPlayerError(null)
      } catch (e) { if (!cancelled) setPlayerError(`Playback failed: ${e.message}`) }
    })()
    return () => { cancelled = true; pc?.close(); if (videoRef.current) videoRef.current.srcObject = null }
  }, [live, cam.id])

  useEffect(() => {
    if (!live) return
    let stop = false, timer
    const draw = (boxes) => {
      const c = canvasRef.current, v = videoRef.current
      if (!c || !v) return
      const W = c.clientWidth, H = c.clientHeight, dpr = window.devicePixelRatio || 1
      if (c.width !== W * dpr || c.height !== H * dpr) { c.width = W * dpr; c.height = H * dpr }
      const g = c.getContext('2d'); g.setTransform(dpr, 0, 0, dpr, 0, 0); g.clearRect(0, 0, W, H)
      const { ox, oy, dw, dh } = videoContentRect(W, H, v.videoWidth, v.videoHeight)  // same mapping as the seat regions
      g.font = '12px sans-serif'; g.textBaseline = 'top'; g.lineWidth = 2
      for (const b of boxes) {
        const [x1, y1, x2, y2] = b.box
        const x = ox + x1 * dw, y = oy + y1 * dh
        g.strokeStyle = b.color; g.strokeRect(x, y, (x2 - x1) * dw, (y2 - y1) * dh)
        const t = `${b.name} ${b.conf.toFixed(2)}`, tw = g.measureText(t).width + 6
        g.fillStyle = b.color; g.fillRect(x, Math.max(0, y - 16), tw, 16)
        g.fillStyle = '#000'; g.fillText(t, x + 3, Math.max(0, y - 16) + 2)
      }
    }
    const tick = async () => {
      try {
        const d = await detections(cam.id)
        if (stop) return
        setDet({ counts: d.counts || {}, status: d.status || '', fresh: !!d.fresh, enabled: !!d.enabled })
        draw(d.enabled && d.fresh ? d.boxes : [])
      } catch { /* transient */ }
      if (!stop) timer = setTimeout(tick, 400)
    }
    tick()
    return () => { stop = true; clearTimeout(timer) }
  }, [live, cam.id])

  const toggle = async () => {
    setBusy(true)
    try { const r = await setCameraDetection(cam.id, !det.enabled); setDet((d) => ({ ...d, enabled: r.enabled, counts: {}, fresh: false })) }
    catch (e) { setDet((d) => ({ ...d, status: `toggle failed: ${e.message}` })) }
    setBusy(false)
  }

  const where = cam.host ? `${cam.host}:${cam.protocol === 'onvif' ? cam.onvif_port : cam.rtsp_port}` : '—'
  return (
    <article className={`tile state-${state}`}>
      <header className="tile-head">
        <div>
          <h2>{cam.name}</h2>
          <p className="sub">{cam.protocol.toUpperCase()}{cam.rtsp_tls ? 'S' : ''} · {cam.manufacturer || 'generic'} · {cam.device_type}{cam.device_type !== 'camera' ? ` ch ${cam.channel}` : ''}</p>
        </div>
        <span className={`badge badge-${state}`}>{state}</span>
      </header>
      <div className="viewport">
        <video ref={videoRef} autoPlay muted playsInline className={live && !playerError ? '' : 'hidden'} />
        <canvas ref={canvasRef} className="detections" />
        {overlay}
        {(!live || playerError) && (
          <div className="overlay">
            <strong>{live ? 'Stream error' : state}</strong>
            <span>{playerError || cam.runtime?.message || cam.last_error || 'Not connected'}</span>
          </div>
        )}
      </div>
      <footer className="tile-foot">
        <dl>
          <div><dt>Address</dt><dd>{where}</dd></div>
          <div><dt>Last seen</dt><dd>{cam.last_seen_at ? new Date(cam.last_seen_at).toLocaleString() : 'never'}</dd></div>
          <div><dt>Credentials</dt><dd>{cam.has_credentials ? `stored (${cam.username ?? 'no user'})` : 'none'}</dd></div>
          <div><dt>AI</dt><dd>{!live ? '-' : !det.enabled ? 'OFF' : det.fresh
            ? (Object.entries(det.counts).map(([k, n]) => `${n} ${k}`).join(', ') || 'no detections') : (det.status || 'waiting')}</dd></div>
          <div><dt>Player</dt><dd>{live ? playerState : '—'}</dd></div>
        </dl>
        <div className="actions">
          <button onClick={toggle} disabled={!live || busy} className={det.enabled ? 'ai-on' : ''}>AI Detect: {det.enabled ? 'ON' : 'OFF'}</button>
          <button onClick={() => onTest(cam)}>Test</button>
          <button onClick={() => reconnectCamera(cam.id).catch(() => {})}>Reconnect</button>
          <button className="danger" onClick={() => onDelete(cam)}>Delete</button>
        </div>
      </footer>
      {extra}
    </article>
  )
}
