import { useMemo, useState } from 'react'
import { useAsync } from '../../components/ui.jsx'
import { BarList, Card, Donut, EmptyState, ErrorState, Icon, KpiCard, KpiGrid, PageHeader, Progress, Segmented, SkeletonBlock, StatusDot, TrendChart } from '../../components/kit.jsx'
import { listCameras, occupancyLive } from '../../lib/saasApi.js'
import { analyticsCameras, analyticsSummary, analyticsTimeseries } from '../../lib/api/analytics.js'
import { hasPerm, listEmployees, listNotifications, listUsers, relTime, unreadCount } from '../../lib/api/notify.js'
import { getSubscription, listAudit } from '../../lib/api/org.js'
import './dashboard.css'

const go = (route) => { window.location.hash = `/${route}` }
const pad = (n) => String(n).padStart(2, '0')
const iso = (d) => `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`
const shift = (n) => { const d = new Date(); d.setDate(d.getDate() - n); return d }
const pct = (v) => (v == null ? null : Math.round(v * 10) / 10)
const hrs = (s) => (s == null ? '—' : `${(s / 3600).toFixed(1)} h`)
const CAM_TONE = { online: 'green', offline: 'red' }

// One independently loading/failing block: skeleton -> content | error with retry. `load` re-runs when deps change.
function Block({ title, subtitle, icon, actions, load, deps = [], render, rows = 4, className }) {
  const { data, error, loading, reload } = useAsync(load, deps)
  return (
    <Card title={title} subtitle={subtitle} icon={icon} className={className} actions={actions && actions(reload)}>
      {error ? <ErrorState error={error} onRetry={reload} />
        : loading && !data ? <SkeletonBlock rows={rows} label={`Loading ${title}`} /> : data && render(data)}
    </Card>)
}

export default function DashboardPage({ user, permissions }) {
  const has = (p) => hasPerm(user, permissions, p)
  const [days, setDays] = useState(7)
  const range = useMemo(() => ({ from: iso(shift(days - 1)), to: iso(new Date()), pFrom: iso(shift(days * 2 - 1)), pTo: iso(shift(days)) }), [days])
  const ana = has('analytics.read'), cams = has('cameras.read'), occ = has('occupancy.read')

  // shared data for the KPI row (each failure only affects its own tiles)
  const camsQ = useAsync(() => (cams ? listCameras() : Promise.resolve(null)), [cams])
  const liveQ = useAsync(() => (occ ? occupancyLive() : Promise.resolve(null)), [occ])
  const sumQ = useAsync(() => (ana ? analyticsSummary({ from: range.from, to: range.to }) : Promise.resolve(null)), [ana, range.from, range.to])
  const prevQ = useAsync(() => (ana ? analyticsSummary({ from: range.pFrom, to: range.pTo }) : Promise.resolve(null)), [ana, range.pFrom, range.pTo])
  const sparkQ = useAsync(() => (ana ? analyticsTimeseries({ from: range.from, to: range.to, period: 'daily' }) : Promise.resolve(null)), [ana, range.from, range.to])
  const unreadQ = useAsync(() => unreadCount(), [])
  const empQ = useAsync(() => (has('employees.read') ? listEmployees({ limit: 1 }) : Promise.resolve(null)), [])

  const items = camsQ.data?.items || []
  const online = camsQ.data ? items.filter((c) => c.status === 'online').length : null
  const total = camsQ.data ? camsQ.data.total : null
  const seats = liveQ.data?.seats || []
  const live = (s) => seats.filter((x) => x.status === s).length
  const engineOff = liveQ.data && liveQ.data.engine_running === false
  const occupiedNow = liveQ.data && !engineOff && seats.length ? live('occupied') : null
  const sum = sumQ.data, prev = prevQ.data
  const util = sum ? pct(sum.utilization_pct) : null
  const delta = util != null && prev && prev.utilization_pct != null ? Math.round((util - prev.utilization_pct) * 10) / 10 : null
  const spark = (sparkQ.data?.items || []).map((i) => i.utilization_pct)

  const refreshAll = () => { camsQ.reload(); liveQ.reload(); sumQ.reload(); prevQ.reload(); sparkQ.reload(); unreadQ.reload(); empQ.reload() }
  const nothing = !cams && !occ && !ana

  return (
    <div className="dash">
      <PageHeader icon="dashboard" title="Dashboard" crumbs={['Overview']}
        subtitle={`Welcome back${user?.user?.full_name ? `, ${user.user.full_name}` : ''}. Live status of your cameras, seats and people.`}
        actions={<>
          {ana && <Segmented label="Date range" value={days} onChange={setDays} options={[[7, '7 days'], [14, '14 days'], [30, '30 days'], [90, '90 days']]} />}
          <button onClick={refreshAll} aria-label="Refresh dashboard"><Icon name="refresh" size={15} /> Refresh</button>
        </>} />

      {nothing && <EmptyState icon="shield" title="Nothing to show yet">Your role has no dashboard sections.</EmptyState>}

      <KpiGrid>
        {cams && <KpiCard icon="camera" label="Cameras" tone="blue" value={total} loading={camsQ.loading && !camsQ.data} hint={total != null ? 'registered in your organization' : undefined} onClick={() => go('cameras')} />}
        {cams && <KpiCard icon="play" label="Online" tone="green" value={online} loading={camsQ.loading && !camsQ.data}
          hint={total ? `${Math.round((online / total) * 100)}% of cameras` : total === 0 ? 'no cameras yet' : undefined} />}
        {cams && <KpiCard icon="pause" label="Offline / other" tone={total && total - online > 0 ? 'red' : 'muted'} value={total != null ? total - online : null} loading={camsQ.loading && !camsQ.data}
          hint={total && total - online > 0 ? 'needs attention' : total ? 'all cameras online' : undefined} />}
        {occ && <KpiCard icon="seat" label="Monitored seats" tone="violet" value={liveQ.data ? seats.length : null} loading={liveQ.loading && !liveQ.data}
          hint={engineOff ? 'occupancy engine not running' : seats.length === 0 && liveQ.data ? 'draw seat regions to start' : undefined} onClick={() => go('cameras')} />}
        {occ && <KpiCard icon="users" label="Occupied now" tone="green" value={occupiedNow} loading={liveQ.loading && !liveQ.data}
          hint={occupiedNow != null ? `${live('empty')} empty · ${live('unknown')} unknown` : undefined} unavailable={engineOff ? 'Engine offline' : 'No seats monitored'} />}
        {ana && <KpiCard icon="trend" label={`Utilization · ${days} days`} tone="blue" value={util} unit="%" loading={sumQ.loading && !sumQ.data} spark={spark.length > 1 ? spark : undefined}
          hint={delta == null ? (sum && util != null ? 'no earlier period to compare' : undefined) : `${delta >= 0 ? '▲' : '▼'} ${Math.abs(delta)} pts vs previous ${days} days`}
          unavailable="No data in range" onClick={() => go('analytics')} />}
        <KpiCard icon="bell" label="Unread notifications" tone={unreadQ.data?.unread ? 'amber' : 'muted'} value={unreadQ.data ? unreadQ.data.unread : null} loading={unreadQ.loading && !unreadQ.data} onClick={() => go('notifications')} />
        {has('employees.read') && <KpiCard icon="users" label="Employees" tone="cyan" value={empQ.data ? empQ.data.total : null} loading={empQ.loading && !empQ.data} onClick={() => go('people')} />}
      </KpiGrid>

      {(ana || occ) && (
        <div className="layout-2">
          {ana && (
            <Block title="Seat utilization trend" subtitle={`Daily, ${range.from} to ${range.to}`} icon="trend" deps={[range.from, range.to]} rows={6}
              load={() => analyticsTimeseries({ from: range.from, to: range.to, period: 'daily' })}
              actions={() => <button className="link" onClick={() => go('analytics')}>Open analytics <Icon name="chevron" size={12} /></button>}
              render={(d) => d.items.length === 0 ? <EmptyState icon="chart" title="No periods in this range" />
                : <>
                  <TrendChart name="Utilization" data={d.items.map((i) => ({ label: i.bucket.slice(5), value: pct(i.utilization_pct),
                    detail: [`Occupied ${hrs(i.occupied_seconds)}`, `Empty ${hrs(i.empty_seconds)}`, `Unknown ${hrs(i.unknown_seconds)}`] }))} />
                  <p className="dash-note">Hatched columns = no data recorded that day (not 0%).</p>
                </>} />)}
          {occ && (
            <Card title="Live seat status" subtitle="Right now" icon="seat">
              {liveQ.error ? <ErrorState error={liveQ.error} onRetry={liveQ.reload} />
                : liveQ.loading && !liveQ.data ? <SkeletonBlock rows={5} />
                  : engineOff ? <EmptyState icon="alert" title="Occupancy engine is not running">Live seat data is unavailable until the engine starts.</EmptyState>
                    : seats.length === 0 ? <EmptyState icon="seat" title="No monitored seats" action={<button onClick={() => go('cameras')}>Set up seats</button>}>Draw seat regions on a live camera to start monitoring.</EmptyState>
                      : <Donut center={`${occupiedNow}/${seats.length}`} sub="occupied"
                        segments={[{ label: 'Occupied', value: live('occupied'), tone: 'green' }, { label: 'Empty', value: live('empty'), tone: 'red' }, { label: 'Unknown', value: live('unknown'), tone: 'muted' }]} />}
              {liveQ.data && !engineOff && seats.length > 0 && <p className="dash-note">{seats.filter((x) => x.open_event_id).length} open vacancy event(s).</p>}
            </Card>)}
        </div>)}

      <div className="layout-2 dash-row">
        {cams && (
          <Card title="Camera health" subtitle={total != null ? `${online} of ${total} online` : undefined} icon="camera"
            actions={<button className="link" onClick={() => go('cameras')}>Manage <Icon name="chevron" size={12} /></button>}>
            {camsQ.error ? <ErrorState error={camsQ.error} onRetry={camsQ.reload} />
              : camsQ.loading && !camsQ.data ? <SkeletonBlock rows={4} />
                : items.length === 0 ? <EmptyState icon="camera" title="No cameras yet" action={<button onClick={() => go('cameras')}>Add a camera</button>}>Add a camera to start monitoring.</EmptyState>
                  : items.slice(0, 7).map((c) => (
                    <div className="cam-row" key={c.id}>
                      <span className={`kpi-ico tone-${CAM_TONE[c.status] || 'muted'}`}><Icon name="camera" size={16} /></span>
                      <div className="grow"><strong>{c.name}</strong><small>{[c.location_description, c.host, c.protocol?.toUpperCase()].filter(Boolean).join(' · ')}</small></div>
                      <div className="cam-meta"><StatusDot tone={CAM_TONE[c.status] || 'muted'} label={c.status} /><small>{c.last_checked_at ? `checked ${relTime(c.last_checked_at)}` : 'never checked'}</small></div>
                    </div>))}
            {items.length > 7 && <p className="dash-note">Showing 7 of {items.length}. <button className="link" onClick={() => go('cameras')}>View all</button></p>}
          </Card>)}
        <Card title="Recent alerts & notifications" icon="bell" actions={<button className="link" onClick={() => go('notifications')}>Open <Icon name="chevron" size={12} /></button>}>
          <Block2 load={() => listNotifications({ limit: 6 })} render={(d) => d.items.length === 0
            ? <EmptyState icon="bell" title="No notifications">Alerts from your rules will appear here.</EmptyState>
            : <ul className="feed">{d.items.map((n) => (
              <li key={n.id}><span className={`feed-ico ${n.is_read ? 'tone-muted' : 'tone-amber'}`}><Icon name={n.is_read ? 'check' : 'alert'} size={15} /></span>
                <div className="feed-main">{n.subject || n.body}{n.subject && <small>{n.body}</small>}</div><span className="feed-time">{relTime(n.created_at)}</span></li>))}</ul>} />
        </Card>
      </div>

      <div className="layout-3 dash-row">
        {has('org.read') && (
          <Block title="Subscription & usage" icon="card" load={getSubscription}
            actions={() => <button className="link" onClick={() => go('organization')}>Details <Icon name="chevron" size={12} /></button>}
            render={(s) => !s.has_subscription ? <EmptyState icon="card" title="No plan assigned">Limits come from your organization settings. Contact your platform administrator to assign a plan.</EmptyState> : (
              <div className="usage">
                <div className="usage-plan"><strong>{s.plan}</strong><span className={`chip2`}><StatusDot tone={s.status === 'active' ? 'green' : s.status === 'trial' ? 'amber' : 'red'} label={s.status} /></span></div>
                {s.ends_at && <p className="dash-note">{s.days_remaining >= 0 ? `${s.days_remaining} days remaining` : 'Ended'} · {new Date(s.ends_at).toLocaleDateString()}</p>}
                <UsageRow label="Cameras" used={s.usage?.cameras} limit={s.limits?.cameras} />
                <UsageRow label="Users" used={s.usage?.users} limit={s.limits?.users} />
              </div>)} />)}
        {has('employees.read') && (
          <Block title="People" icon="users" load={async () => ({ emp: await listEmployees({ limit: 1 }), users: has('users.read') ? await listUsers({ limit: 1 }) : null })}
            actions={() => <button className="link" onClick={() => go('people')}>Manage <Icon name="chevron" size={12} /></button>}
            render={(d) => (
              <dl className="kv people-kv">
                <dt>Employees</dt><dd><b>{d.emp.total}</b></dd>
                <dt>Platform users</dt><dd><b>{d.users ? d.users.total : 'N/A'}</b></dd>
              </dl>)} />)}
        {has('audit.read') && (
          <Block title="Recent activity" icon="audit" load={() => listAudit({ limit: 6 })}
            actions={() => <button className="link" onClick={() => go('audit')}>Audit log <Icon name="chevron" size={12} /></button>}
            render={(d) => d.items.length === 0 ? <EmptyState icon="audit" title="No activity yet" />
              : <ul className="feed">{d.items.map((a) => (
                <li key={a.id}><span className="feed-ico tone-blue"><Icon name="audit" size={14} /></span>
                  <div className="feed-main"><span className="mono">{a.action}</span><small>{a.detail || a.resource_type || ''}</small></div><span className="feed-time">{relTime(a.created_at)}</span></li>))}</ul>} />)}
      </div>

      {ana && (
        <Block title="Camera utilization" subtitle={`Seat utilization per camera, ${range.from} to ${range.to}`} icon="chart" deps={[range.from, range.to]} rows={3}
          load={() => analyticsCameras({ from: range.from, to: range.to })}
          render={(d) => <BarList empty="No camera analytics yet" rows={d.items.map((c) => ({ label: c.camera, value: pct(c.utilization_pct), sub: `${c.seats} seat(s) · ${c.status || 'status unknown'} · occupied ${hrs(c.occupied_seconds)}` }))} />} />)}
    </div>)
}

// Self-loading content without a card header (used inside an existing Card).
function Block2({ load, render }) {
  const { data, error, loading, reload } = useAsync(load, [])
  return error ? <ErrorState error={error} onRetry={reload} /> : loading && !data ? <SkeletonBlock rows={4} /> : data ? render(data) : null
}

function UsageRow({ label, used, limit }) {
  return (
    <div className="usage-row">
      <div className="usage-top"><span>{label}</span><b>{used ?? 'N/A'} / {limit ?? '—'}</b></div>
      <Progress value={used} max={limit} label={`${label} usage`} />
    </div>)
}
