import { useEffect, useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Pager, fmtDate, useAction, useAsync } from '../../components/ui.jsx'
import { deliveryStatus, hasPerm, getPreferences, listNotifications, markAllRead, markRead, relTime, savePreferences, sendTestEmail } from '../../lib/api/notify.js'
import './notify.css'

const LIMIT = 20

function Inbox() {
  const [unreadOnly, setUnreadOnly] = useState(false)
  const [offset, setOffset] = useState(0)
  const { data, error, loading, reload } = useAsync(() => listNotifications({ limit: LIMIT, offset, unread: unreadOnly ? 'true' : '' }), [offset, unreadOnly])
  const [run, st, clear] = useAction()

  return (
    <section className="panel" aria-label="Inbox">
      <div className="toolbar">
        <label className="check"><input type="checkbox" checked={unreadOnly} onChange={(e) => { setOffset(0); setUnreadOnly(e.target.checked) }} /> Unread only</label>
        <button style={{ marginLeft: 'auto' }} disabled={st.busy}
          onClick={async () => { if (await run(markAllRead, 'All notifications marked as read')) reload() }}>Mark all read</button>
        <button onClick={reload} disabled={loading}>Refresh</button>
      </div>
      <ActionStatus st={st} clear={clear} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && (data.items.length === 0 ? <Empty>{unreadOnly ? 'No unread notifications' : 'No notifications'}</Empty> : (
        <div>
          {data.items.map((n) => (
            <div key={n.id} className="notif-item">
              <div className={`notif-body ${n.is_read ? '' : 'notif-unread'}`}>
                <div>{n.subject || n.body}</div>
                {n.subject && <div className="sub">{n.body}</div>}
                <div className="nt-small" title={fmtDate(n.created_at)}>{relTime(n.created_at)} · {fmtDate(n.created_at)}</div>
              </div>
              {n.is_read ? <Badge>Read</Badge>
                : <button disabled={st.busy} onClick={async () => { if (await run(() => markRead(n.id), 'Marked as read')) reload() }}>Mark read</button>}
            </div>))}
          <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />
        </div>))}
    </section>)
}

function Delivery() {
  const { data, error, loading, reload } = useAsync(deliveryStatus, [])
  const [run, st, clear] = useAction()
  const test = async () => {
    const r = await run(sendTestEmail, 'Test e-mail queued. It is sent to your own address shortly.')
    if (r) setTimeout(reload, 1500)
  }
  return (
    <section className="panel" aria-label="E-mail delivery">
      <h3>E-mail delivery</h3>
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
    </section>)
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
    <section className="panel" aria-label="Preferences">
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
    </section>
    {manage && <Delivery />}
  </>)
}

export default function NotificationsPage({ user, permissions }) {
  const [tab, setTab] = useState('inbox')
  const manage = hasPerm(user, permissions, 'notifications.manage')
  return (
    <div>
      <h1 className="page-title">Notifications</h1>
      <div className="nt-tabs" role="tablist">
        {[['inbox', 'Inbox'], ['prefs', 'Preferences']].map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{l}</button>))}
      </div>
      {tab === 'inbox' ? <Inbox /> : <Preferences manage={manage} />}
    </div>)
}
