import { useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Modal, Stat, useAction, useAsync } from '../../components/ui.jsx'
import { createStructure, getOrg, getPayments, getSubscription, listStructure, updateOrg, updateStructure } from '../../lib/api/org.js'
import { Card, EmptyState, ErrorState, Icon, KpiCard, KpiGrid, PageHeader, Progress, SearchBox, Segmented, SkeletonBlock, StatusDot } from '../../components/kit.jsx'
import './pages.css'

const zones = (() => { try { return Intl.supportedValuesOf('timeZone') } catch { return null } })()

function TzField({ value, onChange, disabled }) {
  const list = zones && ['UTC', ...(zones.includes(value) || value === 'UTC' ? [] : [value]), ...zones.filter((z) => z !== 'UTC')]
  return (
    <label>Timezone
      {list ? (
        <select value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled}>
          {list.map((z) => <option key={z}>{z}</option>)}
        </select>
      ) : <input value={value} onChange={(e) => onChange(e.target.value)} disabled={disabled} placeholder="e.g. Asia/Kolkata" />}
    </label>)
}

function SubscriptionPanel({ canSeePayments }) {
  const { data: s, error, loading, reload } = useAsync(getSubscription, [])
  const pay = useAsync(() => (canSeePayments ? getPayments() : Promise.resolve([])), [canSeePayments])
  const kind = s ? ({ active: 'green', trial: 'amber' }[s.status] || 'red') : 'muted'
  return (
    <Card title="Subscription & usage" icon="card" label="Subscription">
      {error ? <ErrorState error={error} onRetry={reload} />
        : loading && !s ? <SkeletonBlock rows={4} />
          : !s ? null : (<>
            {!s.has_subscription ? <EmptyState icon="card" title="No plan assigned">Limits come from the organization settings. Ask your platform administrator to assign a plan.</EmptyState> : (
              <div className="sub-head">
                <div><strong className="sub-plan">{s.plan}</strong><StatusDot tone={kind} label={s.status} /></div>
                {s.ends_at && <span className="sub">{s.days_remaining >= 0 ? `${s.days_remaining} days remaining` : 'Ended'} · {new Date(s.ends_at).toLocaleDateString()}</span>}
              </div>)}
            {s.has_subscription && s.status !== 'active' && s.status !== 'trial' && <div className="banner" role="alert">Your subscription is {s.status}. Adding cameras, users and branches is blocked until it is renewed.</div>}
            <div className="usage-grid">
              {[['Cameras', s.usage.cameras, s.limits.cameras], ['Users', s.usage.users, s.limits.users], ['Branches', s.usage.branches, s.limits.branches]].map(([l, u, m]) => (
                <div key={l} className="usage-item"><div className="usage-top"><span>{l}</span><b>{m == null ? `${u} (no limit)` : `${u} / ${m}`}</b></div>{m != null && <Progress value={u} max={m} label={`${l} usage`} />}</div>))}
            </div>
            {canSeePayments && (pay.data?.length > 0 ? (
              <div className="table-wrap" style={{ marginTop: 14 }}><table className="tbl" aria-label="Payment history">
                <thead><tr><th>Paid</th><th>Amount</th><th>Method</th><th>Reference</th></tr></thead>
                <tbody>{pay.data.map((p) => <tr key={p.id}><td>{p.paid_at ? new Date(p.paid_at).toLocaleDateString() : '—'}</td><td>{p.amount} {p.currency}</td><td>{p.method}</td><td>{p.reference}</td></tr>)}</tbody>
              </table></div>) : s.has_subscription && <p className="sub" style={{ marginTop: 12 }}>No payments recorded yet.</p>)}
          </>)}
    </Card>)
}

function OrgSettings({ canEdit }) {
  const { data: org, error, loading, reload } = useAsync(getOrg, [])
  const [form, setForm] = useState(null)
  const [run, st, clear] = useAction()
  if (error) return <Card title="Organization details" icon="building"><ErrorState error={error} onRetry={reload} /></Card>
  if (loading && !org) return <Card title="Organization details" icon="building"><SkeletonBlock rows={4} /></Card>
  if (!org) return null
  const f = form || { name: org.name, domain: org.domain || '', logo_url: org.logo_url || '', timezone: org.timezone || 'UTC' }
  const set = (k) => (v) => setForm({ ...f, [k]: v })
  const save = async (e) => {
    e.preventDefault()
    const r = await run(() => updateOrg({ name: f.name.trim(), domain: f.domain.trim() || null, logo_url: f.logo_url.trim() || null, timezone: f.timezone }), 'Organization updated')
    if (r) { setForm(null); reload() }
  }
  return (
    <Card title="Organization details" subtitle={`Workspace ID: ${org.slug}`} icon="building" label="Organization settings"
      actions={<StatusDot tone={org.is_active ? 'green' : 'red'} label={org.is_active ? 'Active' : 'Inactive'} />}>
      <form onSubmit={save}>
        <div className="fields">
          <label>Name<input value={f.name} onChange={(e) => set('name')(e.target.value)} required minLength={2} maxLength={255} disabled={!canEdit} /></label>
          <label>Domain<input value={f.domain} onChange={(e) => set('domain')(e.target.value)} maxLength={255} disabled={!canEdit} /></label>
          <label>Logo URL<input type="url" value={f.logo_url} onChange={(e) => set('logo_url')(e.target.value)} maxLength={512} disabled={!canEdit} /></label>
          <TzField value={f.timezone} onChange={set('timezone')} disabled={!canEdit} />
        </div>
        {canEdit ? <div className="toolbar" style={{ marginTop: 12 }}><button type="submit" disabled={st.busy || !form}>{st.busy ? 'Saving…' : 'Save changes'}</button></div>
          : <p className="sub">You need the org.manage permission to edit these settings.</p>}
      </form>
      <ActionStatus st={st} clear={clear} />
    </Card>)
}

const KINDS = {
  branches: { label: 'Branches', one: 'branch', parent: null },
  departments: { label: 'Departments', one: 'department', parent: { kind: 'branches', field: 'branch_id', label: 'Branch' } },
  teams: { label: 'Teams', one: 'team', parent: { kind: 'departments', field: 'department_id', label: 'Department' } },
}

function StructForm({ kind, item, parents, onClose, onDone }) {
  const cfg = KINDS[kind]
  const [f, setF] = useState({ name: item?.name || '', description: item?.description || '', address: item?.address || '', city: item?.city || '',
    country: item?.country || '', timezone: item?.timezone || 'UTC', parent: item?.[cfg.parent?.field] || '' })
  const [run, st, clear] = useAction()
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    const n = (v) => v.trim() || null
    let data = { name: f.name.trim() }
    if (kind === 'branches') data = { ...data, address: n(f.address), city: n(f.city), country: n(f.country), timezone: f.timezone }
    else data = { ...data, description: n(f.description), [cfg.parent.field]: f.parent || null }
    const r = await run(() => (item ? updateStructure(kind, item.id, data) : createStructure(kind, data)), 'Saved')
    if (r) onDone(`${cfg.one[0].toUpperCase()}${cfg.one.slice(1)} ${item ? 'updated' : 'created'}`)
  }
  return (
    <Modal title={`${item ? 'Edit' : 'New'} ${cfg.one}`} onClose={onClose}>
      <form className="pg-form" onSubmit={submit}>
        <label>Name<input value={f.name} onChange={set('name')} required maxLength={255} autoFocus /></label>
        {kind === 'branches' ? <>
          <label>Address<input value={f.address} onChange={set('address')} /></label>
          <label>City<input value={f.city} onChange={set('city')} maxLength={100} /></label>
          <label>Country<input value={f.country} onChange={set('country')} maxLength={100} /></label>
          <TzField value={f.timezone} onChange={(v) => setF({ ...f, timezone: v })} />
        </> : <>
          <label>{cfg.parent.label}
            <select value={f.parent} onChange={set('parent')}>
              <option value="">— none —</option>
              {(parents || []).map((p) => <option key={p.id} value={p.id}>{p.name}{p.is_active ? '' : ' (inactive)'}</option>)}
            </select></label>
          <label>Description<input value={f.description} onChange={set('description')} /></label>
        </>}
        <ActionStatus st={{ ...st, ok: null }} clear={clear} />
        <div className="pg-actions"><button type="submit" disabled={st.busy || !f.name.trim()}>{st.busy ? 'Saving…' : 'Save'}</button></div>
      </form>
    </Modal>)
}

const ICON = { branches: 'building', departments: 'grid', teams: 'users' }
const PER = 10

function StructureSection({ kind, canRead, canManage }) {
  const cfg = KINDS[kind]
  const { data, error, loading, reload } = useAsync(() => (canRead ? listStructure(kind) : Promise.resolve([])), [kind, canRead])
  const parents = useAsync(() => (cfg.parent && canRead ? listStructure(cfg.parent.kind) : Promise.resolve([])), [kind, canRead])
  const [edit, setEdit] = useState(null)   // null | 'new' | item
  const [run, st, clear] = useAction()
  const [msg, setMsg] = useState('')
  const [q, setQ] = useState('')
  const [status, setStatus] = useState('all')
  const [page, setPage] = useState(0)
  const pname = (id) => (parents.data || []).find((p) => p.id === id)?.name || '—'
  const toggle = async (it) => { setMsg(''); if (await run(() => updateStructure(kind, it.id, { is_active: !it.is_active }), `${it.name} ${it.is_active ? 'deactivated' : 'activated'}`)) reload() }
  const done = (m) => { setEdit(null); setMsg(m); reload() }
  const all = data || []
  const filtered = all.filter((it) => (status === 'all' || (status === 'active') === it.is_active) && `${it.name} ${it.city || ''} ${it.description || ''}`.toLowerCase().includes(q.trim().toLowerCase()))
  const pages = Math.max(1, Math.ceil(filtered.length / PER)), cur = Math.min(page, pages - 1)
  const rows = filtered.slice(cur * PER, cur * PER + PER)
  return (
    <Card title={cfg.label} subtitle={data ? `${all.length} total · ${all.filter((i) => i.is_active).length} active` : undefined} icon={ICON[kind]} label={cfg.label}
      actions={<>
        {all.length > 4 && <SearchBox value={q} onChange={(v) => { setQ(v); setPage(0) }} placeholder={`Search ${cfg.label.toLowerCase()}`} label={`Search ${cfg.label}`} />}
        {all.length > 0 && <Segmented label="Status" value={status} onChange={(v) => { setStatus(v); setPage(0) }} options={[['all', 'All'], ['active', 'Active'], ['inactive', 'Inactive']]} />}
        {canManage && <button className="primary" onClick={() => { setMsg(''); clear(); setEdit('new') }}><Icon name="plus" size={15} /> Add {cfg.one}</button>}
      </>}>
      {!canRead ? <EmptyState icon="shield" title="Permission required">You need the structure.read permission to view {cfg.label.toLowerCase()}.</EmptyState>
        : loading && !data ? <SkeletonBlock rows={3} />
          : error ? <ErrorState error={error} onRetry={reload} />
            : !all.length ? <EmptyState icon={ICON[kind]} title={`No ${cfg.label.toLowerCase()} yet`} action={canManage && <button onClick={() => setEdit('new')}>Add {cfg.one}</button>}>
              {kind === 'branches' ? 'Branches represent your physical sites.' : kind === 'departments' ? 'Departments group teams inside a branch.' : 'Teams group your employees.'}</EmptyState>
              : !filtered.length ? <EmptyState icon="search" title="No matches" action={<button onClick={() => { setQ(''); setStatus('all') }}>Clear filters</button>} />
                : (<>
                  <div className="table-wrap"><table className="tbl">
                    <thead><tr><th>Name</th>{cfg.parent ? <><th>{cfg.parent.label}</th><th>Description</th></> : <><th>City</th><th>Timezone</th></>}<th>Status</th>{canManage && <th>Actions</th>}</tr></thead>
                    <tbody>{rows.map((it) => (
                      <tr key={it.id}><td><strong>{it.name}</strong></td>
                        {cfg.parent ? <><td>{pname(it[cfg.parent.field])}</td><td className="sub">{it.description || '—'}</td></> : <><td>{[it.city, it.country].filter(Boolean).join(', ') || '—'}</td><td>{it.timezone}</td></>}
                        <td><StatusDot tone={it.is_active ? 'green' : 'red'} label={it.is_active ? 'Active' : 'Inactive'} /></td>
                        {canManage && <td><div className="pg-actions">
                          <button onClick={() => { setMsg(''); clear(); setEdit(it) }}><Icon name="edit" size={14} /> Edit</button>
                          <button disabled={st.busy} onClick={() => toggle(it)}>{it.is_active ? 'Deactivate' : 'Activate'}</button></div></td>}
                      </tr>))}</tbody></table></div>
                  {pages > 1 && <div className="toolbar" style={{ justifyContent: 'center', marginTop: 10 }}>
                    <button disabled={cur === 0} onClick={() => setPage(cur - 1)}>Previous</button><span className="sub">Page {cur + 1} of {pages}</span>
                    <button disabled={cur + 1 >= pages} onClick={() => setPage(cur + 1)}>Next</button></div>}
                </>)}
      <ActionStatus st={st} clear={clear} />
      {msg && <div className="result good" role="status">{msg}</div>}
      {edit && <StructForm kind={kind} item={edit === 'new' ? null : edit} parents={parents.data} onClose={() => setEdit(null)} onDone={done} />}
    </Card>)
}

// Hierarchy overview: branch -> department -> team (read-only; counts come from the real lists).
function StructureMap({ canRead }) {
  const { data, error, loading, reload } = useAsync(async () => {
    const [b, d, t] = await Promise.all([listStructure('branches'), listStructure('departments'), listStructure('teams')])
    return { b, d, t }
  }, [canRead])
  if (!canRead) return null
  return (
    <Card title="Structure overview" subtitle="Branches, departments and teams at a glance" icon="grid" label="Structure overview">
      {error ? <ErrorState error={error} onRetry={reload} />
        : loading && !data ? <SkeletonBlock rows={3} />
          : !data.b.length && !data.d.length && !data.t.length ? <EmptyState icon="building" title="No structure yet">Add a branch below to start modelling your organization.</EmptyState>
            : (
              <ul className="tree">
                {data.b.map((b) => (
                  <li key={b.id}><span className="tree-node"><Icon name="building" size={14} /><strong>{b.name}</strong>{!b.is_active && <small>inactive</small>}</span>
                    <ul>{data.d.filter((d) => d.branch_id === b.id).map((d) => (
                      <li key={d.id}><span className="tree-node"><Icon name="grid" size={14} />{d.name}</span>
                        <ul>{data.t.filter((t) => t.department_id === d.id).map((t) => <li key={t.id}><span className="tree-node"><Icon name="users" size={14} />{t.name}</span></li>)}</ul></li>))}</ul></li>))}
                {(() => { const loose = data.d.filter((d) => !d.branch_id), looseT = data.t.filter((t) => !t.department_id)
                  return (loose.length || looseT.length) ? <li><span className="tree-node muted"><Icon name="info" size={14} />Not assigned to a branch/department: {loose.length} department(s), {looseT.length} team(s)</span></li> : null })()}
              </ul>)}
    </Card>)
}

function Overview() {
  const sub = useAsync(getSubscription, [])
  const org = useAsync(getOrg, [])
  const s = sub.data
  const kind = s ? ({ active: 'green', trial: 'amber' }[s.status] || 'red') : 'muted'
  return (
    <KpiGrid>
      <KpiCard icon="card" tone={s?.has_subscription ? kind : 'muted'} label="Plan" value={s ? (s.has_subscription ? s.plan : 'None') : null} loading={sub.loading && !s}
        hint={s?.has_subscription ? `${s.status}${s.days_remaining >= 0 ? ` · ${s.days_remaining} days left` : ''}` : 'limits from organization settings'} />
      <KpiCard icon="camera" tone="blue" label="Cameras" value={s ? `${s.usage.cameras} / ${s.limits.cameras}` : org.data ? `– / ${org.data.max_cameras}` : null} loading={sub.loading && !s} hint="used / limit" />
      <KpiCard icon="users" tone="cyan" label="Users" value={s ? `${s.usage.users} / ${s.limits.users}` : org.data ? `– / ${org.data.max_users}` : null} loading={sub.loading && !s} hint="used / limit" />
      <KpiCard icon="building" tone="violet" label="Branches" value={s ? s.usage.branches : null} loading={sub.loading && !s} hint={s?.limits.branches == null ? 'no limit' : `limit ${s.limits.branches}`} />
    </KpiGrid>)
}

export default function OrganizationPage({ user, permissions }) {
  const perms = permissions || user?.permissions || []
  const has = (p) => perms.includes(p)
  return (
    <div className="orgpage">
      <PageHeader icon="building" title="Organization" crumbs={['Administration']} subtitle="Your workspace details, subscription and organizational structure." />
      {(has('org.read') || has('org.manage')) && <Overview />}
      <div className="layout-2 org-top">
        {has('org.read') || has('org.manage') ? <OrgSettings canEdit={has('org.manage')} /> : <EmptyState icon="shield" title="Permission required">You do not have access to organization settings.</EmptyState>}
        {(has('org.read') || has('org.manage')) && <SubscriptionPanel canSeePayments={has('org.manage')} />}
      </div>
      <StructureMap canRead={has('structure.read')} />
      {Object.keys(KINDS).map((k) => <StructureSection key={k} kind={k} canRead={has('structure.read')} canManage={has('structure.manage')} />)}
    </div>)
}
