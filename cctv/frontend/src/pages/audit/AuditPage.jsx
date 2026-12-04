import { useState } from 'react'
import { Empty, ErrorBox, Loading, Pager, fmtDate, useAsync } from '../../components/ui.jsx'
import { listAudit, listUsers } from '../../lib/api/org.js'
import '../organization/pages.css'

const LIMIT = 50

export default function AuditPage({ user, permissions }) {
  const perms = permissions || user?.permissions || []
  const [action, setAction] = useState('')
  const [applied, setApplied] = useState('')
  const [offset, setOffset] = useState(0)
  const allowed = perms.includes('audit.read')
  const { data, error, loading, reload } = useAsync(() => (allowed ? listAudit({ action: applied, limit: LIMIT, offset }) : Promise.resolve(null)), [applied, offset, allowed])
  // Resolve user ids to names when the viewer may list users (best effort; falls back to a short id).
  const users = useAsync(() => (perms.includes('users.read') ? listUsers({ limit: 200 }) : Promise.resolve(null)), [])
  if (!allowed) return <section className="panel"><Empty>You need the audit.read permission to view the audit log.</Empty></section>
  const names = Object.fromEntries((users.data?.items || []).map((u) => [u.id, u.full_name]))
  const who = (id) => (id ? names[id] || `${id.slice(0, 8)}…` : 'system')
  const apply = (e) => { e.preventDefault(); setOffset(0); setApplied(action.trim()) }
  return (
    <section className="panel" aria-label="Audit log">
      <h1 className="page-title">Audit log</h1>
      <form className="toolbar" onSubmit={apply} role="search">
        <input aria-label="Filter by action" placeholder="Action, e.g. user.create" value={action} onChange={(e) => setAction(e.target.value)} maxLength={100} />
        <button type="submit">Filter</button>
        {applied && <button type="button" onClick={() => { setAction(''); setApplied(''); setOffset(0) }}>Clear</button>}
        <button type="button" style={{ marginLeft: 'auto' }} onClick={reload} disabled={loading}>Refresh</button>
      </form>
      {loading && !data ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} />
        : !data?.items.length ? <Empty>No audit entries{applied ? ` for action "${applied}"` : ''}.</Empty> : (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Resource</th><th>Detail</th></tr></thead>
            <tbody>{data.items.map((l) => (
              <tr key={l.id}><td>{fmtDate(l.created_at)}</td><td>{who(l.user_id)}</td><td>{l.action}</td>
                <td>{l.resource_type ? `${l.resource_type}${l.resource_id ? ` ${String(l.resource_id).slice(0, 8)}` : ''}` : '—'}</td>
                <td>{l.detail || '—'}</td></tr>))}</tbody></table></div>)}
      {data && <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
    </section>)
}
