import { Fragment, useEffect, useState } from 'react'
import { fmtDate, Pager, useAsync } from '../../components/ui.jsx'
import { Card, EmptyState, ErrorState, Icon, KpiCard, KpiGrid, PageHeader, SearchBox, Segmented, SkeletonBlock } from '../../components/kit.jsx'
import { listAudit, listUsers } from '../../lib/api/org.js'
import { relTime } from '../../lib/api/notify.js'
import '../organization/pages.css'
import './audit.css'

const LIMIT = 50
// Category chip colour from the action prefix (auth.login -> auth). Unknown prefixes stay neutral.
const CAT = { auth: 'blue', user: 'violet', camera: 'cyan', org: 'amber', organization: 'amber', role: 'violet', employee: 'green', alert: 'amber', report: 'green', seat: 'cyan', platform: 'red', subscription: 'red' }
const cat = (a) => a.split('.')[0]
const QUICK = [['', 'All activity'], ['auth.', 'Sign-ins'], ['user.', 'Users'], ['camera.', 'Cameras'], ['org', 'Organization']]

export default function AuditPage({ user, permissions }) {
  const perms = permissions || user?.permissions || []
  const [action, setAction] = useState('')
  const [applied, setApplied] = useState('')
  const [offset, setOffset] = useState(0)
  const allowed = perms.includes('audit.read')
  useEffect(() => { const t = setTimeout(() => { setApplied(action.trim()); setOffset(0) }, 350); return () => clearTimeout(t) }, [action])
  const { data, error, loading, reload } = useAsync(() => (allowed ? listAudit({ action: applied, limit: LIMIT, offset }) : Promise.resolve(null)), [applied, offset, allowed])
  // Resolve user ids to names when the viewer may list users (best effort; falls back to a short id).
  const users = useAsync(() => (perms.includes('users.read') ? listUsers({ limit: 200 }) : Promise.resolve(null)), [])
  const [open, setOpen] = useState(null)
  if (!allowed) return <div><PageHeader icon="audit" title="Audit log" crumbs={['Administration']} /><EmptyState icon="shield" title="Permission required">You need the audit.read permission to view the audit log.</EmptyState></div>
  const names = Object.fromEntries((users.data?.items || []).map((u) => [u.id, u.full_name]))
  const who = (id) => (id ? names[id] || `${id.slice(0, 8)}…` : 'system')
  const items = data?.items || []

  return (
    <div className="audit">
      <PageHeader icon="audit" title="Audit log" crumbs={['Administration']} subtitle="A tamper-evident record of who did what in your organization."
        actions={<button onClick={reload} disabled={loading} aria-label="Refresh"><Icon name="refresh" size={15} /> Refresh</button>} />
      <KpiGrid>
        <KpiCard icon="audit" tone="blue" label={applied ? 'Matching entries' : 'Total entries'} value={data ? data.total : null} loading={loading && !data} />
        <KpiCard icon="clock" tone="muted" label="Latest entry" value={items[0] ? relTime(items[0].created_at) : data ? 'None' : null} loading={loading && !data} hint={items[0]?.action} />
      </KpiGrid>

      <Card title="Activity" icon="audit" label="Audit log"
        actions={<>
          <Segmented label="Quick filter" value={applied} onChange={(v) => { setAction(v); setApplied(v); setOffset(0) }} options={QUICK} />
          <form role="search" onSubmit={(e) => { e.preventDefault(); setApplied(action.trim()); setOffset(0) }}>
            <SearchBox value={action} onChange={setAction} placeholder="Action, e.g. user.create" label="Filter by action" />
          </form>
        </>}>
        {error ? <ErrorState error={error} onRetry={reload} />
          : loading && !data ? <SkeletonBlock rows={7} label="Loading audit log" />
            : !items.length ? <EmptyState icon="audit" title={applied ? `No entries for “${applied}”` : 'No audit entries yet'} action={applied && <button onClick={() => { setAction(''); setApplied('') }}>Clear filter</button>}>
              {applied ? 'Try a broader action prefix.' : 'Actions such as sign-ins and changes will be recorded here.'}</EmptyState>
              : (
                <div className="table-wrap"><table className="tbl">
                  <thead><tr><th>Time</th><th>User</th><th>Action</th><th>Resource</th><th>Detail</th><th /></tr></thead>
                  <tbody>{items.map((l) => (<Fragment key={l.id}>
                    <tr>
                      <td><div>{relTime(l.created_at)}</div><div className="sub">{fmtDate(l.created_at)}</div></td>
                      <td>{who(l.user_id)}</td>
                      <td><span className={`chip2 act tone-${CAT[cat(l.action)] || 'muted'}`}>{l.action}</span></td>
                      <td>{l.resource_type ? <>{l.resource_type}{l.resource_id && <span className="sub mono"> {String(l.resource_id).slice(0, 8)}</span>}</> : '—'}</td>
                      <td className="aud-detail">{l.detail || '—'}</td>
                      <td><button className="link" onClick={() => setOpen(open === l.id ? null : l.id)} aria-expanded={open === l.id}>{open === l.id ? 'Hide' : 'Details'}</button></td>
                    </tr>
                    {open === l.id && <tr className="aud-open"><td colSpan="6"><dl className="kv aud-kv">
                      <dt>Entry ID</dt><dd className="mono">{l.id}</dd><dt>Exact time</dt><dd>{fmtDate(l.created_at)}</dd>
                      <dt>User ID</dt><dd className="mono">{l.user_id || 'system'}</dd><dt>Resource ID</dt><dd className="mono">{l.resource_id || '—'}</dd>
                      <dt>IP address</dt><dd className="mono">{l.ip_address || '—'}</dd><dt>Detail</dt><dd>{l.detail || '—'}</dd></dl></td></tr>}
                  </Fragment>))}</tbody></table></div>)}
        {data && <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      </Card>
    </div>)
}
