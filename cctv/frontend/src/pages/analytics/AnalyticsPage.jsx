import { useMemo, useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Stat, useAction, useAsync, can, fmtDuration } from '../../components/ui.jsx'
import {
  analyticsCameras, analyticsSeats, analyticsSummary, analyticsTimeseries, analyticsWorkstations, currentOrganization,
  exportReport, listCamerasForFilter, listTeams, listWorkstationsForFilter,
} from '../../lib/api/analytics.js'
import './analytics.css'

const pad = (n) => String(n).padStart(2, '0')
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
const daysAgo = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return d }
const pct = (v) => (v == null ? null : `${Number(v).toFixed(1)}%`)
const hours = (s) => (s == null ? '—' : `${(s / 3600).toFixed(1)} h`)

const REPORTS = [
  ['seats', 'Seats'], ['workstations', 'Workstations'], ['cameras', 'Cameras'],
  ['timeseries', 'Trend (per period)'], ['vacancy_events', 'Vacancy events'],
]

function UtilBar({ value }) {
  if (value == null) return <span className="sub">no data</span>
  const v = Math.max(0, Math.min(100, value))
  return (
    <span className="an-bar" role="img" aria-label={`Utilization ${v.toFixed(1)} percent`}>
      <span className="an-bar-fill" style={{ width: `${v}%` }} />
      <span className="an-bar-text">{v.toFixed(1)}%</span>
    </span>)
}

function SortTable({ caption, rows, columns, empty }) {
  const [sort, setSort] = useState({ key: columns[0].key, dir: 1 })
  const sorted = useMemo(() => {
    const k = sort.key
    return [...rows].sort((a, b) => {
      const x = a[k], y = b[k]
      if (x == null && y == null) return 0
      if (x == null) return 1          // missing values always last
      if (y == null) return -1
      return (typeof x === 'number' ? x - y : String(x).localeCompare(String(y))) * sort.dir
    })
  }, [rows, sort])
  if (!rows.length) return <Empty>{empty}</Empty>
  const toggle = (key) => setSort((s) => (s.key === key ? { key, dir: -s.dir } : { key, dir: 1 }))
  return (
    <div className="table-wrap">
      <table className="tbl">
        <caption className="an-sr">{caption}</caption>
        <thead>
          <tr>
            {columns.map((c) => (
              <th key={c.key} scope="col" aria-sort={sort.key === c.key ? (sort.dir === 1 ? 'ascending' : 'descending') : 'none'}>
                <button className="link an-sort" onClick={() => toggle(c.key)}>
                  {c.label}{sort.key === c.key ? (sort.dir === 1 ? ' ▲' : ' ▼') : ''}
                </button>
              </th>))}
          </tr>
        </thead>
        <tbody>
          {sorted.map((r, i) => (
            <tr key={r.seat_id || r.workstation_id || r.camera_id || `${r.camera}-${i}`}>
              {columns.map((c) => <td key={c.key}>{c.render ? c.render(r) : (r[c.key] ?? '—')}</td>)}
            </tr>))}
        </tbody>
      </table>
    </div>)
}

const utilCol = { key: 'utilization_pct', label: 'Utilization', render: (r) => <UtilBar value={r.utilization_pct} /> }
const common = [
  utilCol,
  { key: 'occupied_seconds', label: 'Occupied', render: (r) => hours(r.occupied_seconds) },
  { key: 'empty_seconds', label: 'Empty', render: (r) => hours(r.empty_seconds) },
  { key: 'unknown_seconds', label: 'Unknown', render: (r) => hours(r.unknown_seconds) },
  { key: 'vacancy_events', label: 'Vacancy events' },
  { key: 'avg_vacancy_seconds', label: 'Avg vacancy', render: (r) => fmtDuration(r.avg_vacancy_seconds) },
  { key: 'longest_vacancy_seconds', label: 'Longest vacancy', render: (r) => fmtDuration(r.longest_vacancy_seconds) },
]
const SEAT_COLS = [{ key: 'workstation', label: 'Workstation' }, { key: 'seat', label: 'Seat' }, ...common]
const WS_COLS = [{ key: 'workstation', label: 'Workstation' }, { key: 'seats', label: 'Seats' }, ...common]
const CAM_COLS = [
  { key: 'camera', label: 'Camera' },
  { key: 'status', label: 'Status', render: (r) => (r.status ? <Badge kind={r.status === 'online' ? 'good' : ''}>{r.status}</Badge> : '—') },
  { key: 'seats', label: 'Seats' }, ...common,
]

// Hand-written SVG bar chart. A null utilization_pct means "no data" and is drawn as a hatched gap, never as 0.
function TrendChart({ items, period }) {
  const W = 720, H = 260, L = 40, R = 10, T = 12, B = 44
  const iw = W - L - R, ih = H - T - B
  const n = items.length
  const slot = iw / Math.max(n, 1), bw = Math.max(1, Math.min(48, slot * 0.7))
  const every = Math.max(1, Math.ceil(n / 12))
  const y = (v) => T + ih - (v / 100) * ih
  const withData = items.filter((i) => i.utilization_pct != null).length
  return (
    <svg className="an-chart" viewBox={`0 0 ${W} ${H}`} width="100%" role="img" aria-labelledby="an-chart-t an-chart-d">
      <title id="an-chart-t">Seat utilization per {period.replace('ly', '').replace('dai', 'day')}</title>
      <desc id="an-chart-d">
        Bar chart of utilization percent for {n} periods; {withData} have data and {n - withData} have no data. The same values are listed in the table below the chart.
      </desc>
      <defs>
        <pattern id="an-hatch" width="6" height="6" patternUnits="userSpaceOnUse" patternTransform="rotate(45)">
          <line x1="0" y1="0" x2="0" y2="6" stroke="currentColor" strokeWidth="2" opacity="0.35" />
        </pattern>
      </defs>
      {[0, 25, 50, 75, 100].map((t) => (
        <g key={t}>
          <line x1={L} x2={W - R} y1={y(t)} y2={y(t)} className="an-grid" />
          <text x={L - 6} y={y(t) + 4} textAnchor="end" className="an-axis">{t}%</text>
        </g>))}
      {items.map((it, i) => {
        const cx = L + slot * i + slot / 2, x = cx - bw / 2
        const v = it.utilization_pct
        return (
          <g key={it.bucket}>
            <title>{v == null ? `${it.bucket}: no data` : `${it.bucket}: ${v.toFixed(1)}% utilization`}</title>
            {v == null
              ? <rect x={x} y={T} width={bw} height={ih} fill="url(#an-hatch)" className="an-nodata" />
              : <rect x={x} y={y(v)} width={bw} height={Math.max(0, T + ih - y(v))} className="an-barrect" rx="2" />}
            {i % every === 0 && (
              <text x={cx} y={H - B + 14} textAnchor="end" className="an-axis" transform={`rotate(-35 ${cx} ${H - B + 14})`}>{it.bucket}</text>)}
          </g>)
      })}
      {withData === 0 && <text x={W / 2} y={H / 2} textAnchor="middle" className="an-axis">No data for this range</text>}
    </svg>)
}

export default function AnalyticsPage({ user }) {
  const canExport = can(user, 'reports.export')
  const org = useAsync(currentOrganization, [])
  const cams = useAsync(listCamerasForFilter, [])
  const wss = useAsync(listWorkstationsForFilter, [])
  const teams = useAsync(listTeams, [])

  const [from, setFrom] = useState(iso(daysAgo(6)))
  const [to, setTo] = useState(iso(new Date()))
  const [tzOver, setTzOver] = useState('')
  const [period, setPeriod] = useState('daily')
  const [cameraId, setCameraId] = useState('')
  const [wsId, setWsId] = useState('')
  const [teamId, setTeamId] = useState('')
  const [report, setReport] = useState('seats')
  const [runExport, exSt, clearEx] = useAction()

  const orgTz = org.data?.timezone || 'UTC'
  const tz = tzOver.trim()
  const rangeBad = !from || !to ? 'Choose both a start and an end date.' : from > to ? 'The start date must not be after the end date.' : null
  const base = useMemo(() => ({
    from, to, tz: tz || undefined, camera_id: cameraId, workstation_id: wsId, team_id: teamId,
  }), [from, to, tz, cameraId, wsId, teamId])
  const key = JSON.stringify(base)

  const main = useAsync(async () => {
    if (rangeBad) return null
    const [summary, seats, workstations, cameras] = await Promise.all([
      analyticsSummary(base), analyticsSeats(base), analyticsWorkstations(base), analyticsCameras(base)])
    return { summary, seats: seats.items, workstations: workstations.items, cameras: cameras.items }
  }, [key, rangeBad])
  const series = useAsync(async () => (rangeBad ? null : analyticsTimeseries({ ...base, period })), [key, period, rangeBad])

  const preset = (kind) => {
    const now = new Date()
    setTo(iso(now))
    setFrom(kind === 'month' ? iso(new Date(now.getFullYear(), now.getMonth(), 1)) : iso(daysAgo(kind - 1)))
  }
  const doExport = (format) => runExport(
    () => exportReport(report, format, { ...base, period }), `${format.toUpperCase()} report downloaded`)

  const zones = useMemo(() => {
    try { return Intl.supportedValuesOf('timeZone') } catch { return [] }
  }, [])
  const sum = main.data?.summary
  const noSeats = sum && sum.seats_monitored === 0

  return (
    <div className="analytics">
      <h1 className="page-title">Analytics</h1>

      <section className="panel" aria-label="Report controls">
        <div className="toolbar">
          <span className="sub">Quick range:</span>
          <button onClick={() => preset(7)}>Last 7 days</button>
          <button onClick={() => preset(30)}>Last 30 days</button>
          <button onClick={() => preset('month')}>This month</button>
        </div>
        <div className="fields">
          <label>From<input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
          <label>To<input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
          <label>Timezone
            <input list="an-zones" value={tzOver} placeholder={`Organization default: ${orgTz}`}
              onChange={(e) => setTzOver(e.target.value)} />
            <datalist id="an-zones">{zones.map((z) => <option key={z} value={z} />)}</datalist>
          </label>
          <label>Trend period
            <select value={period} onChange={(e) => setPeriod(e.target.value)}>
              <option value="daily">Daily</option><option value="weekly">Weekly</option><option value="monthly">Monthly</option>
            </select>
          </label>
          <label>Camera
            <select value={cameraId} onChange={(e) => setCameraId(e.target.value)}>
              <option value="">All cameras</option>
              {(cams.data?.items || []).map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </label>
          <label>Workstation
            <select value={wsId} onChange={(e) => setWsId(e.target.value)}>
              <option value="">All workstations</option>
              {(wss.data?.items || []).map((w) => <option key={w.id} value={w.id}>{w.name}</option>)}
            </select>
          </label>
          <label>Team
            <select value={teamId} onChange={(e) => setTeamId(e.target.value)}>
              <option value="">All teams</option>
              {(teams.data || []).map((t) => <option key={t.id} value={t.id}>{t.name}</option>)}
            </select>
          </label>
        </div>
        <p className="sub">
          Timezone in use: {tz || orgTz}{tz ? ' (override)' : ' (organization default)'}.
          {(cams.error || wss.error || teams.error) && ' Some filter lists could not be loaded.'}
        </p>
        {rangeBad && <div className="banner" role="alert">{rangeBad}</div>}
        {canExport && (
          <div className="toolbar an-export">
            <label className="an-inline">Export
              <select value={report} onChange={(e) => setReport(e.target.value)}>
                {REPORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}
              </select>
            </label>
            <button disabled={exSt.busy || !!rangeBad} onClick={() => doExport('csv')}>{exSt.busy ? 'Exporting…' : 'Download CSV'}</button>
            <button disabled={exSt.busy || !!rangeBad} onClick={() => doExport('pdf')}>{exSt.busy ? 'Exporting…' : 'Download PDF'}</button>
          </div>)}
        <ActionStatus st={exSt} clear={clearEx} />
      </section>

      {main.loading && <Loading text="Loading analytics…" />}
      <ErrorBox error={main.error} onRetry={main.reload} />

      {noSeats && (
        <Empty>No seats are being monitored for these filters. Add seats to a workstation in Seat monitoring to see analytics.</Empty>)}

      {sum && !noSeats && (
        <>
          <div className="stats">
            <Stat label="Utilization" value={pct(sum.utilization_pct) ?? 'No data'} hint={`${sum.from} to ${sum.to}`} />
            <Stat label="Occupied" value={hours(sum.occupied_seconds)} />
            <Stat label="Empty" value={hours(sum.empty_seconds)} />
            <Stat label="Unknown" value={hours(sum.unknown_seconds)} />
            <Stat label="Vacancy events" value={sum.vacancy_events} />
            <Stat label="Avg vacancy" value={fmtDuration(sum.avg_vacancy_seconds)} />
            <Stat label="Longest vacancy" value={fmtDuration(sum.longest_vacancy_seconds)} />
            <Stat label="Seats monitored" value={sum.seats_monitored} />
            <Stat label="Cameras online" value={`${sum.cameras_online} / ${sum.cameras_total}`} />
          </div>

          <section className="panel" aria-label="Utilization trend">
            <h3>Utilization trend ({period})</h3>
            {series.loading && <Loading />}
            <ErrorBox error={series.error} onRetry={series.reload} />
            {series.data && (series.data.items.length === 0
              ? <Empty>No periods in this range.</Empty>
              : (
                <>
                  <TrendChart items={series.data.items} period={period} />
                  <p className="sub">Hatched columns mean no data was recorded for that period (not 0%).</p>
                  <details>
                    <summary>View chart data as a table</summary>
                    <div className="table-wrap">
                      <table className="tbl">
                        <caption className="an-sr">Utilization per period</caption>
                        <thead><tr><th scope="col">Period</th><th scope="col">Utilization</th><th scope="col">Occupied</th><th scope="col">Empty</th><th scope="col">Unknown</th></tr></thead>
                        <tbody>
                          {series.data.items.map((i) => (
                            <tr key={i.bucket}><td>{i.bucket}</td><td>{pct(i.utilization_pct) ?? 'No data'}</td>
                              <td>{hours(i.occupied_seconds)}</td><td>{hours(i.empty_seconds)}</td><td>{hours(i.unknown_seconds)}</td></tr>))}
                        </tbody>
                      </table>
                    </div>
                  </details>
                </>))}
          </section>

          <section className="panel" aria-label="Seats">
            <h3>Seats</h3>
            <SortTable caption="Utilization per seat" rows={main.data.seats} columns={SEAT_COLS} empty="No seat data." />
          </section>
          <section className="panel" aria-label="Workstations">
            <h3>Workstations</h3>
            <SortTable caption="Utilization per workstation" rows={main.data.workstations} columns={WS_COLS} empty="No workstation data." />
          </section>
          <section className="panel" aria-label="Cameras">
            <h3>Cameras</h3>
            <SortTable caption="Utilization per camera" rows={main.data.cameras} columns={CAM_COLS} empty="No camera data." />
          </section>
        </>)}
    </div>)
}
