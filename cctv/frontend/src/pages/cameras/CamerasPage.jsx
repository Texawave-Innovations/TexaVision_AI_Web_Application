import { useCallback, useEffect, useState } from 'react'
import * as api from '../../lib/saasApi.js'
import PlatformTile from './PlatformTile.jsx'
import { Card, EmptyState, Icon, KpiCard, KpiGrid, SearchBox, Segmented, StatusDot } from '../../components/kit.jsx'
import { relTime } from '../../lib/api/notify.js'
import './cameras.css'

const EMPTY = {
  name: '', host: '', protocol: 'rtsp', manufacturer: '', device_type: 'camera', channel: 1, rtsp_port: 554,
  rtsp_tls: false, rtsp_path: '/', onvif_port: 80, username: '', password: '',
}

function clean(f) {
  const o = { ...f, channel: Number(f.channel), rtsp_port: Number(f.rtsp_port), onvif_port: Number(f.onvif_port) }
  for (const k of ['manufacturer', 'username', 'password']) if (!o[k]) delete o[k]
  return o
}

function ResultBox({ r }) {
  if (!r) return null
  const x = r.result ?? r
  return (
    <div className={`result ${x.ok ? 'good' : 'bad'}`}>
      <strong>{x.ok ? 'Connection OK' : `Failed: ${x.code}`}</strong> — {x.message}
      {x.ok && <div className="sub">{x.video_codec ? `Video ${x.video_codec}` : ''}{x.latency_ms != null ? ` · ${x.latency_ms} ms` : ''}{x.auth_scheme ? ` · auth ${x.auth_scheme}` : ''}</div>}
      {r.resolved_url && <div className="sub">Resolved stream: {r.resolved_url}</div>}
      {r.onvif && <div className="sub">ONVIF: {r.onvif.manufacturer} {r.onvif.model} (fw {r.onvif.firmware}) · profiles: {r.onvif.profiles.map((p) => `${p.name || p.token}${p.width ? ` ${p.width}x${p.height}` : ''}`).join(', ')}</div>}
    </div>
  )
}

export default function CamerasPage({ occ, canRead = false, canManage = false }) {
  const [cams, setCams] = useState([])
  const [err, setErr] = useState(null)
  const [catalog, setCatalog] = useState(null)
  const [f, setF] = useState(EMPTY)
  const [showForm, setShowForm] = useState(false)
  const [testRes, setTestRes] = useState(null)
  const [busy, setBusy] = useState(false)
  const [found, setFound] = useState(null)
  const [tileTest, setTileTest] = useState(null)
  const set = (k, num) => (e) => setF({ ...f, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value })

  const load = useCallback(async () => {
    try { setCams((await api.listCameras()).items); setErr(null) } catch (e) { setErr(e.message) }
  }, [])
  useEffect(() => { load(); const t = setInterval(load, 3000); return () => clearInterval(t) }, [load])
  useEffect(() => { api.brands().then(setCatalog).catch(() => {}) }, [])

  const run = async (fn) => { setBusy(true); setErr(null); try { await fn() } catch (e) { setErr(e.message) } setBusy(false) }
  const onTest = () => run(async () => setTestRes(await api.testNewCamera(clean(f))))
  const onSave = (e) => { e.preventDefault(); run(async () => { await api.createCamera(clean(f)); setF(EMPTY); setTestRes(null); setShowForm(false); await load() }) }
  const onDiscover = () => run(async () => setFound((await api.discover()).devices))
  const onDelete = (c) => { if (window.confirm(`Delete camera "${c.name}" and its stored credentials?`)) run(async () => { await api.deleteCamera(c.id); await load() }) }
  const onTileTest = (c) => run(async () => setTileTest({ name: c.name, r: await api.testCamera(c.id) }))
  const useFound = (d) => { setF({ ...EMPTY, host: d.ip, protocol: 'onvif', onvif_port: d.onvif_port, name: d.name || d.ip, manufacturer: d.hardware || '' }); setShowForm(true); setFound(null) }
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('all')
  const [view, setView] = useState('tiles')
  const online = cams.filter((c) => c.status === 'online').length
  const shown = cams.filter((c) => (status === 'all' || (status === 'online' ? c.status === 'online' : c.status !== 'online'))
    && `${c.name} ${c.host || ''} ${c.location_description || ''} ${c.manufacturer || ''} ${c.protocol}`.toLowerCase().includes(q.trim().toLowerCase()))
  const tone = (c) => (c.status === 'online' ? 'green' : 'red')
  const brand = catalog?.profiles.find((p) => p.key === f.manufacturer.toLowerCase())

  return (
    <div>
      <KpiGrid>
        <KpiCard icon="camera" tone="blue" label="Cameras" value={cams.length} hint="registered" />
        <KpiCard icon="play" tone="green" label="Online" value={online} hint={cams.length ? `${Math.round((online / cams.length) * 100)}% of cameras` : undefined} />
        <KpiCard icon="pause" tone={cams.length - online > 0 ? 'red' : 'muted'} label="Offline / other" value={cams.length - online} />
        <KpiCard icon="eye" tone="violet" label="AI detection on" value={cams.filter((c) => c.ai_detection_enabled).length} hint="cameras" />
      </KpiGrid>
      <div className="filterbar cam-bar">
        <SearchBox value={q} onChange={setQ} placeholder="Search name, host, location…" label="Search cameras" />
        <Segmented label="Status filter" value={status} onChange={setStatus} options={[['all', `All (${cams.length})`], ['online', `Online (${online})`], ['offline', `Offline (${cams.length - online})`]]} />
        <Segmented label="View" value={view} onChange={setView} options={[['tiles', 'Live tiles'], ['list', 'List']]} />
        <span className="cam-bar-gap" />
        <button onClick={onDiscover} disabled={busy}><Icon name="search" size={15} /> Discover ONVIF</button>
        <button className="primary" onClick={() => { setShowForm(!showForm); setTestRes(null) }}><Icon name={showForm ? 'x' : 'plus'} size={15} /> {showForm ? 'Close' : 'Add camera'}</button>
      </div>
      {err && <div className="banner">{err}</div>}

      {found && (
        <div className="panel">
          <h3>Discovered on this network ({found.length})</h3>
          {found.length === 0 && <p className="sub">No ONVIF devices answered. Multicast discovery only reaches this server's own network segment.</p>}
          {found.map((d) => (
            <div key={d.ip} className="row">
              <span>{d.name || 'ONVIF device'} · {d.ip}:{d.onvif_port} {d.hardware ? `· ${d.hardware}` : ''}</span>
              {d.already_registered ? <em className="sub">already added</em> : <button onClick={() => useFound(d)}>Use</button>}
            </div>
          ))}
        </div>
      )}

      {tileTest && <div className="panel"><h3>Test: {tileTest.name}</h3><ResultBox r={tileTest.r} /><button className="link" onClick={() => setTileTest(null)}>dismiss</button></div>}

      {showForm && (
        <form className="panel form" onSubmit={onSave}>
          <h3>Add camera / NVR channel</h3>
          <div className="fields">
            <label>Name<input value={f.name} onChange={set('name')} required /></label>
            <label>Host (IP or DNS name)<input value={f.host} onChange={set('host')} required placeholder="192.168.1.50" /></label>
            <label>Protocol
              <select value={f.protocol} onChange={set('protocol')}>
                <option value="rtsp">RTSP / RTSPS (direct)</option>
                <option value="onvif">ONVIF (auto-detect stream)</option>
              </select>
            </label>
            <label>Brand profile
              <input list="brands" value={f.manufacturer} onChange={set('manufacturer')} placeholder="generic" />
              <datalist id="brands">{catalog?.profiles.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}</datalist>
            </label>
            <label>Device type
              <select value={f.device_type} onChange={set('device_type')}>
                <option value="camera">Camera</option><option value="nvr">NVR</option><option value="dvr">DVR</option>
              </select>
            </label>
            {f.device_type !== 'camera' && <label>Channel<input type="number" min="1" max="256" value={f.channel} onChange={set('channel')} /></label>}
            {f.protocol === 'rtsp' ? <>
              <label>RTSP port<input type="number" value={f.rtsp_port} onChange={set('rtsp_port')} /></label>
              <label>Stream path<input value={f.rtsp_path} onChange={set('rtsp_path')} placeholder="/ (uses brand template)" /></label>
              <label className="check"><input type="checkbox" checked={f.rtsp_tls} onChange={set('rtsp_tls')} /> RTSPS (TLS)</label>
            </> : <label>ONVIF port<input type="number" value={f.onvif_port} onChange={set('onvif_port')} /></label>}
            <label>Username<input value={f.username} onChange={set('username')} autoComplete="off" /></label>
            <label>Password<input type="password" value={f.password} onChange={set('password')} autoComplete="new-password" /></label>
          </div>
          {brand && !brand.verified && brand.key !== 'generic' && <p className="sub warn">“{brand.label}” is an untested URL template, not a verified integration. Use “Test connection” before saving.</p>}
          <p className="sub">The password is encrypted on the server and never shown again.</p>
          <ResultBox r={testRes} />
          <div className="actions">
            <button type="button" onClick={onTest} disabled={busy || !f.host}>Test connection</button>
            <button type="submit" disabled={busy || !f.name || !f.host}>Save camera</button>
          </div>
        </form>
      )}

      {view === 'tiles' ? (
        <main className="grid cam-grid">
          {shown.map((c) => <PlatformTile key={c.id} cam={c} occ={occ} canRead={canRead} canManage={canManage} onDelete={onDelete} onTest={onTileTest} />)}
        </main>
      ) : shown.length > 0 && (
        <Card pad={false} label="Camera list"><div className="table-wrap"><table className="tbl">
          <thead><tr><th>Camera</th><th>Location</th><th>Address</th><th>Protocol</th><th>Status</th><th>AI</th><th>Last checked</th><th /></tr></thead>
          <tbody>{shown.map((c) => (
            <tr key={c.id}>
              <td><strong>{c.name}</strong><div className="sub">{[c.manufacturer, c.model].filter(Boolean).join(' ') || c.device_type}</div></td>
              <td>{c.location_description || <span className="sub">—</span>}</td>
              <td>{c.host || '—'}{c.device_type !== 'camera' ? ` · ch ${c.channel}` : ''}</td>
              <td>{c.protocol.toUpperCase()}</td>
              <td><StatusDot tone={tone(c)} label={c.status} /></td>
              <td>{c.ai_detection_enabled ? 'On' : 'Off'}</td>
              <td>{c.last_checked_at ? relTime(c.last_checked_at) : 'never'}</td>
              <td className="cam-actions"><button onClick={() => onTileTest(c)}>Test</button><button className="danger" onClick={() => onDelete(c)}>Delete</button></td>
            </tr>))}</tbody></table></div></Card>
      )}
      {cams.length === 0 && !err && <EmptyState icon="camera" title="No cameras yet" action={<button className="primary" onClick={() => setShowForm(true)}>Add your first camera</button>}>Add an RTSP or ONVIF camera / NVR channel to start live monitoring and occupancy tracking.</EmptyState>}
      {cams.length > 0 && shown.length === 0 && <EmptyState icon="search" title="No cameras match" action={<button onClick={() => { setQ(''); setStatus('all') }}>Clear filters</button>}>Try a different search or status filter.</EmptyState>}
    </div>
  )
}
