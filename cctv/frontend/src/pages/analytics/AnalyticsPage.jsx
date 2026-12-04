import { useMemo, useState } from 'react'
import { ActionStatus, Badge, Empty, useAction, useAsync, can, fmtDuration } from '../../components/ui.jsx'
import { BarList, Card, Donut, EmptyState, ErrorState, Icon, KpiCard, KpiGrid, PageHeader, Segmented, SkeletonBlock, StackBar, TrendChart } from '../../components/kit.jsx'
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
  const [chartMode, setChartMode] = useState('area')
  const [cameraId, setCameraId] = useState('')
  const [wsId, setWsId] = useState('')
  const [teamId, setTeamId] = useState('')
  const [report, setReport] = useState('seats')
  const [showFilters, setShowFilters] = useState(false)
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

  const range = (() => {
    const a = new Date(from), b = new Date(to)
    const span = Math.round((b - a) / 86400000) + 1
    return span === 7 ? 7 : span === 30 ? 30 : to === iso(new Date()) && from === iso(new Date(new Date().getFullYear(), new Date().getMonth(), 1)) ? 'month' : null
  })()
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
  const activeFilters = [cameraId, wsId, teamId, tz].filter(Boolean).length
  const periodLabel = { daily: 'day', weekly: 'week', monthly: 'month' }[period]

  const topSeats = useMemo(() => (main.data?.seats || []).filter((s) => s.utilization_pct != null)
    .sort((a, b) => b.utilization_pct - a.utilization_pct).map((s) => ({ label: `${s.workstation} · ${s.seat}`, value: s.utilization_pct,
      sub: `occupied ${hours(s.occupied_seconds)} · ${s.vacancy_events} vacancy event(s)` })), [main.data])
  const noDataSeats = (main.data?.seats || []).filter((s) => s.utilization_pct == null).length

  return (
    <div className="analytics">
      <PageHeader icon="chart" title="Analytics" crumbs={['Insights']}
        subtitle={`Seat utilization, occupancy and vacancy insights. Timezone: ${tz || orgTz}${tz ? ' (override)' : ' (organization default)'}.`}
        actions={canExport && (<>
          <label className="an-inline">Export<select value={report} onChange={(e) => setReport(e.target.value)} aria-label="Report to export">
            {REPORTS.map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <button disabled={exSt.busy || !!rangeBad} onClick={() => doExport('csv')}><Icon name="download" size={15} /> {exSt.busy ? 'Exporting…' : 'CSV'}</button>
          <button disabled={exSt.busy || !!rangeBad} onClick={() => doExport('pdf')}><Icon name="download" size={15} /> {exSt.busy ? 'Exporting…' : 'PDF'}</button>
        </>)} />
      <ActionStatus st={exSt} clear={clearEx} />

      <Card label="Report controls" className="an-controls">
        <div className="an-bar-row">
          <Segmented label="Quick range" value={range} onChange={preset} options={[[7, 'Last 7 days'], [30, 'Last 30 days'], ['month', 'This month']]} />
          <div className="an-dates">
            <label>From<input type="date" value={from} max={to || undefined} onChange={(e) => setFrom(e.target.value)} /></label>
            <label>To<input type="date" value={to} min={from || undefined} onChange={(e) => setTo(e.target.value)} /></label>
          </div>
          <button onClick={() => setShowFilters(!showFilters)} aria-expanded={showFilters}><Icon name="filter" size={15} /> Filters{activeFilters ? ` (${activeFilters})` : ''}</button>
        </div>
        {showFilters && (
          <div className="fields an-filters">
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
            <label>Timezone
              <input list="an-zones" value={tzOver} placeholder={`Organization default: ${orgTz}`} onChange={(e) => setTzOver(e.target.value)} />
              <datalist id="an-zones">{zones.map((z) => <option key={z} value={z} />)}</datalist>
            </label>
            {activeFilters > 0 && <button onClick={() => { setCameraId(''); setWsId(''); setTeamId(''); setTzOver('') }}>Clear filters</button>}
            {(cams.error || wss.error || teams.error) && <p className="sub">Some filter lists could not be loaded.</p>}
          </div>)}
        {rangeBad && <div className="banner" role="alert">{rangeBad}</div>}
      </Card>

      {main.loading && !main.data && <KpiGrid>{[0, 1, 2, 3].map((i) => <KpiCard key={i} icon="chart" label="Loading" loading />)}</KpiGrid>}
      {main.error && <ErrorState error={main.error} onRetry={main.reload} title="Could not load analytics" />}

      {noSeats && (
        <EmptyState icon="seat" title="No monitored seats for these filters">Add seats to a workstation (Cameras &amp; occupancy → Edit seat regions) to see analytics. Clear the filters if you expected data.</EmptyState>)}

      {sum && !noSeats && (
        <>
          <KpiGrid>
            <KpiCard icon="trend" tone="blue" label="Utilization" value={sum.utilization_pct == null ? null : Math.round(sum.utilization_pct * 10) / 10} unit="%" hint={`${sum.from} to ${sum.to}`} unavailable="No data in range" />
            <KpiCard icon="users" tone="green" label="Occupied time" value={sum.occupied_seconds == null ? null : hours(sum.occupied_seconds)} hint="seats in use" />
            <KpiCard icon="seat" tone="red" label="Vacancy events" value={sum.vacancy_events} hint={`avg ${fmtDuration(sum.avg_vacancy_seconds)} · longest ${fmtDuration(sum.longest_vacancy_seconds)}`} />
            <KpiCard icon="grid" tone="violet" label="Seats monitored" value={sum.seats_monitored} />
            <KpiCard icon="camera" tone={sum.cameras_online === sum.cameras_total ? 'green' : 'amber'} label="Cameras online" value={`${sum.cameras_online} / ${sum.cameras_total}`} />
          </KpiGrid>

          <Card title="Utilization trend" subtitle={`Per ${periodLabel}. Hover or tap a point for details.`} icon="trend" label="Utilization trend"
            actions={<>
              <Segmented label="Trend period" value={period} onChange={setPeriod} options={[['daily', 'Daily'], ['weekly', 'Weekly'], ['monthly', 'Monthly']]} />
              <Segmented label="Chart type" value={chartMode} onChange={setChartMode} options={[['area', 'Line'], ['bar', 'Bars']]} />
            </>}>
            {series.error ? <ErrorState error={series.error} onRetry={series.reload} />
              : series.loading && !series.data ? <SkeletonBlock rows={6} />
                : series.data && (series.data.items.length === 0
                  ? <EmptyState icon="chart" title="No periods in this range" />
                  : (
                    <>
                      <TrendChart mode={chartMode} name="Utilization" height={280} data={series.data.items.map((i) => ({ label: i.bucket, value: i.utilization_pct == null ? null : Math.round(i.utilization_pct * 10) / 10,
                        detail: [`Occupied ${hours(i.occupied_seconds)}`, `Empty ${hours(i.empty_seconds)}`, `Unknown ${hours(i.unknown_seconds)}`] }))} />
                      <p className="sub">Hatched = no data was recorded for that period (not 0%).</p>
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
          </Card>

          <div className="layout-2 an-split">
            <Card title="Where the time went" subtitle="Occupied vs empty vs unknown" icon="clock">
              <StackBar parts={[
                { label: 'Occupied', value: sum.occupied_seconds, tone: 'green', fmt: hours },
                { label: 'Empty', value: sum.empty_seconds, tone: 'red', fmt: hours },
                { label: 'Unknown', value: sum.unknown_seconds, tone: 'muted', fmt: hours }]} />
              <p className="sub">Unknown = camera offline, stale or uncertain frames. It is never counted as empty.</p>
            </Card>
            <Card title="Camera status" icon="camera">
              <Donut center={`${sum.cameras_online}/${sum.cameras_total}`} sub="online"
                segments={[{ label: 'Online', value: sum.cameras_online, tone: 'green' }, { label: 'Offline / other', value: Math.max(0, sum.cameras_total - sum.cameras_online), tone: 'red' }]} />
            </Card>
          </div>

          <div className="layout-2 an-split">
            <Card title="Most used seats" subtitle="Ranked by utilization" icon="seat">
              <BarList rows={topSeats.slice(0, 8)} empty="No seat has data in this range" tone="blue" />
              {noDataSeats > 0 && <p className="sub">{noDataSeats} seat(s) have no data in this range and are not ranked.</p>}
            </Card>
            <Card title="Camera utilization" icon="camera">
              <BarList empty="No camera data" rows={main.data.cameras.map((c) => ({ label: c.camera, value: c.utilization_pct, sub: `${c.seats} seat(s) · ${c.status || 'status unknown'}` }))} tone="violet" />
            </Card>
          </div>

          <Card title="Seats" subtitle="Click a column to sort" icon="seat" label="Seats">
            <SortTable caption="Utilization per seat" rows={main.data.seats} columns={SEAT_COLS} empty="No seat data." />
          </Card>
          <Card title="Workstations" icon="grid" label="Workstations">
            <SortTable caption="Utilization per workstation" rows={main.data.workstations} columns={WS_COLS} empty="No workstation data." />
          </Card>
          <Card title="Cameras" icon="camera" label="Cameras">
            <SortTable caption="Utilization per camera" rows={main.data.cameras} columns={CAM_COLS} empty="No camera data." />
          </Card>
        </>)}
    </div>)
}
