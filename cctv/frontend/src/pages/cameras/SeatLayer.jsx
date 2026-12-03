import { useEffect, useRef } from 'react'
import { clamp01, videoContentRect } from '../../lib/videoRect.js'
import { STATE_COLORS, seatDisplay } from '../../lib/seatState.js'

const MIN = 0.01          // backend rejects regions smaller than 1% of the frame
const HANDLE = 9          // corner grab radius (px)
const CORNERS = [['x1', 'y1'], ['x2', 'y1'], ['x1', 'y2'], ['x2', 'y2']]

// Seat regions drawn ON TOP of the existing live <video> (no second stream). Coordinates are normalized to the video
// frame and mapped through videoContentRect(), the same mapping the AI detection boxes use, so they always line up.
export default function SeatLayer({ seats, liveById, editable, selectedId, draft, onSelect, onDraft }) {
  const canvasRef = useRef(null)
  const drag = useRef(null)
  const live = useRef({})
  live.current = { seats, liveById, editable, selectedId, draft }

  const geom = () => {
    const c = canvasRef.current
    if (!c) return null
    const v = c.parentElement.querySelector('video')
    const W = c.clientWidth, H = c.clientHeight
    return { c, W, H, ...videoContentRect(W, H, v?.videoWidth, v?.videoHeight), ready: !!(v && v.videoWidth) }
  }
  const rectOf = (s, d) => (d && d.id === s.id ? d.roi : s.roi)
  const toNorm = (g, e) => {
    const b = g.c.getBoundingClientRect()
    return { x: clamp01((e.clientX - b.left - g.ox) / g.dw), y: clamp01((e.clientY - b.top - g.oy) / g.dh) }
  }

  useEffect(() => {
    const draw = () => {
      const g = geom()
      if (!g) return
      const { c, W, H, ox, oy, dw, dh } = g
      const dpr = window.devicePixelRatio || 1
      if (c.width !== W * dpr || c.height !== H * dpr) { c.width = W * dpr; c.height = H * dpr }
      const ctx = c.getContext('2d')
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0); ctx.clearRect(0, 0, W, H)
      ctx.font = '600 12px sans-serif'; ctx.textBaseline = 'top'
      const { seats: ss, liveById: lv, selectedId: sel, draft: dr } = live.current
      const px = (r) => ({ x: ox + r.x1 * dw, y: oy + r.y1 * dh, w: (r.x2 - r.x1) * dw, h: (r.y2 - r.y1) * dh })
      for (const s of ss) {
        const r = rectOf(s, dr)
        if (!r) continue
        const d = seatDisplay(lv[s.id], s), col = s.is_active ? STATE_COLORS[d.key] : STATE_COLORS.NOT_MONITORED
        const p = px(r), isSel = s.id === sel
        ctx.save()
        ctx.fillStyle = col + '26'; ctx.fillRect(p.x, p.y, p.w, p.h)
        ctx.lineWidth = isSel ? 3 : 2; ctx.strokeStyle = col
        if (!s.is_active) ctx.setLineDash([6, 4])
        ctx.strokeRect(p.x, p.y, p.w, p.h); ctx.setLineDash([])
        if (d.timer) {                                   // 5 s vacancy-verification progress along the bottom edge
          ctx.fillStyle = col; ctx.fillRect(p.x, p.y + p.h - 5, p.w * Math.min(1, d.timer.value / d.timer.of), 5)
        }
        const text = `${s.label} · ${s.is_active ? d.label : 'INACTIVE'}${d.timer ? ` ${d.timer.value.toFixed(1)}s` : ''}`
        const tw = ctx.measureText(text).width + 8, ty = p.y > 18 ? p.y - 17 : p.y + 1
        ctx.fillStyle = col; ctx.fillRect(p.x, ty, tw, 16)
        ctx.fillStyle = '#000'; ctx.fillText(text, p.x + 4, ty + 2)
        if (editable_(isSel)) {
          ctx.fillStyle = '#fff'; ctx.strokeStyle = col; ctx.lineWidth = 2
          for (const [cx, cy] of CORNERS) { ctx.beginPath(); ctx.rect(ox + r[cx] * dw - 5, oy + r[cy] * dh - 5, 10, 10); ctx.fill(); ctx.stroke() }
        }
        ctx.restore()
      }
      if (dr && dr.id == null) {                         // a brand-new region being drawn
        const p = px(dr.roi)
        ctx.save(); ctx.strokeStyle = '#7aa2ff'; ctx.lineWidth = 2; ctx.setLineDash([6, 4])
        ctx.fillStyle = '#7aa2ff26'; ctx.fillRect(p.x, p.y, p.w, p.h); ctx.strokeRect(p.x, p.y, p.w, p.h); ctx.restore()
      }
    }
    const editable_ = (isSel) => live.current.editable && isSel
    draw()
    const t = setInterval(draw, 150)
    return () => clearInterval(t)
  }, [])

  const hitHandle = (g, r, e) => {
    const b = g.c.getBoundingClientRect(), mx = e.clientX - b.left, my = e.clientY - b.top
    for (const [cx, cy] of CORNERS) {
      if (Math.hypot(mx - (g.ox + r[cx] * g.dw), my - (g.oy + r[cy] * g.dh)) <= HANDLE) return [cx, cy]
    }
    return null
  }

  const down = (e) => {
    const { seats: ss, selectedId: sel, draft: dr } = live.current
    const g = geom()
    if (!g || !g.ready) return                            // cannot map coordinates until the video has a size
    const n = toNorm(g, e)
    const cur = ss.find((s) => s.id === sel)
    if (cur) {
      const r = rectOf(cur, dr), h = r && hitHandle(g, r, e)
      if (h) {   // resizing keeps the OPPOSITE corner fixed as the anchor
        drag.current = { type: 'resize', id: cur.id, anchor: { x: h[0] === 'x1' ? r.x2 : r.x1, y: h[1] === 'y1' ? r.y2 : r.y1 } }
        g.c.setPointerCapture(e.pointerId); return
      }
    }
    const hit = [...ss].reverse().find((s) => { const r = rectOf(s, dr); return r && n.x >= r.x1 && n.x <= r.x2 && n.y >= r.y1 && n.y <= r.y2 })
    if (hit) {
      onSelect(hit.id)
      drag.current = { type: 'move', id: hit.id, start: n, roi: { ...rectOf(hit, dr) }, moved: false }
    } else {
      onSelect(null)
      drag.current = { type: 'new', start: n }
      onDraft({ id: null, roi: { x1: n.x, y1: n.y, x2: n.x, y2: n.y } })
    }
    g.c.setPointerCapture(e.pointerId)
  }

  const move = (e) => {
    const d = drag.current, g = geom()
    if (!d || !g) return
    const n = toNorm(g, e)
    if (d.type === 'new') {
      onDraft({ id: null, roi: { x1: Math.min(d.start.x, n.x), y1: Math.min(d.start.y, n.y), x2: Math.max(d.start.x, n.x), y2: Math.max(d.start.y, n.y) } })
    } else if (d.type === 'move') {
      const dx = n.x - d.start.x, dy = n.y - d.start.y
      if (!d.moved && Math.hypot(dx * g.dw, dy * g.dh) < 3) return
      d.moved = true
      const w = d.roi.x2 - d.roi.x1, h = d.roi.y2 - d.roi.y1
      const x1 = Math.min(1 - w, Math.max(0, d.roi.x1 + dx)), y1 = Math.min(1 - h, Math.max(0, d.roi.y1 + dy))
      onDraft({ id: d.id, roi: { x1, y1, x2: x1 + w, y2: y1 + h } })
    } else if (d.type === 'resize') {
      onDraft({ id: d.id, roi: { x1: Math.min(d.anchor.x, n.x), y1: Math.min(d.anchor.y, n.y), x2: Math.max(d.anchor.x, n.x), y2: Math.max(d.anchor.y, n.y) } })
    }
  }

  const up = (e) => {
    const d = drag.current
    drag.current = null
    try { canvasRef.current.releasePointerCapture(e.pointerId) } catch { /* not captured */ }
    if (d?.type === 'new') {
      const r = live.current.draft?.roi
      if (!r || r.x2 - r.x1 < MIN || r.y2 - r.y1 < MIN) onDraft(null)   // a click, not a region
    }
  }

  return (
    <canvas ref={canvasRef} className={`seat-layer${editable ? ' editable' : ''}`}
      onPointerDown={editable ? down : undefined} onPointerMove={editable ? move : undefined}
      onPointerUp={editable ? up : undefined} onPointerCancel={editable ? up : undefined} />
  )
}
