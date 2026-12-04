import { useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Modal, Notice, Pager, Stat, fmtDate, can, useAction, useAsync } from '../../components/ui.jsx'
import {
  assignSubscription, createPlan, legacyCameras, linkLegacyCamera, listPlans, orgPayments, recordPayment, renewSubscription, orgDetail, orgSubscriptions, platformAudit, platformStats, platformUsage,
  reactivateOrg, suspendOrg, updateOrgLimits, updatePlan, updateSubscription,
} from '../../lib/api/platform.js'
import { Card, EmptyState, ErrorState, Donut, Icon, KpiCard, KpiGrid, PageHeader, SearchBox, Segmented, SkeletonBlock } from '../../components/kit.jsx'
import './platform.css'

const SUB_KIND = { active: 'good', trial: 'warn', expired: 'bad', cancelled: 'bad', suspended: 'bad' }
const SubBadge = ({ s }) => (s ? <Badge kind={SUB_KIND[s] || ''}>{s}</Badge> : <Badge>none</Badge>)
const toLocalInput = (v) => {
  if (!v) return ''
  const d = new Date(v), p = (n) => String(n).padStart(2, '0')
  return `${d.getFullYear()}-${p(d.getMonth() + 1)}-${p(d.getDate())}T${p(d.getHours())}:${p(d.getMinutes())}`
}
const money = (v) => Number(v).toLocaleString(undefined, { minimumFractionDigits: 0, maximumFractionDigits: 2 })

// ---------------------------------------------------------------- Overview
function Overview() {
  const { data: s, error, loading, reload } = useAsync(platformStats, [])
  if (loading && !s) return <><KpiGrid>{[0, 1, 2, 3, 4, 5].map((i) => <KpiCard key={i} loading label="Loading" />)}</KpiGrid><SkeletonBlock rows={4} label="Loading platform statistics" /></>
  if (error) return <ErrorState error={error} onRetry={reload} />
  if (!s) return <EmptyState icon="shield" title="No statistics available" />
  const TONE = { active: 'green', trial: 'amber', expired: 'red', cancelled: 'red', suspended: 'red' }
  const subs = Object.entries(s.subscriptions || {}).map(([k, v]) => ({ label: k, value: v, tone: TONE[k] || 'muted' }))
  const subTotal = subs.reduce((a, x) => a + x.value, 0)
  return (
    <>
      <Notice kind="warn">Payment gateway: pending approval — subscriptions are assigned manually.</Notice>
      <KpiGrid>
        <KpiCard icon="building" tone="blue" label="Organizations" value={s.organizations.total} hint={`${s.organizations.active} active · ${s.organizations.suspended} suspended`} />
        <KpiCard icon="users" tone="violet" label="Users" value={s.users} />
        <KpiCard icon="camera" tone="cyan" label="Cameras" value={s.cameras} />
        <KpiCard icon="seat" tone="green" label="Seats" value={s.seats} />
        <KpiCard icon="shield" tone="amber" label="Active plans" value={s.plans} />
        <KpiCard icon="alert" tone={s.organizations_without_subscription ? 'red' : 'muted'} label="No subscription" value={s.organizations_without_subscription} />
      </KpiGrid>
      <div className="layout-2">
        <Card title="Subscriptions by status" icon="shield">
          {subTotal === 0 ? <EmptyState icon="shield" title="No subscriptions yet">Assign a plan to an organization to see this chart.</EmptyState>
            : <Donut segments={subs} center={subTotal} sub="subscriptions" />}
        </Card>
        <Card title="E-mail delivery" icon="bell">
          <p>{s.email.configured ? <Badge kind="good">SMTP configured</Badge> : <Badge kind="warn">SMTP not configured</Badge>}</p>
          <dl className="kv"><dt>Pending</dt><dd>{s.email.pending ?? 0}</dd><dt>Sent</dt><dd>{s.email.sent ?? 0}</dd><dt>Failed</dt><dd>{s.email.failed ?? 0}</dd></dl>
        </Card>
      </div>
      <Card title="Recent organizations" icon="building">
        {s.recent_organizations.length === 0 ? <EmptyState icon="building" title="No organizations yet" /> : (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Name</th><th>Created</th><th>Status</th></tr></thead>
            <tbody>{s.recent_organizations.map((o) => (
              <tr key={o.id}><td>{o.name}</td><td>{fmtDate(o.created_at)}</td>
                <td><Badge kind={o.is_active ? 'good' : 'bad'}>{o.is_active ? 'active' : 'suspended'}</Badge></td></tr>))}</tbody>
          </table></div>)}
      </Card>
    </>)
}

// ---------------------------------------------------------------- Organizations
function SuspendModal({ org, onClose, onDone }) {
  const [reason, setReason] = useState('')
  const [confirm, setConfirm] = useState(false)
  const [run, st, clear] = useAction()
  const ok = reason.trim().length >= 3
  const go = async () => {
    const r = await run(() => suspendOrg(org.id, reason.trim()), 'Organization suspended')
    if (r) { onDone(); onClose() }
  }
  return (
    <Modal title={`Suspend ${org.name}`} onClose={onClose}>
      <p className="sub">Suspending blocks every user of this organization from signing in or using the API until it is reactivated.</p>
      <label className="pl-field">Reason (required, at least 3 characters)
        <textarea rows={3} maxLength={500} value={reason} onChange={(e) => { setReason(e.target.value); setConfirm(false) }} />
      </label>
      <ActionStatus st={st} clear={clear} />
      <div className="toolbar">
        {!confirm
          ? <button disabled={!ok} onClick={() => setConfirm(true)}>Suspend…</button>
          : <><span role="alert">Really suspend {org.name}?</span>
            <button className="danger" disabled={st.busy} onClick={go}>{st.busy ? 'Suspending…' : 'Yes, suspend'}</button>
            <button disabled={st.busy} onClick={() => setConfirm(false)}>Cancel</button></>}
      </div>
    </Modal>)
}

function OrgModal({ id, plans, onClose, onChanged }) {
  const d = useAsync(() => orgDetail(id), [id])
  const h = useAsync(() => orgSubscriptions(id), [id])
  const refresh = () => { d.reload(); h.reload(); onChanged() }
  const o = d.data?.organization, sub = d.data?.subscription, u = d.data?.usage
  return (
    <Modal title={o ? `Organization: ${o.name}` : 'Organization'} onClose={onClose}>
      {d.loading && <Loading />}
      <ErrorBox error={d.error} onRetry={d.reload} />
      {o && (
        <>
          <p><Badge kind={o.is_active ? 'good' : 'bad'}>{o.is_active ? 'active' : 'suspended'}</Badge> <span className="sub">{o.slug} · timezone {o.timezone} · created {fmtDate(o.created_at)}</span></p>
          <h4>Usage</h4>
          <div className="stats">
            <Stat label="Cameras" value={`${u.cameras.used} / ${u.cameras.limit}`} />
            <Stat label="Users" value={`${u.users.used} / ${u.users.limit}`} />
            <Stat label="Branches" value={u.branches.limit == null ? `${u.branches.used}` : `${u.branches.used} / ${u.branches.limit}`} />
          </div>
          <h4>Current subscription</h4>
          {sub ? (
            <p><SubBadge s={sub.status} /> <strong>{sub.plan_name}</strong>
              <span className="sub"> · started {fmtDate(sub.started_at)} · expires {fmtDate(sub.expires_at)}
                {sub.trial_ends_at ? ` · trial ends ${fmtDate(sub.trial_ends_at)}` : ''}{sub.notes ? ` · ${sub.notes}` : ''}</span></p>
          ) : <Empty>This organization has no subscription.</Empty>}
          <AssignForm id={id} plans={plans} onDone={refresh} />
          {sub && <RenewForm id={id} onDone={refresh} />}
          {sub && <PaymentsSection id={id} onDone={refresh} />}
          {sub && <SubEditForm key={sub.id + sub.stored_status} id={id} sub={sub} onDone={refresh} />}
          <LimitsForm key={`${o.max_cameras}-${o.max_users}`} id={id} org={o} onDone={refresh} />
          <h4>Subscription history</h4>
          {h.loading && <Loading />}
          <ErrorBox error={h.error} onRetry={h.reload} />
          {h.data && (h.data.length === 0 ? <Empty>No subscription history.</Empty> : (
            <div className="table-wrap"><table className="tbl">
              <thead><tr><th>Plan</th><th>Status</th><th>Started</th><th>Expires</th><th>Notes</th></tr></thead>
              <tbody>{h.data.map((s) => (
                <tr key={s.id}><td>{s.plan_name}</td><td><SubBadge s={s.status} />{s.status !== s.stored_status && <span className="sub"> (stored: {s.stored_status})</span>}</td>
                  <td>{fmtDate(s.started_at)}</td><td>{fmtDate(s.expires_at)}</td><td>{s.notes || '—'}</td></tr>))}</tbody>
            </table></div>))}
        </>)}
    </Modal>)
}

function AssignForm({ id, plans, onDone }) {
  const active = (plans || []).filter((p) => p.is_active)
  const [planId, setPlanId] = useState('')
  const [status, setStatus] = useState('active')
  const [days, setDays] = useState('')
  const [notes, setNotes] = useState('')
  const [run, st, clear] = useAction()
  const submit = async (e) => {
    e.preventDefault()
    const b = { plan_id: planId, status, notes: notes.trim() || null }
    if (status === 'active' && days) b.duration_days = Number(days)
    const r = await run(() => assignSubscription(id, b), 'Plan assigned')
    if (r) { setNotes(''); setDays(''); onDone() }
  }
  return (
    <form className="pl-form" onSubmit={submit} aria-label="Assign plan">
      <h4>Assign plan</h4>
      <p className="sub">Replaces the current subscription (kept as history) and copies the plan's camera/user limits onto the organization.</p>
      <div className="fields">
        <label>Plan
          <select required value={planId} onChange={(e) => setPlanId(e.target.value)}>
            <option value="">Select a plan…</option>
            {active.map((p) => <option key={p.id} value={p.id}>{p.name} ({p.max_cameras} cameras / {p.max_users} users)</option>)}
          </select></label>
        <label>Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}><option value="active">Active</option><option value="trial">Trial (uses plan trial days)</option></select></label>
        {status === 'active' && <label>Duration in days (blank = no expiry)
          <input type="number" min="1" max="3650" value={days} onChange={(e) => setDays(e.target.value)} /></label>}
        <label>Notes<input maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      </div>
      <ActionStatus st={st} clear={clear} />
      <button type="submit" disabled={st.busy || !planId}>{st.busy ? 'Assigning…' : 'Assign plan'}</button>
    </form>)
}

function PaymentsSection({ id, onDone }) {
  const list = useAsync(() => orgPayments(id), [id])
  const [f, setF] = useState({ amount: '', currency: 'USD', method: 'bank_transfer', reference: '', extend: '' })
  const [run, st, clear] = useAction()
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    const b = { amount: Number(f.amount), currency: f.currency.toUpperCase(), method: f.method, reference: f.reference.trim() }
    if (f.extend) b.extend_days = Number(f.extend)
    const r = await run(() => recordPayment(id, b), 'Payment recorded')
    if (r) { setF({ ...f, amount: '', reference: '', extend: '' }); list.reload(); onDone() }
  }
  return (
    <div>
      <h4>Payments (recorded manually)</h4>
      <Notice kind="warn">No payment gateway is connected. Record only money you have actually received (bank transfer, cash, cheque, UPI); nothing is verified or collected here.</Notice>
      {list.loading && !list.data ? <Loading /> : !list.data?.length ? <Empty>No payments recorded.</Empty> : (
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Paid</th><th>Amount</th><th>Method</th><th>Reference</th></tr></thead>
          <tbody>{list.data.map((p) => <tr key={p.id}><td>{fmtDate(p.paid_at)}</td><td>{money(p.amount)} {p.currency}</td><td>{p.method}</td><td>{p.reference}</td></tr>)}</tbody>
        </table></div>)}
      <form className="pl-form" onSubmit={submit} aria-label="Record payment">
        <div className="fields">
          <label>Amount<input type="number" min="0.01" step="0.01" required value={f.amount} onChange={set('amount')} /></label>
          <label>Currency<input maxLength={3} required value={f.currency} onChange={set('currency')} /></label>
          <label>Method<select value={f.method} onChange={set('method')}>{['bank_transfer', 'cash', 'cheque', 'upi', 'other'].map((m) => <option key={m} value={m}>{m}</option>)}</select></label>
          <label>Reference / receipt no.<input required maxLength={255} value={f.reference} onChange={set('reference')} /></label>
          <label>Extend subscription by (days, optional)<input type="number" min="1" max="3650" value={f.extend} onChange={set('extend')} /></label>
        </div>
        <ActionStatus st={st} clear={clear} />
        <button type="submit" disabled={st.busy || !(Number(f.amount) > 0) || !f.reference.trim()}>{st.busy ? 'Recording…' : 'Record payment'}</button>
      </form>
    </div>)
}

function RenewForm({ id, onDone }) {
  const [days, setDays] = useState('30')
  const [run, st, clear] = useAction()
  const submit = async (e) => {
    e.preventDefault()
    const r = await run(() => renewSubscription(id, Number(days)), 'Subscription renewed (active)')
    if (r) onDone()
  }
  return (
    <form className="pl-form" onSubmit={submit} aria-label="Renew subscription">
      <h4>Renew / convert trial to active</h4>
      <div className="fields">
        <label>Extend by (days)<input type="number" min="1" max="3650" value={days} onChange={(e) => setDays(e.target.value)} /></label>
      </div>
      <ActionStatus st={st} clear={clear} />
      <button type="submit" disabled={st.busy || !(Number(days) >= 1)}>{st.busy ? 'Renewing…' : 'Renew'}</button>
    </form>)
}

function SubEditForm({ id, sub, onDone }) {
  const [status, setStatus] = useState(sub.stored_status)
  const [exp, setExp] = useState(toLocalInput(sub.expires_at))
  const [notes, setNotes] = useState(sub.notes || '')
  const [run, st, clear] = useAction()
  const submit = async (e) => {
    e.preventDefault()
    const patch = {}
    if (status !== sub.stored_status) patch.status = status
    if (exp !== toLocalInput(sub.expires_at)) patch.expires_at = exp ? new Date(exp).toISOString() : null
    if (notes !== (sub.notes || '')) patch.notes = notes
    if (!Object.keys(patch).length) { clear(); return }
    const r = await run(() => updateSubscription(id, patch), 'Subscription updated')
    if (r) onDone()
  }
  return (
    <form className="pl-form" onSubmit={submit} aria-label="Edit subscription">
      <h4>Edit current subscription</h4>
      <div className="fields">
        <label>Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            {['active', 'trial', 'expired', 'cancelled', 'suspended'].map((s) => <option key={s} value={s}>{s}</option>)}
          </select></label>
        <label>Expires at (local time; blank = never)<input type="datetime-local" value={exp} onChange={(e) => setExp(e.target.value)} /></label>
        <label>Notes<input maxLength={1000} value={notes} onChange={(e) => setNotes(e.target.value)} /></label>
      </div>
      <ActionStatus st={st} clear={clear} />
      <button type="submit" disabled={st.busy}>{st.busy ? 'Saving…' : 'Save subscription'}</button>
    </form>)
}

function LimitsForm({ id, org, onDone }) {
  const [cams, setCams] = useState(String(org.max_cameras))
  const [users, setUsers] = useState(String(org.max_users))
  const [run, st, clear] = useAction()
  const submit = async (e) => {
    e.preventDefault()
    const patch = {}
    if (Number(cams) !== org.max_cameras) patch.max_cameras = Number(cams)
    if (Number(users) !== org.max_users) patch.max_users = Number(users)
    if (!Object.keys(patch).length) { clear(); return }
    const r = await run(() => updateOrgLimits(id, patch), 'Limits updated')
    if (r) onDone()
  }
  return (
    <form className="pl-form" onSubmit={submit} aria-label="Edit limits">
      <h4>Edit limits</h4>
      <div className="fields">
        <label>Max cameras<input type="number" min="0" max="100000" required value={cams} onChange={(e) => setCams(e.target.value)} /></label>
        <label>Max users<input type="number" min="1" max="100000" required value={users} onChange={(e) => setUsers(e.target.value)} /></label>
      </div>
      <ActionStatus st={st} clear={clear} />
      <button type="submit" disabled={st.busy}>{st.busy ? 'Saving…' : 'Save limits'}</button>
    </form>)
}

const PAGE = 20
function Organizations() {
  const [offset, setOffset] = useState(0)
  const [q, setQ] = useState('')
  const [term, setTerm] = useState('')
  const usage = useAsync(() => platformUsage({ limit: PAGE, offset, q: term || undefined }), [offset, term])
  const plans = useAsync(listPlans, [])
  const [detailId, setDetailId] = useState(null)
  const [suspending, setSuspending] = useState(null)
  const [run, st, clear] = useAction()
  const reactivate = async (o) => {
    if (!window.confirm(`Reactivate ${o.name}?`)) return
    const r = await run(() => reactivateOrg(o.id), `${o.name} reactivated`)
    if (r) usage.reload()
  }
  const items = usage.data?.items || []
  return (
    <>
      <form className="toolbar filterbar" role="search" onSubmit={(e) => { e.preventDefault(); setOffset(0); setTerm(q.trim()) }}>
        <input aria-label="Search organizations" placeholder="Search organization name" maxLength={100} value={q} onChange={(e) => setQ(e.target.value)} />
        <button type="submit">Search</button>
        {term && <button type="button" onClick={() => { setQ(''); setTerm(''); setOffset(0) }}>Clear</button>}
      </form>
      <ActionStatus st={st} clear={clear} />
      {usage.loading && !usage.data && <SkeletonBlock rows={5} label="Loading organizations" />}
      <ErrorBox error={usage.error} onRetry={usage.reload} />
      {plans.error && <ErrorBox error={`Plans could not be loaded: ${plans.error}`} onRetry={plans.reload} />}
      {usage.data && (items.length === 0 ? <EmptyState icon="building" title={term ? `No organizations match “${term}”` : 'No organizations'} /> : (
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Name</th><th>Plan</th><th>Subscription</th><th>Cameras</th><th>Users</th><th>Branches</th><th>State</th><th>Actions</th></tr></thead>
          <tbody>{items.map((o) => (
            <tr key={o.id}>
              <td>{o.name}<div className="sub">{o.slug}</div></td>
              <td>{o.plan || '—'}</td><td><SubBadge s={o.subscription_status} /></td>
              <td>{o.cameras} / {o.max_cameras}</td><td>{o.users} / {o.max_users}</td><td>{o.branches}</td>
              <td><Badge kind={o.is_active ? 'good' : 'bad'}>{o.is_active ? 'active' : 'suspended'}</Badge></td>
              <td className="pl-actions">
                <button onClick={() => setDetailId(o.id)} aria-label={`Details and subscription for ${o.name}`}>Details</button>
                {o.is_active
                  ? <button className="danger" onClick={() => setSuspending(o)} aria-label={`Suspend ${o.name}`}>Suspend</button>
                  : <button disabled={st.busy} onClick={() => reactivate(o)} aria-label={`Reactivate ${o.name}`}>Reactivate</button>}
              </td>
            </tr>))}</tbody>
        </table></div>))}
      {usage.data && <Pager total={usage.data.total} limit={PAGE} offset={offset} onChange={setOffset} />}
      {detailId && <OrgModal id={detailId} plans={plans.data} onClose={() => setDetailId(null)} onChanged={usage.reload} />}
      {suspending && <SuspendModal org={suspending} onClose={() => setSuspending(null)} onDone={usage.reload} />}
    </>)
}

// ---------------------------------------------------------------- Plans
const EMPTY_PLAN = { name: '', tier: 'starter', max_cameras: 10, max_users: 5, max_branches: 1, price_monthly: 0, price_annual: 0, trial_days: 14, features: '', is_active: true }

function PlanForm({ plan, onClose, onDone }) {
  const [f, setF] = useState(plan ? { ...plan, features: (plan.features || []).join('\n') } : EMPTY_PLAN)
  const [run, st, clear] = useAction()
  const set = (k) => (e) => setF((x) => ({ ...x, [k]: e.target.type === 'checkbox' ? e.target.checked : e.target.value }))
  const submit = async (e) => {
    e.preventDefault()
    const b = {
      name: f.name.trim(), tier: f.tier, max_cameras: Number(f.max_cameras), max_users: Number(f.max_users),
      max_branches: Number(f.max_branches), price_monthly: Number(f.price_monthly), price_annual: Number(f.price_annual),
      trial_days: Number(f.trial_days), is_active: !!f.is_active,
      features: String(f.features).split('\n').map((x) => x.trim()).filter(Boolean),
    }
    const r = await run(() => (plan ? updatePlan(plan.id, b) : createPlan(b)), plan ? 'Plan updated' : 'Plan created')
    if (r) { onDone(); onClose() }
  }
  const num = (k, label, min, max, step) => (
    <label>{label}<input type="number" required min={min} max={max} step={step} value={f[k]} onChange={set(k)} /></label>)
  return (
    <Modal title={plan ? `Edit plan: ${plan.name}` : 'New plan'} onClose={onClose}>
      <form onSubmit={submit}>
        <div className="fields">
          <label>Name<input required maxLength={100} value={f.name} onChange={set('name')} /></label>
          <label>Tier
            <select value={f.tier} onChange={set('tier')}>
              {['trial', 'starter', 'professional', 'enterprise'].map((t) => <option key={t} value={t}>{t}</option>)}
            </select></label>
          {num('max_cameras', 'Max cameras', 0, 100000, 1)}
          {num('max_users', 'Max users', 1, 100000, 1)}
          {num('max_branches', 'Max branches', 1, 10000, 1)}
          {num('price_monthly', 'Monthly price', 0, 10000000, 0.01)}
          {num('price_annual', 'Annual price', 0, 100000000, 0.01)}
          {num('trial_days', 'Trial days', 0, 365, 1)}
        </div>
        <label className="pl-field">Features (one per line)
          <textarea rows={5} value={f.features} onChange={set('features')} />
        </label>
        <label className="check"><input type="checkbox" checked={f.is_active} onChange={set('is_active')} /> Active (available for assignment)</label>
        <ActionStatus st={st} clear={clear} />
        <div className="toolbar">
          <button type="submit" disabled={st.busy}>{st.busy ? 'Saving…' : plan ? 'Save plan' : 'Create plan'}</button>
          <button type="button" disabled={st.busy} onClick={onClose}>Cancel</button>
        </div>
      </form>
    </Modal>)
}

function Plans() {
  const { data, error, loading, reload } = useAsync(listPlans, [])
  const [editing, setEditing] = useState(undefined)   // undefined = closed, null = new, object = edit
  const [run, st, clear] = useAction()
  const toggle = async (p) => {
    const r = await run(() => updatePlan(p.id, { is_active: !p.is_active }), p.is_active ? `${p.name} deactivated` : `${p.name} activated`)
    if (r) reload()
  }
  return (
    <>
      <div className="toolbar"><button onClick={() => setEditing(null)}>New plan</button></div>
      <ActionStatus st={st} clear={clear} />
      {loading && !data && <Loading />}
      <ErrorBox error={error} onRetry={reload} />
      {data && (data.length === 0 ? <EmptyState icon="shield" title="No plans yet" action={<button onClick={() => setEditing(null)}>New plan</button>}>Create the first plan to start assigning subscriptions.</EmptyState> : (
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Name</th><th>Tier</th><th>Cameras</th><th>Users</th><th>Branches</th><th>Monthly</th><th>Annual</th><th>Trial</th><th>Subscribers</th><th>State</th><th>Actions</th></tr></thead>
          <tbody>{data.map((p) => (
            <tr key={p.id}>
              <td>{p.name}{p.features.length > 0 && <div className="sub">{p.features.join(' · ')}</div>}</td>
              <td>{p.tier}</td><td>{p.max_cameras}</td><td>{p.max_users}</td><td>{p.max_branches}</td>
              <td>{money(p.price_monthly)}</td><td>{money(p.price_annual)}</td><td>{p.trial_days}d</td><td>{p.subscribers}</td>
              <td><Badge kind={p.is_active ? 'good' : ''}>{p.is_active ? 'active' : 'inactive'}</Badge></td>
              <td className="pl-actions">
                <button onClick={() => setEditing(p)} aria-label={`Edit plan ${p.name}`}>Edit</button>
                <button disabled={st.busy} onClick={() => toggle(p)} aria-label={`${p.is_active ? 'Deactivate' : 'Activate'} plan ${p.name}`}>{p.is_active ? 'Deactivate' : 'Activate'}</button>
              </td>
            </tr>))}</tbody>
        </table></div>))}
      {editing !== undefined && <PlanForm plan={editing} onClose={() => setEditing(undefined)} onDone={reload} />}
    </>)
}

// ---------------------------------------------------------------- Audit log
function Audit() {
  const orgs = useAsync(() => platformUsage({ limit: 200 }), [])
  const [orgId, setOrgId] = useState('')
  const [actionInput, setActionInput] = useState('')
  const [action, setAction] = useState('')
  const [offset, setOffset] = useState(0)
  const log = useAsync(() => platformAudit({ org_id: orgId, action, limit: PAGE * 2, offset }), [orgId, action, offset])
  return (
    <>
      <form className="toolbar" onSubmit={(e) => { e.preventDefault(); setOffset(0); setAction(actionInput.trim()) }}>
        <label className="pl-inline">Organization
          <select value={orgId} onChange={(e) => { setOrgId(e.target.value); setOffset(0) }}>
            <option value="">All organizations</option>
            {(orgs.data?.items || []).map((o) => <option key={o.id} value={o.id}>{o.name}</option>)}
          </select></label>
        <label className="pl-inline">Action prefix
          <input value={actionInput} maxLength={100} placeholder="e.g. platform." onChange={(e) => setActionInput(e.target.value)} /></label>
        <button type="submit">Apply</button>
        {(orgId || action) && <button type="button" onClick={() => { setOrgId(''); setAction(''); setActionInput(''); setOffset(0) }}>Clear</button>}
      </form>
      {orgs.error && <ErrorBox error={`Organization list could not be loaded: ${orgs.error}`} onRetry={orgs.reload} />}
      {log.loading && !log.data && <Loading />}
      <ErrorBox error={log.error} onRetry={log.reload} />
      {log.data && (log.data.items.length === 0 ? <EmptyState icon="audit" title="No audit entries match" /> : (
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>When</th><th>Action</th><th>Resource</th><th>Detail</th><th>IP</th></tr></thead>
          <tbody>{log.data.items.map((a) => (
            <tr key={a.id}><td>{fmtDate(a.created_at)}</td><td>{a.action}</td>
              <td>{a.resource_type || '—'}{a.resource_id ? <div className="sub">{a.resource_id}</div> : null}</td>
              <td>{a.detail || '—'}</td><td>{a.ip_address || '—'}</td></tr>))}</tbody>
        </table></div>))}
      {log.data && <Pager total={log.data.total} limit={PAGE * 2} offset={offset} onChange={setOffset} />}
    </>)
}

// ---------------------------------------------------------------- Legacy cameras
function LegacyCameras() {
  const cams = useAsync(legacyCameras, [])
  const orgs = useAsync(() => platformUsage({ limit: 200 }), [])
  const [org, setOrg] = useState({})
  const [run, st, clear] = useAction()
  const list = orgs.data?.items || orgs.data || []
  const link = async (c) => {
    if (!org[c.legacy_id]) return
    if (await run(() => linkLegacyCamera(org[c.legacy_id], c.legacy_id), `${c.name} linked`)) cams.reload()
  }
  if (cams.loading && !cams.data) return <Loading />
  if (cams.error) return <ErrorBox error={cams.error} onRetry={cams.reload} />
  return (
    <Card title="Cameras from cameras.yaml" icon="camera">
      <p className="sub">Linking makes a camera visible to one organization as a platform camera (seats, occupancy, alerts, analytics). The original connection is not changed and no credential is copied.</p>
      <ActionStatus st={st} clear={clear} />
      {!cams.data?.length ? <EmptyState icon="camera" title="No cameras configured" /> : (
        <div className="table-wrap"><table className="tbl">
          <thead><tr><th>Camera</th><th>Model</th><th>State</th><th>Linked to</th><th>Link to organization</th></tr></thead>
          <tbody>{cams.data.map((c) => (
            <tr key={c.legacy_id}><td>{c.name} <span className="sub">({c.legacy_id})</span></td><td>{c.model}</td>
              <td><Badge kind={c.state === 'LIVE' ? 'good' : 'warn'}>{c.state}</Badge></td>
              <td>{c.organization_name || '—'}</td>
              <td>{c.organization_id ? '—' : (
                <span className="pg-actions">
                  <select aria-label={`Organization for ${c.legacy_id}`} value={org[c.legacy_id] || ''} onChange={(e) => setOrg({ ...org, [c.legacy_id]: e.target.value })}>
                    <option value="">Select…</option>{list.map((o) => <option key={o.id || o.organization_id} value={o.id || o.organization_id}>{o.name || o.organization_name}</option>)}
                  </select>
                  <button disabled={st.busy || !org[c.legacy_id]} onClick={() => link(c)}>Link</button></span>)}</td></tr>))}</tbody>
        </table></div>)}
    </Card>)
}

// ---------------------------------------------------------------- Page
const TABS = [['overview', 'Overview'], ['orgs', 'Organizations'], ['plans', 'Plans'], ['cameras', 'Legacy cameras'], ['audit', 'Audit log']]

export default function SuperAdminPage({ user }) {
  const [tab, setTab] = useState('overview')
  if (!can(user, 'platform.manage')) return <div className="banner" role="alert">You do not have permission to view the platform console.</div>
  return (
    <div className="platform">
      <PageHeader icon="shield" title="Platform administration" crumbs={['Super Admin']} subtitle="Organizations, subscriptions, plans and platform health." />
      <div className="sub-tabs" role="tablist" aria-label="Platform sections">
        {TABS.map(([k, l]) => (
          <button key={k} role="tab" aria-selected={tab === k} className={tab === k ? 'active' : ''} onClick={() => setTab(k)}>{l}</button>))}
      </div>
      <div role="tabpanel">
        {tab === 'overview' && <Overview />}
        {tab === 'orgs' && <Organizations />}
        {tab === 'plans' && <Plans />}
        {tab === 'cameras' && <LegacyCameras />}
        {tab === 'audit' && <Audit />}
      </div>
    </div>)
}
