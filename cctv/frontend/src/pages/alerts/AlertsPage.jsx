import { useMemo, useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Modal, fmtDate, roleLabel, fmtDuration, useAction, useAsync } from '../../components/ui.jsx'
import { listCameras, listSeats, listWorkstations } from '../../lib/saasApi.js'
import { createRule, createTemplate, hasPerm, listRules, listTeams, listTemplates, patchRule, patchTemplate, templateCatalog } from '../../lib/api/notify.js'
import '../notifications/notify.css'

const EVENTS = { seat_vacant: 'Seat vacant', seat_vacant_long: 'Seat vacant too long', camera_offline: 'Camera offline' }
const ROLES = ['company_admin', 'manager', 'team_lead', 'employee', 'viewer']
const CHANNELS = ['in_app', 'email']
const SCOPE_KINDS = { camera: 'Camera', workstation: 'Workstation', seat: 'Seat', team: 'Team' }

const toggleIn = (list, v) => (list.includes(v) ? list.filter((x) => x !== v) : [...list, v])
const items = (r) => (Array.isArray(r) ? r : r?.items || [])

function RuleForm({ onCreated }) {
  const [f, setF] = useState({ name: '', event_type: 'seat_vacant', scope: '', target: '', minutes: '', cooldownMin: '15',
    roles: ['company_admin', 'manager'], channels: ['in_app'] })
  const [run, st, clear] = useAction()
  const scopes = useAsync(async () => {
    const [cams, ws, seats, teams] = await Promise.allSettled([listCameras(), listWorkstations(), listSeats(), listTeams()])
    const ok = (r) => (r.status === 'fulfilled' ? items(r.value) : [])
    return { camera: ok(cams), workstation: ok(ws), seat: ok(seats), team: ok(teams),
      failed: [cams, ws, seats, teams].filter((r) => r.status === 'rejected').length }
  }, [])
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }))
  const kinds = f.event_type === 'camera_offline' ? ['camera'] : Object.keys(SCOPE_KINDS)
  const options = f.scope && scopes.data ? scopes.data[f.scope] : []
  const label = (o) => o.name || o.label || o.id

  const submit = async (e) => {
    e.preventDefault()
    const payload = {
      name: f.name.trim(), event_type: f.event_type, recipient_roles: f.roles.join(','), channels: f.channels.join(','),
      cooldown_seconds: Math.round(Number(f.cooldownMin || 0) * 60),
    }
    if (f.scope && f.target) payload[`${f.scope}_id`] = f.target
    if (f.event_type === 'seat_vacant_long') payload.threshold_seconds = Math.round(Number(f.minutes) * 60)
    const r = await run(() => createRule(payload), 'Alert rule created')
    if (r) { setF((x) => ({ ...x, name: '' })); onCreated() }
  }

  return (
    <form className="panel" onSubmit={submit} aria-label="Create alert rule">
      <h3>New alert rule</h3>
      <div className="fields">
        <label>Name<input required maxLength={255} value={f.name} onChange={(e) => set('name', e.target.value)} /></label>
        <label>Event type
          <select value={f.event_type} onChange={(e) => setF((x) => ({ ...x, event_type: e.target.value, scope: '', target: '' }))}>
            {Object.entries(EVENTS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
        <label>Scope
          <select value={f.scope} onChange={(e) => setF((x) => ({ ...x, scope: e.target.value, target: '' }))}>
            <option value="">Whole organization</option>
            {kinds.map((k) => <option key={k} value={k}>{SCOPE_KINDS[k]}</option>)}</select></label>
        {f.scope && (
          <label>{SCOPE_KINDS[f.scope]}
            <select required value={f.target} onChange={(e) => set('target', e.target.value)}>
              <option value="">Select…</option>
              {options.map((o) => <option key={o.id} value={o.id}>{label(o)}</option>)}</select></label>)}
        {f.event_type === 'seat_vacant_long' && (
          <label>Vacant for (minutes)
            <input required type="number" min="1" max="10080" step="any" value={f.minutes} onChange={(e) => set('minutes', e.target.value)} /></label>)}
        <label>Cooldown (minutes)
          <input type="number" min="0" max="10080" step="any" value={f.cooldownMin} onChange={(e) => set('cooldownMin', e.target.value)} /></label>
      </div>
      {scopes.data?.failed > 0 && <p className="nt-small">Some scope lists could not be loaded (you may lack permission); those scopes may be empty.</p>}
      <fieldset style={{ border: 0, padding: 0, margin: '10px 0' }}>
        <legend className="sub">Recipient roles</legend>
        <div className="nt-checks">{ROLES.map((r) => (
          <label key={r}><input type="checkbox" checked={f.roles.includes(r)} onChange={() => set('roles', toggleIn(f.roles, r))} /><span>{roleLabel(r)}</span></label>))}</div>
      </fieldset>
      <fieldset style={{ border: 0, padding: 0, margin: '10px 0' }}>
        <legend className="sub">Channels</legend>
        <div className="nt-checks">{CHANNELS.map((c) => (
          <label key={c}><input type="checkbox" checked={f.channels.includes(c)} onChange={() => set('channels', toggleIn(f.channels, c))} /><span>{c === 'email' ? 'E-mail' : 'In-app'}</span></label>))}</div>
      </fieldset>
      <button type="submit" disabled={st.busy || !f.roles.length || !f.channels.length}>{st.busy ? 'Creating…' : 'Create rule'}</button>
      <ActionStatus st={st} clear={clear} />
    </form>)
}

function Rules() {
  const { data, error, loading, reload } = useAsync(listRules, [])
  const ctx = useAsync(async () => {
    const [c, w, s, t] = await Promise.allSettled([listCameras(), listWorkstations(), listSeats(), listTeams()])
    const map = {}
    for (const [kind, r] of [['camera', c], ['workstation', w], ['seat', s], ['team', t]])
      if (r.status === 'fulfilled') for (const o of items(r.value)) map[`${kind}:${o.id}`] = o.name || o.label
    return map
  }, [])
  const [run, st, clear] = useAction()
  const scopeText = (r) => {
    for (const k of Object.keys(SCOPE_KINDS)) if (r[`${k}_id`]) return `${SCOPE_KINDS[k]}: ${ctx.data?.[`${k}:${r[`${k}_id`]}`] || r[`${k}_id`].slice(0, 8)}`
    return 'Whole organization'
  }
  const toggle = async (r) => {
    if (await run(() => patchRule(r.id, { is_active: !r.is_active }), r.is_active ? 'Rule deactivated' : 'Rule activated')) reload()
  }
  return (<>
    <RuleForm onCreated={reload} />
    <section className="panel" aria-label="Alert rules">
      <h3>Alert rules</h3>
      <ActionStatus st={st} clear={clear} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && (data.length === 0 ? <Empty>No alert rules yet. Create one above.</Empty> : (
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Name</th><th>Event</th><th>Scope</th><th>Threshold</th><th>Recipients</th><th>Channels</th><th>Cooldown</th><th>Active</th></tr></thead>
          <tbody>{data.map((r) => (
            <tr key={r.id}>
              <td>{r.name}<div className="nt-small">{fmtDate(r.created_at)}</div></td>
              <td>{EVENTS[r.event_type] || r.event_type}</td>
              <td>{scopeText(r)}</td>
              <td>{r.threshold_seconds ? fmtDuration(r.threshold_seconds) : '—'}</td>
              <td>{r.recipient_roles.split(',').map(roleLabel).join(', ')}</td>
              <td>{r.channels.split(',').map((c) => <Badge key={c}>{c === 'email' ? 'E-mail' : 'In-app'}</Badge>)}</td>
              <td>{fmtDuration(r.cooldown_seconds)}</td>
              <td><label><input type="checkbox" checked={r.is_active} disabled={st.busy} onChange={() => toggle(r)}
                aria-label={`${r.name} active`} /> {r.is_active ? 'Active' : 'Off'}</label></td>
            </tr>))}</tbody>
        </table></div>))}
    </section>
  </>)
}

function TemplateModal({ tpl, catalog, onClose, onSaved }) {
  const editing = !!tpl
  const [f, setF] = useState(tpl ? { name: tpl.name, event_type: tpl.event_type, channel: tpl.channel, subject: tpl.subject || '', body: tpl.body, is_active: tpl.is_active }
    : { name: '', event_type: 'seat_vacant', channel: 'in_app', subject: '', body: '', is_active: true })
  const [run, st, clear] = useAction()
  const set = (k, v) => setF((x) => ({ ...x, [k]: v }))
  const ph = catalog.find((c) => c.event_type === f.event_type)?.placeholders || []
  const submit = async (e) => {
    e.preventDefault()
    const subject = f.subject.trim() || null
    const r = await run(() => (editing
      ? patchTemplate(tpl.id, { name: f.name.trim(), subject, body: f.body, is_active: f.is_active })
      : createTemplate({ ...f, name: f.name.trim(), subject })), editing ? 'Template updated' : 'Template created')
    if (r) { onSaved(); onClose() }
  }
  return (
    <Modal title={editing ? 'Edit template' : 'New template'} onClose={onClose}>
      <form onSubmit={submit}>
        <div className="fields">
          <label>Name<input required value={f.name} maxLength={255} onChange={(e) => set('name', e.target.value)} /></label>
          <label>Event type
            <select value={f.event_type} disabled={editing} onChange={(e) => set('event_type', e.target.value)}>
              {Object.entries(EVENTS).map(([k, l]) => <option key={k} value={k}>{l}</option>)}</select></label>
          <label>Channel
            <select value={f.channel} disabled={editing} onChange={(e) => set('channel', e.target.value)}>
              <option value="in_app">In-app</option><option value="email">E-mail</option></select></label>
          <label className="check"><input type="checkbox" checked={f.is_active} onChange={(e) => set('is_active', e.target.checked)} /> Active</label>
        </div>
        <label>Subject (optional)<input style={{ width: '100%' }} maxLength={512} value={f.subject} onChange={(e) => set('subject', e.target.value)} /></label>
        <label>Body<textarea className="nt-textarea" required maxLength={4000} value={f.body} onChange={(e) => set('body', e.target.value)} /></label>
        <p className="nt-small">Allowed placeholders: {ph.length ? ph.map((p) => <code key={p} className="nt-code">{`{{${p}}} `}</code>) : 'none'}</p>
        <button type="submit" disabled={st.busy}>{st.busy ? 'Saving…' : 'Save template'}</button>
        <ActionStatus st={st} clear={clear} />
      </form>
    </Modal>)
}

function Templates() {
  const cat = useAsync(templateCatalog, [])
  const { data, error, loading, reload } = useAsync(listTemplates, [])
  const [modal, setModal] = useState(null)  // null | 'new' | template
  const [run, st, clear] = useAction()
  const catalog = useMemo(() => cat.data || [], [cat.data])
  const toggle = async (t) => {
    if (await run(() => patchTemplate(t.id, { is_active: !t.is_active }), t.is_active ? 'Template deactivated' : 'Template activated')) reload()
  }
  return (<>
    <section className="panel" aria-label="Placeholder catalog">
      <h3>Available placeholders</h3>
      <ErrorBox error={cat.error} onRetry={cat.reload} />
      {cat.loading && !cat.data ? <Loading /> : cat.data && (cat.data.length === 0 ? <Empty>No event types</Empty> : cat.data.map((c) => (
        <div className="row" key={c.event_type}>
          <div><b>{EVENTS[c.event_type] || c.event_type}</b><div className="nt-small">{c.description}</div></div>
          <div className="nt-code" style={{ textAlign: 'right' }}>{c.placeholders.map((p) => `{{${p}}}`).join(' ')}</div>
        </div>)))}
    </section>
    <section className="panel" aria-label="Templates">
      <div className="toolbar">
        <h3 style={{ margin: 0 }}>Templates</h3>
        <button style={{ marginLeft: 'auto' }} disabled={!cat.data} onClick={() => setModal('new')}>New template</button>
      </div>
      <p className="sub">Only one template can be active per event type and channel; deactivate the current one before activating another. Without an active template the built-in text is used.</p>
      <ActionStatus st={st} clear={clear} />
      <ErrorBox error={error} onRetry={reload} />
      {loading && !data ? <Loading /> : data && (data.length === 0 ? <Empty>No custom templates</Empty> : (
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Name</th><th>Event</th><th>Channel</th><th>Subject</th><th>Body</th><th>Status</th><th>Actions</th></tr></thead>
          <tbody>{data.map((t) => (
            <tr key={t.id}>
              <td>{t.name}</td><td>{EVENTS[t.event_type] || t.event_type}</td><td>{t.channel === 'email' ? 'E-mail' : 'In-app'}</td>
              <td>{t.subject || '—'}</td><td style={{ maxWidth: 280, overflowWrap: 'anywhere' }}>{t.body}</td>
              <td>{t.is_active ? <Badge kind="good">Active</Badge> : <Badge>Inactive</Badge>}</td>
              <td><div className="toolbar" style={{ margin: 0 }}>
                <button onClick={() => setModal(t)}>Edit</button>
                <button disabled={st.busy} onClick={() => toggle(t)}>{t.is_active ? 'Deactivate' : 'Activate'}</button></div></td>
            </tr>))}</tbody>
        </table></div>))}
    </section>
    {modal && <TemplateModal tpl={modal === 'new' ? null : modal} catalog={catalog} onClose={() => setModal(null)} onSaved={reload} />}
  </>)
}

export default function AlertsPage({ user, permissions }) {
  const [tab, setTab] = useState('rules')
  if (!hasPerm(user, permissions, 'notifications.manage'))
    return <div><h1 className="page-title">Alerts</h1><Empty>You do not have permission to manage alert rules and templates.</Empty></div>
  return (
    <div>
      <h1 className="page-title">Alerts</h1>
      <div className="nt-tabs" role="tablist">
        {[['rules', 'Alert rules'], ['templates', 'Templates']].map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} onClick={() => setTab(k)}>{l}</button>))}
      </div>
      {tab === 'rules' ? <Rules /> : <Templates />}
    </div>)
}
