import { useCallback, useEffect, useMemo, useState } from 'react'
import * as api from '../../lib/saasApi.js'
import { STATE_COLORS, fmtDuration, seatDisplay } from '../../lib/seatState.js'
import { Card, Donut, EmptyState, ErrorState, Icon, KpiCard, KpiGrid, SearchBox, Segmented, SkeletonBlock, StatusDot } from '../../components/kit.jsx'
import './occupancy.css'

const PAGE = 20
const REASON = { returned: 'Seat reoccupied', observation_lost: 'Camera / observation lost', seat_removed: 'Seat removed or deactivated' }
const fmt = (iso) => (iso ? new Date(iso).toLocaleString() : '—')
const toIso = (local) => (local ? new Date(local).toISOString() : '')
const KEYS = ['OCCUPIED', 'EMPTY', 'EMPTY_PENDING', 'UNKNOWN', 'NOT_MONITORED']
const TONE = { OCCUPIED: 'green', EMPTY: 'red', EMPTY_PENDING: 'amber', UNKNOWN: 'muted', NOT_MONITORED: 'muted' }
const NAME = { OCCUPIED: 'Occupied', EMPTY: 'Empty', EMPTY_PENDING: 'Verifying', UNKNOWN: 'Unknown', NOT_MONITORED: 'Not monitored' }

function useNow(ms = 1000) {
  const [n, setN] = useState(Date.now())
  useEffect(() => { const t = setInterval(() => setN(Date.now()), ms); return () => clearInterval(t) }, [ms])
  return n
}

function LiveBoard({ occ, cameras }) {
  const [q, setQ] = useState('')
  const [filter, setFilter] = useState('all')
  const camName = Object.fromEntries(cameras.map((c) => [c.id, c.name]))
  const rows = occ.seats.map((s) => ({ s, ws: occ.wsById[s.workstation_id], d: seatDisplay(occ.liveById[s.id], s) }))
  const state = (r) => (r.s.is_active ? r.d.key : 'NOT_MONITORED')
  const count = (k) => rows.filter((r) => state(r) === k).length
  const engineOff = occ.live.engineRunning === false
  const visible = rows.filter((r) => (filter === 'all' || state(r) === filter)
    && `${r.s.label} ${r.ws?.name || ''} ${camName[r.ws?.camera_id] || ''}`.toLowerCase().includes(q.trim().toLowerCase()))
  const byWs = useMemo(() => {
    const m = new Map()
    for (const r of visible) { const k = r.ws?.name ?? 'Unassigned'; if (!m.has(k)) m.set(k, []); m.get(k).push(r) }
    return [...m.entries()]
  }, [visible])
  const monitored = rows.filter((r) => r.s.is_active).length

  if (!occ.loaded) return <Card title="Live seat status" icon="seat"><SkeletonBlock rows={5} /></Card>
  return (
    <>
      <KpiGrid>
        <KpiCard icon="seat" tone="violet" label="Seats" value={rows.length} hint={`${monitored} monitored`} />
        <KpiCard icon="users" tone="green" label="Occupied" value={engineOff ? null : count('OCCUPIED')} unavailable="Engine offline" />
        <KpiCard icon="seat" tone="red" label="Empty" value={engineOff ? null : count('EMPTY')} hint={count('EMPTY_PENDING') ? `${count('EMPTY_PENDING')} being verified` : undefined} unavailable="Engine offline" />
        <KpiCard icon="info" tone="muted" label="Unknown / not monitored" value={engineOff ? null : count('UNKNOWN') + count('NOT_MONITORED')} hint="camera offline or no frames" unavailable="Engine offline" />
      </KpiGrid>
      {occ.live.error && <ErrorState error={`Live state unavailable: ${occ.live.error}`} title="Live occupancy error" />}
      {engineOff && <div className="banner">The occupancy engine is not running on the server. Live values are unavailable (not zero).</div>}

      <div className="layout-2 occ-top">
        <Card title="Seat map" subtitle="Grouped by workstation. Colors follow the live engine state." icon="grid"
          actions={<>
            <SearchBox value={q} onChange={setQ} placeholder="Search seat / workstation" label="Search seats" />
            <Segmented label="State filter" value={filter} onChange={setFilter} options={[['all', 'All'], ['OCCUPIED', 'Occupied'], ['EMPTY', 'Empty'], ['UNKNOWN', 'Unknown']]} />
          </>}>
          {rows.length === 0 ? <EmptyState icon="seat" title="No seats configured yet">Open the Cameras section and use “Edit seat regions” on a live camera to draw seats.</EmptyState>
            : byWs.length === 0 ? <EmptyState icon="search" title="No seats match" action={<button onClick={() => { setQ(''); setFilter('all') }}>Clear filters</button>} />
              : <div className="ws-grid">{byWs.map(([name, list]) => (
                <div className="ws-card" key={name}>
                  <div className="ws-head"><Icon name="grid" size={14} /><strong>{name}</strong><small>{camName[list[0].ws?.camera_id] ?? ''}</small></div>
                  <div className="seat-chips">{list.map(({ s, d }) => {
                    const k = state({ s, d })
                    return (
                      <div key={s.id} className={`seat-chip seat-${TONE[k]}`} title={`${s.label}: ${s.is_active ? d.label : 'INACTIVE'}${d.detail ? ` — ${d.detail}` : ''}`}>
                        <i style={{ background: STATE_COLORS[k] }} /><span>{s.label}</span><small>{s.is_active ? NAME[k] : 'Inactive'}</small>
                      </div>)
                  })}</div>
                </div>))}</div>}
        </Card>
        <Card title="Occupancy now" icon="users">
          <Donut center={engineOff ? 'N/A' : `${count('OCCUPIED')}/${monitored}`} sub="occupied" segments={KEYS.filter((k) => k !== 'NOT_MONITORED').map((k) => ({ label: NAME[k], value: engineOff ? 0 : count(k), tone: TONE[k] }))} />
        </Card>
      </div>

      {rows.length > 0 && (
        <Card title="Seat details" icon="seat" pad={false}>
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Seat</th><th>Workstation</th><th>Camera</th><th>State</th><th>Detail</th></tr></thead>
            <tbody>{visible.map(({ s, ws, d }) => { const k = state({ s, d }); return (
              <tr key={s.id}>
                <td><strong>{s.label}</strong></td><td>{ws?.name ?? '—'}</td><td>{camName[ws?.camera_id] ?? '—'}</td>
                <td><StatusDot tone={TONE[k]} label={s.is_active ? d.label : 'INACTIVE'} /></td>
                <td className="sub">{d.detail}</td>
              </tr>) })}
            {visible.length === 0 && <tr><td colSpan="5" className="sub">No seats match.</td></tr>}</tbody>
          </table></div>
        </Card>)}
    </>)
}

function Snapshot({ id, onClose }) {
  const [url, setUrl] = useState(null)
  const [err, setErr] = useState(null)
  useEffect(() => {
    let u, dead = false
    api.eventSnapshotUrl(id).then((x) => { u = x; if (!dead) setUrl(x) }).catch((e) => !dead && setErr(e.message))
    return () => { dead = true; if (u) URL.revokeObjectURL(u) }
  }, [id])
  useEffect(() => { const k = (e) => e.key === 'Escape' && onClose(); window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k) }, [onClose])
  return (
    <div className="modal" onClick={onClose} role="dialog" aria-modal="true" aria-label="Event snapshot">
      <div className="modal-body" onClick={(e) => e.stopPropagation()}>
        {err ? <p className="banner">{err}</p> : url ? <img src={url} alt="Frame captured when the vacancy was confirmed" /> : <SkeletonBlock rows={3} label="Loading snapshot" />}
        <p className="sub">Frame captured when the vacancy was confirmed; the seat region is outlined in red.</p>
        <button onClick={onClose}>Close</button>
      </div>
    </div>
  )
}

function Events({ occ, cameras }) {
  const blank = { seat_id: '', camera_id: '', status: '', since: '', until: '' }
  const [f, setF] = useState(blank)
  const [page, setPage] = useState(0)
  const [data, setData] = useState(null)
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
  const total = data?.total ?? 0
  const pages = Math.max(1, Math.ceil(total / PAGE))
  const active = Object.values(f).filter(Boolean).length
  return (
    <Card title="Vacancy event history" subtitle="Every confirmed empty-seat period, newest first" icon="clock"
      actions={<span className="sub">{data ? `${total} event(s)` : ''}</span>}>
      <div className="filterbar">
        <label>Seat<select value={f.seat_id} onChange={set('seat_id')}><option value="">All seats</option>
          {occ.seats.map((s) => <option key={s.id} value={s.id}>{s.label} ({occ.wsById[s.workstation_id]?.name ?? '—'})</option>)}</select></label>
        <label>Camera<select value={f.camera_id} onChange={set('camera_id')}><option value="">All cameras</option>
          {cameras.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}</select></label>
        <label>Status<select value={f.status} onChange={set('status')}><option value="">All</option><option value="open">Ongoing</option><option value="closed">Closed</option></select></label>
        <label>Started after<input type="datetime-local" value={f.since} onChange={set('since')} /></label>
        <label>Started before<input type="datetime-local" value={f.until} onChange={set('until')} /></label>
        {active > 0 && <button onClick={() => { setF(blank); setPage(0) }}>Clear filters</button>}
      </div>
      {err ? <ErrorState error={err} onRetry={load} />
        : !data ? <SkeletonBlock rows={5} label="Loading events" />
          : data.items.length === 0 ? <EmptyState icon="clock" title={active ? 'No vacancy events match' : 'No vacancy events yet'}>{active ? 'Try widening the filters.' : 'Events appear when a monitored seat stays empty past the confirmation time.'}</EmptyState>
            : (
              <div className="table-wrap"><table className="tbl">
                <thead><tr><th>Seat</th><th>Vacancy started</th><th>Confirmed</th><th>Ended</th><th>Duration</th><th>End reason</th><th /></tr></thead>
                <tbody>
                  {data.items.map((e) => {
                    const dur = e.is_open ? (e.confirmed_at ? (now - new Date(e.confirmed_at).getTime()) / 1000 : null) : e.duration_seconds
                    return (
                      <tr key={e.id} className={e.is_open ? 'open' : ''}>
                        <td><strong>{e.seat_label ?? '—'}</strong><div className="sub">{e.workstation_name}</div></td>
                        <td>{fmt(e.started_at)}</td>
                        <td>{fmt(e.confirmed_at)}</td>
                        <td>{e.is_open ? <StatusDot tone="red" label="Ongoing" /> : fmt(e.ended_at)}</td>
                        <td><b>{fmtDuration(dur)}</b></td>
                        <td>{e.is_open ? '—' : REASON[e.end_reason] ?? e.end_reason ?? '—'}{e.reopen_count ? <div className="sub">resumed {e.reopen_count}×</div> : null}</td>
                        <td>{e.has_snapshot ? <button className="link" onClick={() => setSnap(e.id)}>Snapshot</button> : null}</td>
                      </tr>)
                  })}
                </tbody>
              </table></div>)}
      {total > PAGE && (
        <div className="toolbar occ-pager">
          <button disabled={page === 0} onClick={() => setPage(page - 1)}>Previous</button>
          <span className="sub">Page {page + 1} of {pages}</span>
          <button disabled={page + 1 >= pages} onClick={() => setPage(page + 1)}>Next</button>
        </div>)}
      {snap && <Snapshot id={snap} onClose={() => setSnap(null)} />}
    </Card>
  )
}

export default function OccupancyPage({ occ }) {
  const [cameras, setCameras] = useState([])
  useEffect(() => { api.listCameras().then((r) => setCameras(r.items)).catch(() => {}) }, [])
  return (<div><LiveBoard occ={occ} cameras={cameras} /><Events occ={occ} cameras={cameras} /></div>)
}
