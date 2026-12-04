import { Empty, ErrorBox, Loading, Stat, useAsync } from '../../components/ui.jsx'
import { listCameras, occupancyLive } from '../../lib/saasApi.js'
import { analyticsSummary, currentOrg, hasPerm, listEmployees, listNotifications, listUsers, relTime, unreadCount } from '../../lib/api/notify.js'
import '../notifications/notify.css'

const go = (route) => { window.location.hash = `/${route}` }

// One independently loading/failing tile group. `render` receives the loaded data.
function Section({ title, load, render, deps = [] }) {
  const { data, error, loading, reload } = useAsync(load, deps)
  return (
    <section className="panel" aria-label={title}>
      <h3>{title}</h3>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && render(data)}
    </section>)
}

const pct = (v) => (v == null ? '—' : `${Math.round(v * 10) / 10}%`)

export default function DashboardPage({ user, permissions }) {
  const has = (p) => hasPerm(user, permissions, p)
  const sections = []

  if (has('cameras.read')) sections.push(
    <Section key="cams" title="Cameras" load={listCameras} render={(d) => (
      <div className="stats">
        <Stat label="Cameras" value={d.total} />
        <Stat label="Online" value={d.items.filter((c) => c.status === 'online').length} hint={d.total > d.items.length ? 'of first 200' : undefined} />
        <Stat label="Offline / other" value={d.items.filter((c) => c.status !== 'online').length} />
      </div>)} />)

  if (has('occupancy.read')) sections.push(
    <Section key="occ" title="Seat occupancy (live)" load={occupancyLive} render={(d) => {
      const n = (s) => d.seats.filter((x) => x.status === s).length
      return (<>
        {!d.engine_running && <p className="sub">The occupancy engine is not running; live data may be unavailable.</p>}
        {d.seats.length === 0 ? <Empty>No monitored seats</Empty> : (
          <div className="stats">
            <Stat label="Occupied" value={n('occupied')} />
            <Stat label="Empty" value={n('empty')} />
            <Stat label="Unknown" value={n('unknown')} />
            <Stat label="Open vacancies" value={d.seats.filter((x) => x.open_event_id).length} />
          </div>)}
      </>)
    }} />)

  sections.push(
    <Section key="unread" title="Notifications" load={async () => ({ count: await unreadCount(), latest: await listNotifications({ limit: 5 }) })}
      render={(d) => (<>
        <div className="stats"><Stat label="Unread notifications" value={d.count.unread} /></div>
        {d.latest.items.length === 0 ? <Empty>No notifications</Empty> : d.latest.items.map((n) => (
          <div className={`row ${n.is_read ? '' : 'notif-unread'}`} key={n.id}>
            <span>{n.subject || n.body}</span><span className="nt-small">{relTime(n.created_at)}</span>
          </div>))}
        <div className="nt-links"><button onClick={() => go('notifications')}>Open notifications</button></div>
      </>)} />)

  if (has('employees.read')) sections.push(
    <Section key="emp" title="People" load={() => listEmployees({ limit: 1 })} render={(d) => (
      <div className="stats"><Stat label="Employees" value={d.total} /></div>)} />)

  if (has('org.read')) sections.push(
    <Section key="plan" title="Plan usage" load={async () => {
      const org = await currentOrg()
      const [cams, users] = await Promise.allSettled([
        has('cameras.read') ? listCameras() : Promise.reject(new Error('n/a')),
        has('users.read') ? listUsers({ limit: 1 }) : Promise.reject(new Error('n/a'))])
      return { org, cameras: cams.status === 'fulfilled' ? cams.value.total : null, users: users.status === 'fulfilled' ? users.value.total : null }
    }} render={(d) => (
      <div className="stats">
        <Stat label="Camera limit" value={d.cameras != null ? `${d.cameras} / ${d.org.max_cameras}` : d.org.max_cameras} />
        <Stat label="User limit" value={d.users != null ? `${d.users} / ${d.org.max_users}` : d.org.max_users} />
        <Stat label="Organization" value={d.org.name} hint={d.org.is_active ? undefined : 'inactive'} />
      </div>)} />)

  if (has('analytics.read')) sections.push(
    <Section key="an" title="Utilization (last 7 days)" load={analyticsSummary} render={(d) => (
      <>
        <div className="stats">
          <Stat label="Seat utilization" value={pct(d.utilization_pct)} hint={`${d.from} to ${d.to}`} />
          <Stat label="Seats monitored" value={d.seats_monitored} />
        </div>
        <div className="nt-links"><button onClick={() => go('analytics')}>Open analytics</button></div>
      </>)} />)

  const links = [['cameras', 'cameras.read'], ['analytics', 'analytics.read'], ['alerts', 'notifications.manage'],
    ['organization', 'org.read'], ['people', 'employees.read'], ['audit', 'audit.read']].filter(([, p]) => has(p))

  return (
    <div>
      <h1 className="page-title">Dashboard</h1>
      {user?.full_name && <p className="sub">Welcome, {user.full_name}.</p>}
      {sections.length === 0 && <Empty>Nothing to show yet. Your role has no dashboard sections.</Empty>}
      {sections}
      {links.length > 0 && (
        <section className="panel" aria-label="Quick links">
          <h3>Quick links</h3>
          <div className="nt-links">{links.map(([r]) => <button key={r} onClick={() => go(r)}>{r[0].toUpperCase() + r.slice(1)}</button>)}</div>
        </section>)}
    </div>)
}
