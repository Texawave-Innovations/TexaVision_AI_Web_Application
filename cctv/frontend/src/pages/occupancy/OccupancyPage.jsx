import { useCallback, useEffect, useState } from 'react'
import * as api from '../../lib/saasApi.js'
import { STATE_COLORS, fmtDuration, seatDisplay } from '../../lib/seatState.js'

const PAGE = 20
const REASON = { returned: 'Seat reoccupied', observation_lost: 'Camera / observation lost', seat_removed: 'Seat removed or deactivated' }
const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : '—')
const toIso = (local) => (local ? new Date(local).toISOString() : '')

function useNow(ms = 1000) {
  const [n, setN] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setN(Date.now()), ms); return () => clearInterval(t) }, [ms])
  return n
}

function LiveBoard({ occ, cameras }) {
  const camName = Object.fromEntries(cameras.map((c) => [c.id, c.name]))
  const rows = occ.seats.map((s) => ({ s, ws: occ.wsById[s.workstation_id], d: seatDisplay(occ.liveById[s.id], s) }))
  const count = (k) => rows.filter((r) => r.s.is_active && r.d.key === k).length
  return (
    <section className="panel">
      <h3>Live seat status</h3>
      <p className="sub">
        {['OCCUPIED', 'EMPTY', 'EMPTY_PENDING', 'UNKNOWN', 'NOT_MONITORED'].map((k) => (
          <span key={k} className="chip"><span className="dot" style={{ background: STATE_COLORS[k] }} />{k.replace('_', ' ')}: {count(k)}</span>
        ))}
      </p>
      {occ.live.error && <div className="banner">Live state unavailable: {occ.live.error}</div>}
      {occ.live.engineRunning === false && <div className="banner">The occupancy engine is not running on the server.</div>}
      {occ.loaded && rows.length === 0 && <p className="sub">No seats configured yet. Open the Cameras tab and use “Edit seat regions” on a live camera.</p>}
      {rows.length > 0 && (
        <table className="tbl">
          <thead><tr><th>Seat</th><th>Workstation</th><th>Camera</th><th>State</th><th>Detail</th></tr></thead>
          <tbody>
            {rows.map(({ s, ws, d }) => (
              <tr key={s.id}>
                <td>{s.label}</td><td>{ws?.name ?? '—'}</td><td>{camName[ws?.camera_id] ?? '—'}</td>
                <td><span className="dot" style={{ background: s.is_active ? STATE_COLORS[d.key] : STATE_COLORS.NOT_MONITORED }} /> {s.is_active ? d.label : 'INACTIVE'}</td>
                <td className="sub">{d.detail}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

function Snapshot({ id, onClose }) {
  const [url, setUrl] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let u, dead = false
    api.eventSnapshotUrl(id).then((x) => { u = x; if (!dead) setUrl(x) }).catch((e) => !dead && setErr(e.message))
    return () => { dead = true; if (u) URL.revokeObjectURL(u) }
  }, [id])
  return (
    <div className="modal" onClick={onClose} role="dialog" aria-label="Event snapshot">
      <div className="modal-body" onClick={(e) => e.stopPropagation()}>
        {err ? <p className="banner">{err}</p> : url ? <img src={url} alt="Frame captured when the vacancy was confirmed" /> : <p className="sub">Loading…</p>}
        <p className="sub">Frame captured when the vacancy was confirmed; the seat region is outlined in red.</p>
        <button onClick={onClose}>Close</button>
      </div>
    </div>
  )
}

function Events({ occ, cameras }) {
  const [f, setF] = useState({ seat_id: '', camera_id: '', status: '', since: '', until: '' })
  const [page, setPage] = useState(0)
  const [data, setData] = useState({ items: [], total: 0 })
  const [err, setErr] = useState(null)
  const [snap, setSnap] = useState(null)
  const now = useNow()

  const load = useCallback(async () => {
    try {
      const d = await api.listEvents({
        seat_id: f.seat_id, camera_id: f.camera_id, is_open: f.status === '' ? '' : f.status === 'open',
        since: toIso(f.since), until: toIso(f.until), limit: PAGE, offset: page * PAGE,
      })
      setData(d); setErr(null)
    } catch (e) { setErr(e.message) }
  }, [f, page])
  useEffect(() => { load(); const t = setInterval(load, 5000); return () => clearInterval(t) }, [load])

  const set = (k) => (e) => { setF({ ...f, [k]: e.target.value }); setPage(0) }
  const pages = Math.max(1, Math.ceil(data.total / PAGE))
  return (
    <section className="panel">
      <h3>Vacancy events</h3>
      <div className="fields filters">
        <label>Seat<select value={f.seat_id} onChange={set('seat_id')}><option value="">All seats</option>
          {occ.seats.map((s) => <option key={s.id} value={s.id}>{s.label} ({occ.wsById[s.workstation_id]?.name ?? '—'})</option>)}</select></label>
        <label>Camera<select value={f.camera_id} onChange={set('camera_id')}><option value="">All cameras</option>
          {cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <label>Status<select value={f.status} onChange={set('status')}><option value="">All</option><option value="open">Ongoing</option><option value="closed">Closed</option></select></label>
        <label>Started after<input type="datetime-local" value={f.since} onChange={set('since')} /></label>
        <label>Started before<input type="datetime-local" value={f.until} onChange={set('until')} /></label>
        <button onClick={() => { setF({ seat_id: '', camera_id: '', status: '', since: '', until: '' }); setPage(0) }}>Clear filters</button>
      </div>
      {err && <div className="banner">{err}</div>}
      <table className="tbl">
        <thead><tr><th>Seat</th><th>Vacancy started</th><th>Confirmed (timer start)</th><th>Ended</th><th>Duration</th><th>End reason</th><th /></tr></thead>
        <tbody>
          {data.items.map((e) => {
            const dur = e.is_open ? (e.confirmed_at ? (now - new Date(e.confirmed_at).getTime()) / 1000 : null) : e.duration_seconds
            return (
              <tr key={e.id} className={e.is_open ? 'open' : ''}>
                <td>{e.seat_label ?? '—'}<div className="sub">{e.workstation_name}</div></td>
                <td>{fmt(e.started_at)}</td>
                <td>{fmt(e.confirmed_at)}</td>
                <td>{e.is_open ? <em>ongoing</em> : fmt(e.ended_at)}</td>
                <td>{fmtDuration(dur)}{e.is_open ? ' (ongoing)' : ''}</td>
                <td>{e.is_open ? '—' : REASON[e.end_reason] ?? e.end_reason ?? '—'}{e.reopen_count ? <div className="sub">resumed {e.reopen_count}×</div> : null}</td>
                <td>{e.has_snapshot ? <button className="link" onClick={() => setSnap(e.id)}>Snapshot</button> : null}</td>
              </tr>
            )
          })}
          {data.items.length === 0 && <tr><td colSpan="7" className="sub">No vacancy events match.</td></tr>}
        </tbody>
      </table>
      <div className="toolbar">
        <button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
        <span className="sub">Page {page + 1} of {pages} · {data.total} event(s)</span>
        <button disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button>
      </div>
      {snap && <Snapshot id={snap} onClose={() => setSnap(null)} />}
    </section>
  )
}

export default function OccupancyPage({ occ }) {
  const [cameras, setCameras] = useState([])
  useEffect(() => { api.listCameras().then((r) => setCameras(r.items)).catch(() => {}) }, [])
  return (<div><LiveBoard occ={occ} cameras={cameras} /><Events occ={occ} cameras={cameras} /></div>)
}
