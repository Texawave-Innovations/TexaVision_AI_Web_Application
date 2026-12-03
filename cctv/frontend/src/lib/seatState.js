// Maps one seat's live data (GET /occupancy/live) to what the UI must show. Rules (never treat offline/stale/unknown as EMPTY):
//   EMPTY only when the backend says the vacancy is CONFIRMED and fresh frames are being analysed.
export const STATE_COLORS = {
  OCCUPIED: '#1fbf75', EMPTY: '#e5484d', EMPTY_PENDING: '#e0a526', UNKNOWN: '#7b8494', NOT_MONITORED: '#4b5563',
}
const REASON_TEXT = {
  camera_offline: 'Camera offline', detection_off: 'AI detection is off for this camera', detector_down: 'AI detector unavailable',
}

export function fmtDuration(sec) {
  if (sec == null || !Number.isFinite(sec)) return '—'
  sec = Math.max(0, Math.round(sec))
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60
  return h ? `${h}h ${String(m).padStart(2, '0')}m ${String(s).padStart(2, '0')}s` : m ? `${m}m ${String(s).padStart(2, '0')}s` : `${s}s`
}

export function seatDisplay(live, cfg) {
  if (!live) {
    const why = !cfg?.roi ? 'No region drawn' : !cfg?.is_active ? 'Seat is inactive' : 'Not monitored yet (waiting for the engine)'
    return { key: 'NOT_MONITORED', label: 'NOT MONITORED', detail: why, timer: null }
  }
  const openNote = live.open_event_id ? ' · vacancy event still open' : ''
  if (!live.camera_ok) {
    return { key: 'UNKNOWN', label: 'UNKNOWN', detail: (REASON_TEXT[live.camera_reason] || 'Camera not delivering frames') + openNote, timer: null }
  }
  if (live.state === 'pending') {
    const n = live.pending_for_seconds ?? 0, need = live.confirm_seconds ?? 5
    return { key: 'EMPTY_PENDING', label: 'EMPTY?', detail: `Verifying vacancy ${Math.min(n, need).toFixed(1)} / ${need} s`, timer: { value: n, of: need } }
  }
  if (live.status === 'empty') {
    return { key: 'EMPTY', label: 'EMPTY', detail: `Vacant for ${fmtDuration(live.vacant_for_seconds)}`, timer: null }
  }
  if (live.status === 'occupied') return { key: 'OCCUPIED', label: 'OCCUPIED', detail: '', timer: null }
  const age = live.seconds_since_valid_observation
  if (live.blind || (age != null && age > (live.stale_seconds ?? 3))) {
    return { key: 'UNKNOWN', label: 'UNKNOWN', detail: `Stale: no valid observation for ${fmtDuration(age)}${openNote}`, timer: null }
  }
  return { key: 'UNKNOWN', label: 'UNKNOWN', detail: 'Uncertain: no confident evidence yet', timer: null }
}
