import { useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Modal, Stat, useAction, useAsync } from '../../components/ui.jsx'
import { createStructure, getOrg, getPayments, getSubscription, listStructure, updateOrg, updateStructure } from '../../lib/api/org.js'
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
  if (loading && !s) return <Loading />
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!s) return null
  const kind = { active: 'good', trial: 'warn' }[s.status] || 'bad'
  return (
    <section className="panel" aria-labelledby="sub-h">
      <h2 id="sub-h">Subscription</h2>
      {!s.has_subscription ? <Empty>No plan has been assigned. Limits come from the organization settings.</Empty> : (
        <p><Badge kind={kind}>{s.status}</Badge> <strong>{s.plan}</strong>
          {s.ends_at && <span className="sub"> · {s.days_remaining >= 0 ? `${s.days_remaining} days remaining` : 'ended'} ({new Date(s.ends_at).toLocaleDateString()})</span>}</p>)}
      {s.has_subscription && s.status !== 'active' && s.status !== 'trial' && <div className="banner" role="alert">Your subscription is {s.status}. Adding cameras, users and branches is blocked until it is renewed.</div>}
      <div className="stats">
        <Stat label="Cameras" value={`${s.usage.cameras} / ${s.limits.cameras}`} />
        <Stat label="Users" value={`${s.usage.users} / ${s.limits.users}`} />
        <Stat label="Branches" value={s.limits.branches == null ? s.usage.branches : `${s.usage.branches} / ${s.limits.branches}`} />
      </div>
      {canSeePayments && pay.data?.length > 0 && (
        <div className="table-wrap"><table className="tbl" aria-label="Payment history">
          <thead><tr><th>Paid</th><th>Amount</th><th>Method</th><th>Reference</th></tr></thead>
          <tbody>{pay.data.map((p) => <tr key={p.id}><td>{p.paid_at ? new Date(p.paid_at).toLocaleDateString() : '—'}</td><td>{p.amount} {p.currency}</td><td>{p.method}</td><td>{p.reference}</td></tr>)}</tbody>
        </table></div>)}
    </section>)
}

function OrgSettings({ canEdit }) {
  const { data: org, error, loading, reload } = useAsync(getOrg, [])
  const [form, setForm] = useState(null)
  const [run, st, clear] = useAction()
  if (loading && !org) return <Loading />
  if (error) return <ErrorBox error={error} onRetry={reload} />
  if (!org) return null
  const f = form || { name: org.name, domain: org.domain || '', logo_url: org.logo_url || '', timezone: org.timezone || 'UTC' }
  const set = (k) => (v) => setForm({ ...f, [k]: v })
  const save = async (e) => {
    e.preventDefault()
    const r = await run(() => updateOrg({ name: f.name.trim(), domain: f.domain.trim() || null, logo_url: f.logo_url.trim() || null, timezone: f.timezone }), 'Organization updated')
    if (r) { setForm(null); reload() }
  }
  return (
    <section className="panel" aria-labelledby="org-h">
      <h2 id="org-h">Organization settings</h2>
      <div className="stats" style={{ marginBottom: 12 }}>
        <Stat label="Max cameras" value={org.max_cameras} /><Stat label="Max users" value={org.max_users} />
        <Stat label="Status" value={org.is_active ? 'Active' : 'Inactive'} hint={org.slug} />
      </div>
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
    </section>)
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

function StructureSection({ kind, canRead, canManage }) {
  const cfg = KINDS[kind]
  const { data, error, loading, reload } = useAsync(() => (canRead ? listStructure(kind) : Promise.resolve([])), [kind, canRead])
  const parents = useAsync(() => (cfg.parent && canRead ? listStructure(cfg.parent.kind) : Promise.resolve([])), [kind, canRead])
  const [edit, setEdit] = useState(null)   // null | 'new' | item
  const [run, st, clear] = useAction()
  const [msg, setMsg] = useState('')
  const pname = (id) => (parents.data || []).find((p) => p.id === id)?.name || '—'
  const toggle = async (it) => { setMsg(''); if (await run(() => updateStructure(kind, it.id, { is_active: !it.is_active }), `${it.name} ${it.is_active ? 'deactivated' : 'activated'}`)) reload() }
  const done = (m) => { setEdit(null); setMsg(m); reload() }
  return (
    <section className="panel" aria-label={cfg.label}>
      <div className="toolbar"><h3 style={{ margin: 0 }}>{cfg.label}</h3>
        {canManage && <button style={{ marginLeft: 'auto' }} onClick={() => { setMsg(''); clear(); setEdit('new') }}>Add {cfg.one}</button>}</div>
      {!canRead ? <Empty>You need the structure.read permission to view {cfg.label.toLowerCase()}.</Empty>
        : loading && !data ? <Loading />
        : error ? <ErrorBox error={error} onRetry={reload} />
        : !data?.length ? <Empty>No {cfg.label.toLowerCase()} yet.</Empty> : (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Name</th>{cfg.parent ? <th>{cfg.parent.label}</th> : <><th>City</th><th>Timezone</th></>}<th>Status</th>{canManage && <th>Actions</th>}</tr></thead>
            <tbody>{data.map((it) => (
              <tr key={it.id}><td>{it.name}</td>
                {cfg.parent ? <td>{pname(it[cfg.parent.field])}</td> : <><td>{[it.city, it.country].filter(Boolean).join(', ') || '—'}</td><td>{it.timezone}</td></>}
                <td><Badge kind={it.is_active ? 'good' : 'bad'}>{it.is_active ? 'Active' : 'Inactive'}</Badge></td>
                {canManage && <td><div className="pg-actions">
                  <button onClick={() => { setMsg(''); clear(); setEdit(it) }}>Edit</button>
                  <button disabled={st.busy} onClick={() => toggle(it)}>{it.is_active ? 'Deactivate' : 'Activate'}</button></div></td>}
              </tr>))}</tbody></table></div>)}
      <ActionStatus st={st} clear={clear} />
      {msg && <div className="result good" role="status">{msg}</div>}
      {edit && <StructForm kind={kind} item={edit === 'new' ? null : edit} parents={parents.data} onClose={() => setEdit(null)} onDone={done} />}
    </section>)
}

export default function OrganizationPage({ user, permissions }) {
  const perms = permissions || user?.permissions || []
  const has = (p) => perms.includes(p)
  return (
    <div>
      <h1 className="page-title">Organization</h1>
      {has('org.read') || has('org.manage') ? <OrgSettings canEdit={has('org.manage')} /> : <section className="panel"><Empty>You do not have access to organization settings.</Empty></section>}
      {(has('org.read') || has('org.manage')) && <SubscriptionPanel canSeePayments={has('org.manage')} />}
      {Object.keys(KINDS).map((k) => <StructureSection key={k} kind={k} canRead={has('structure.read')} canManage={has('structure.manage')} />)}
    </div>)
}
