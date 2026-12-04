import { useEffect, useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Pager, fmtDate, useAction, useAsync } from '../../components/ui.jsx'
import { deliveryStatus, hasPerm, getPreferences, listNotifications, markAllRead, markRead, relTime, savePreferences, sendTestEmail, unreadCount } from '../../lib/api/notify.js'
import { Card, EmptyState, ErrorState, Icon, KpiCard, KpiGrid, PageHeader, Segmented, SkeletonBlock, StatusDot } from '../../components/kit.jsx'
import './notify.css'

const LIMIT = 20

const dayKey = (v) => { const d = new Date(v), t = new Date(); const y = new Date(); y.setDate(t.getDate() - 1)
  return d.toDateString() === t.toDateString() ? 'Today' : d.toDateString() === y.toDateString() ? 'Yesterday' : 'Earlier' }

function Inbox({ onChanged }) {
  const [filter, setFilter] = useState('all')
  const [offset, setOffset] = useState(0)
  const { data, error, loading, reload } = useAsync(() => listNotifications({ limit: LIMIT, offset, unread: filter === 'unread' ? 'true' : '' }), [offset, filter])
  const [run, st, clear] = useAction()
  const after = () => { reload(); onChanged?.() }
  const groups = {}
  for (const n of data?.items || []) (groups[dayKey(n.created_at)] ||= []).push(n)
  return (
    <>
      <PageActions>
        <Segmented label="Filter" value={filter} onChange={(v) => { setOffset(0); setFilter(v) }} options={[['all', 'All'], ['unread', 'Unread']]} />
        <button disabled={st.busy} onClick={async () => { if (await run(markAllRead, 'All notifications marked as read')) after() }}><Icon name="check" size={15} /> Mark all read</button>
        <button onClick={reload} disabled={loading} aria-label="Refresh"><Icon name="refresh" size={15} /> Refresh</button>
      </PageActions>
      <ActionStatus st={st} clear={clear} />
      <Card title="Inbox" subtitle={data ? `${data.total} notification(s)${filter === 'unread' ? ' unread' : ''}` : undefined} icon="bell" label="Inbox">
        {error ? <ErrorState error={error} onRetry={reload} />
          : loading && !data ? <SkeletonBlock rows={5} label="Loading notifications" />
            : data && (data.items.length === 0
              ? <EmptyState icon="bell" title={filter === 'unread' ? 'No unread notifications' : 'No notifications yet'}>{filter === 'unread' ? 'You are all caught up.' : 'Alerts from your alert rules (empty seats, camera offline) will appear here.'}</EmptyState>
              : (
                <>
                  {['Today', 'Yesterday', 'Earlier'].filter((g) => groups[g]).map((g) => (
                    <div key={g} className="nt-group">
                      <h3 className="nt-day">{g}</h3>
                      <ul className="feed nt-feed">
                        {groups[g].map((n) => (
                          <li key={n.id} className={n.is_read ? '' : 'nt-unreadrow'}>
                            <span className={`feed-ico ${n.is_read ? 'tone-muted' : 'tone-amber'}`}><Icon name={n.is_read ? 'check' : 'alert'} size={15} /></span>
                            <div className="feed-main">
                              <strong>{n.subject || n.body}</strong>
                              {n.subject && <small className="nt-body">{n.body}</small>}
                              <small title={fmtDate(n.created_at)}>{relTime(n.created_at)} · {fmtDate(n.created_at)}</small>
                            </div>
                            {n.is_read ? <Badge>Read</Badge>
                              : <button disabled={st.busy} onClick={async () => { if (await run(() => markRead(n.id), 'Marked as read')) after() }}>Mark read</button>}
                          </li>))}
                      </ul>
                    </div>))}
                  <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
                </>))}
      </Card>
    </>)
}

function Delivery() {
  const { data, error, loading, reload } = useAsync(deliveryStatus, [])
  const [run, st, clear] = useAction()
  const test = async () => {
    const r = await run(sendTestEmail, 'Test e-mail queued. It is sent to your own address shortly.')
    if (r) setTimeout(reload, 1500)
  }
  return (
    <Card title="E-mail delivery" icon="mail" label="E-mail delivery">
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && (<>
        <p>SMTP: {data.smtp_configured ? <Badge kind="good">Configured</Badge> : <Badge kind="bad">Not configured</Badge>}
          {' '}Pending <b>{data.email.pending}</b> · Sent <b>{data.email.sent}</b> · Failed <b>{data.email.failed}</b></p>
        {!data.smtp_configured && <p className="sub">The server administrator must configure SMTP before any e-mail can be sent.</p>}
        {data.recent_failures.length > 0 && (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>When</th><th>Subject</th><th>Attempts</th><th>Error</th></tr></thead>
            <tbody>{data.recent_failures.map((f) => (
              <tr key={f.id}><td>{fmtDate(f.created_at)}</td><td>{f.subject}</td><td>{f.attempts}</td><td>{f.error}</td></tr>))}</tbody>
          </table></div>)}
      </>)}
      <div className="toolbar" style={{ marginTop: 10 }}>
        <button disabled={st.busy} onClick={test}>{st.busy ? 'Sending…' : 'Send test e-mail to me'}</button>
        <button onClick={reload} disabled={loading}>Refresh status</button>
      </div>
      <ActionStatus st={st} clear={clear} />
    </Card>)
}

function Preferences({ manage }) {
  const { data, error, loading, reload } = useAsync(getPreferences, [])
  const [draft, setDraft] = useState(null)
  const [run, st, clear] = useAction()
  useEffect(() => { if (data) setDraft(data.map((p) => ({ ...p }))) }, [data])
  const set = (et, k, v) => setDraft((d) => d.map((p) => (p.event_type === et ? { ...p, [k]: v } : p)))
  const save = async () => {
    const r = await run(() => savePreferences(draft.map(({ event_type, in_app, email }) => ({ event_type, in_app, email }))), 'Preferences saved')
    if (r) reload()
  }
  return (<>
    <Card title="Notification preferences" icon="bell" label="Preferences">
      <p className="sub">Choose how you want to be notified for each event. E-mail is opt-in (off unless you enable it) and is only delivered
        if the server has SMTP configured.</p>
      <ErrorBox error={error} onRetry={reload} />
      {loading && !draft ? <Loading /> : draft && (draft.length === 0 ? <Empty>No event types available</Empty> : (<>
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Event</th><th>In-app</th><th>E-mail</th></tr></thead>
          <tbody>{draft.map((p) => (
            <tr key={p.event_type}>
              <td><div>{p.description}</div><div className="nt-small nt-code">{p.event_type}{p.is_default ? ' (default)' : ''}</div></td>
              <td><input type="checkbox" aria-label={`In-app for ${p.event_type}`} checked={p.in_app} onChange={(e) => set(p.event_type, 'in_app', e.target.checked)} /></td>
              <td><input type="checkbox" aria-label={`E-mail for ${p.event_type}`} checked={p.email} onChange={(e) => set(p.event_type, 'email', e.target.checked)} /></td>
            </tr>))}</tbody>
        </table></div>
        <div className="toolbar" style={{ marginTop: 10 }}><button disabled={st.busy} onClick={save}>{st.busy ? 'Saving…' : 'Save preferences'}</button></div>
      </>))}
      <ActionStatus st={st} clear={clear} />
    </Card>
    {manage && <Delivery />}
  </>)
}

function PageActions({ children }) { return <div className="nt-actions">{children}</div> }

export default function NotificationsPage({ user, permissions }) {
  const [tab, setTab] = useState('inbox')
  const manage = hasPerm(user, permissions, 'notifications.manage')
  const unread = useAsync(unreadCount, [])
  return (
    <div className="notifs">
      <PageHeader icon="bell" title="Notifications" crumbs={['Alerts']} subtitle="Alerts and events for your organization, and how you want to receive them."
        actions={<Segmented tabs label="Section" value={tab} onChange={setTab} options={[['inbox', 'Inbox'], ['prefs', 'Preferences']]} />} />
      <KpiGrid>
        <KpiCard icon="bell" tone={unread.data?.unread ? 'amber' : 'muted'} label="Unread" value={unread.data ? unread.data.unread : null} loading={unread.loading && !unread.data} hint={unread.data?.unread ? 'need your attention' : 'all caught up'} />
      </KpiGrid>
      {tab === 'inbox' ? <Inbox onChanged={unread.reload} /> : <Preferences manage={manage} />}
    </div>)
}
