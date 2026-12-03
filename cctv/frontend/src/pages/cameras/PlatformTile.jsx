import { useEffect, useMemo, useState } from 'react'
import * as api from '../../lib/saasApi.js'
import { STATE_COLORS, seatDisplay } from '../../lib/seatState.js'
import LiveTile from './LiveTile.jsx'
import SeatLayer from './SeatLayer.jsx'

const toRoi = (r) => ({ x1: r.x1, y1: r.y1, x2: r.x2, y2: r.y2 })

// One platform camera: the existing LiveTile (single WebRTC stream) + a seat-region layer drawn over that same <video>
// + seat management below. occupancy.read shows regions/states; occupancy.manage additionally enables drawing/editing.
export default function PlatformTile({ cam, occ, canRead, canManage, onDelete, onTest }) {
  const [editing, setEditing] = useState(false)
  const [selectedId, setSelectedId] = useState(null)
  const [draft, setDraft] = useState(null)          // {id|null, roi} – unsaved region (new when id is null)
  const [label, setLabel] = useState('')
  const [wsId, setWsId] = useState('')
  const [active, setActive] = useState(true)
  const [wsName, setWsName] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState(null)

  const camWs = useMemo(() => occ.workstations.filter((w) => w.camera_id === cam.id), [occ.workstations, cam.id])
  const camWsIds = useMemo(() => new Set(camWs.map((w) => w.id)), [camWs])
  const seats = useMemo(() => occ.seats.filter((s) => camWsIds.has(s.workstation_id)), [occ.seats, camWsIds])
  const regionSeats = seats.filter((s) => s.roi)
  const sel = seats.find((s) => s.id === selectedId) || null
  const editable = editing && canManage

  useEffect(() => { if (!wsId || !camWsIds.has(wsId)) setWsId(camWs[0]?.id || '') }, [camWs, camWsIds, wsId])
  useEffect(() => {                                   // selecting a seat loads its form fields
    if (sel) { setLabel(sel.label); setActive(sel.is_active) }
  }, [selectedId]) // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (draft?.id == null && draft && !label) setLabel(`Seat ${seats.length + 1}`) }, [draft]) // eslint-disable-line react-hooks/exhaustive-deps

  const run = async (fn) => { setBusy(true); setErr(null); try { await fn(); await occ.refresh() } catch (e) { setErr(e.message) } setBusy(false) }
  const discard = () => { setDraft(null); setSelectedId(null); setLabel('') }

  const saveNew = () => run(async () => {
    await api.createSeat({ workstation_id: wsId, label: label.trim(), roi: toRoi(draft.roi) })
    discard()
  })
  const saveExisting = () => run(async () => {
    const patch = { label: label.trim(), is_active: active }
    if (draft && draft.id === sel.id) patch.roi = toRoi(draft.roi)
    await api.updateSeat(sel.id, patch)
    setDraft(null)
  })
  const del = () => { if (window.confirm(`Delete seat "${sel.label}" and its vacancy history?`)) run(async () => { await api.deleteSeat(sel.id); discard() }) }
  const addWs = () => run(async () => { const w = await api.createWorkstation({ name: wsName.trim(), camera_id: cam.id }); setWsName(''); setWsId(w.id) })

  const selectSeat = (id) => {                         // an unsaved region belongs to ONE seat; switching drops it
    setDraft((d) => (d && d.id !== id ? null : d)); setSelectedId(id); if (id == null) setLabel('')
  }
  const modified = draft && sel && draft.id === sel.id
  const panel = !canRead ? null : (
    <section className="seat-panel" aria-label={`Seats for ${cam.name}`}>
      <div className="seat-panel-head">
        <strong>Seats ({seats.length})</strong>
        {canManage && <button className={editing ? 'ai-on' : ''} onClick={() => { setEditing(!editing); discard() }}>{editing ? 'Done editing' : 'Edit seat regions'}</button>}
      </div>
      {occ.live.error && <p className="sub warn">Live seat state unavailable: {occ.live.error}</p>}
      {occ.live.engineRunning === false && <p className="sub warn">The occupancy engine is not running on the server.</p>}
      {seats.length === 0 && <p className="sub">{canManage ? 'No seats yet. Click “Edit seat regions”, then drag on the video to draw a seat.' : 'No seats configured for this camera.'}</p>}
      <ul className="seat-list">
        {seats.map((s) => {
          const d = seatDisplay(occ.liveById[s.id], s)
          return (
            <li key={s.id} className={s.id === selectedId ? 'sel' : ''} onClick={() => editable && selectSeat(s.id)}>
              <span className="dot" style={{ background: s.is_active ? STATE_COLORS[d.key] : STATE_COLORS.NOT_MONITORED }} />
              <span><strong>{s.label}</strong> <em className="sub">{occ.wsById[s.workstation_id]?.name}</em></span>
              <span className="seat-state">{s.is_active ? d.label : 'INACTIVE'}{d.detail ? <small> — {d.detail}</small> : null}</span>
            </li>
          )
        })}
      </ul>

      {editable && (
        <div className="seat-edit">
          {camWs.length === 0 ? <p className="sub warn">This camera has no workstation yet. Create one to start adding seats.</p> : null}
          <div className="row-inline">
            <label>Workstation
              <select value={wsId} onChange={(e) => setWsId(e.target.value)} disabled={sel != null}>
                {camWs.map((w) => <option key={w.id} value={w.id}>{w.name} ({w.seat_count} seats)</option>)}
              </select>
            </label>
            <label>New workstation<input value={wsName} onChange={(e) => setWsName(e.target.value)} placeholder="e.g. Row A" maxLength={255} /></label>
            <button disabled={busy || !wsName.trim()} onClick={addWs}>Add workstation</button>
          </div>
          {!draft && !sel && <p className="sub">Drag on the video to draw a new seat region, or click an existing region to edit it.</p>}
          {(draft?.id == null && draft) || sel ? (
            <div className="row-inline">
              <label>Seat label<input value={label} onChange={(e) => setLabel(e.target.value)} maxLength={100} /></label>
              {sel && <label className="check"><input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} /> Monitor this seat</label>}
              {draft?.id == null && draft
                ? <button disabled={busy || !label.trim() || !wsId} onClick={saveNew}>Save new seat</button>
                : <button disabled={busy || !label.trim() || (!modified && label.trim() === sel.label && active === sel.is_active)} onClick={saveExisting}>Save changes{modified ? ' (region moved)' : ''}</button>}
              {sel && <button className="danger" disabled={busy} onClick={del}>Delete seat</button>}
              <button className="link" onClick={discard}>Cancel</button>
            </div>
          ) : null}
          {draft && <p className="sub">Region: x {draft.roi.x1.toFixed(3)}–{draft.roi.x2.toFixed(3)}, y {draft.roi.y1.toFixed(3)}–{draft.roi.y2.toFixed(3)} (fraction of the video frame)</p>}
        </div>
      )}
      {err && <div className="banner">{err}</div>}
    </section>
  )

  const overlay = canRead ? (
    <SeatLayer seats={regionSeats} liveById={occ.liveById} editable={editable} selectedId={selectedId} draft={draft}
      onSelect={selectSeat} onDraft={setDraft} />
  ) : null

  return <LiveTile cam={cam} onDelete={onDelete} onTest={onTest} overlay={overlay} extra={panel} />
}
