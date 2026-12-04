import { useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Modal, Pager, fmtDate, roleLabel, useAction, useAsync } from '../../components/ui.jsx'
import { createEmployee, createUser, listEmployees, listPermissions, listRoles, listStructure, listUsers, setRolePermissions, updateEmployee, updateUser } from '../../lib/api/org.js'
import '../organization/pages.css'

const LIMIT = 25
const ROLE_LABEL = roleLabel
const ASSIGNABLE = ['company_admin', 'manager', 'team_lead', 'employee', 'viewer']
const nn = (v) => (typeof v === 'string' ? v.trim() : v) || null

function EmployeeForm({ item, lists, onClose, onDone }) {
  const [f, setF] = useState({ employee_code: item?.employee_code || '', full_name: item?.full_name || '', email: item?.email || '', phone: item?.phone || '',
    job_title: item?.job_title || '', branch_id: item?.branch_id || '', department_id: item?.department_id || '', team_id: item?.team_id || '' })
  const [run, st, clear] = useAction()
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const sel = (k, label, rows) => (
    <label>{label}<select value={f[k]} onChange={set(k)}><option value="">— none —</option>
      {rows.map((r) => <option key={r.id} value={r.id}>{r.name}</option>)}</select></label>)
  const submit = async (e) => {
    e.preventDefault()
    const d = { employee_code: f.employee_code.trim(), full_name: f.full_name.trim(), email: nn(f.email), phone: nn(f.phone), job_title: nn(f.job_title),
      branch_id: f.branch_id || null, department_id: f.department_id || null, team_id: f.team_id || null }
    if (await run(() => (item ? updateEmployee(item.id, d) : createEmployee(d)))) onDone(`Employee ${item ? 'updated' : 'created'}`)
  }
  return (
    <Modal title={item ? 'Edit employee' : 'New employee'} onClose={onClose}>
      <form className="pg-form" onSubmit={submit}>
        <label>Employee code<input value={f.employee_code} onChange={set('employee_code')} required maxLength={64} autoFocus /></label>
        <label>Full name<input value={f.full_name} onChange={set('full_name')} required maxLength={255} /></label>
        <label>Email<input type="email" value={f.email} onChange={set('email')} /></label>
        <label>Phone<input value={f.phone} onChange={set('phone')} maxLength={32} /></label>
        <label>Job title<input value={f.job_title} onChange={set('job_title')} maxLength={255} /></label>
        {sel('branch_id', 'Branch', lists.branches)}{sel('department_id', 'Department', lists.departments)}{sel('team_id', 'Team', lists.teams)}
        <ActionStatus st={{ ...st, ok: null }} clear={clear} />
        <div className="pg-actions"><button type="submit" disabled={st.busy || !f.employee_code.trim() || !f.full_name.trim()}>{st.busy ? 'Saving…' : 'Save'}</button></div>
      </form>
    </Modal>)
}

function Employees({ canManage, canStructure }) {
  const [filters, setFilters] = useState({ q: '', is_active: '' })
  const [applied, setApplied] = useState(filters)
  const [offset, setOffset] = useState(0)
  const { data, error, loading, reload } = useAsync(() => listEmployees({ ...applied, limit: LIMIT, offset }), [applied, offset])
  const lists = useAsync(async () => {
    if (!canStructure) return { branches: [], departments: [], teams: [] }
    const [branches, departments, teams] = await Promise.all(['branches', 'departments', 'teams'].map(listStructure))
    return { branches, departments, teams }
  }, [canStructure])
  const [edit, setEdit] = useState(null)
  const [run, st, clear] = useAction()
  const [msg, setMsg] = useState('')
  const nameOf = (k, id) => (lists.data?.[k] || []).find((r) => r.id === id)?.name || '—'
  const toggle = async (e) => { setMsg(''); if (await run(() => updateEmployee(e.id, { is_active: !e.is_active }), `${e.full_name} ${e.is_active ? 'deactivated' : 'activated'}`)) reload() }
  const search = (e) => { e.preventDefault(); setOffset(0); setApplied(filters) }
  return (
    <section className="panel" aria-label="Employees">
      <form className="toolbar" onSubmit={search} role="search">
        <input aria-label="Search employees" placeholder="Search name or code" value={filters.q} onChange={(e) => setFilters({ ...filters, q: e.target.value })} maxLength={100} />
        <select aria-label="Status filter" value={filters.is_active} onChange={(e) => setFilters({ ...filters, is_active: e.target.value })}>
          <option value="">All statuses</option><option value="true">Active</option><option value="false">Inactive</option></select>
        <button type="submit">Search</button>
        {canManage && <button type="button" style={{ marginLeft: 'auto' }} onClick={() => { setMsg(''); clear(); setEdit('new') }}>Add employee</button>}
      </form>
      {loading && !data ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} />
        : !data?.items.length ? <Empty>No employees found.</Empty> : (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Code</th><th>Name</th><th>Email</th><th>Title</th><th>Department</th><th>Status</th>{canManage && <th>Actions</th>}</tr></thead>
            <tbody>{data.items.map((e) => (
              <tr key={e.id}><td>{e.employee_code}</td><td>{e.full_name}</td><td>{e.email || '—'}</td><td>{e.job_title || '—'}</td>
                <td>{nameOf('departments', e.department_id)}</td>
                <td><Badge kind={e.is_active ? 'good' : 'bad'}>{e.is_active ? 'Active' : 'Inactive'}</Badge></td>
                {canManage && <td><div className="pg-actions"><button onClick={() => { setMsg(''); clear(); setEdit(e) }}>Edit</button>
                  <button disabled={st.busy} onClick={() => toggle(e)}>{e.is_active ? 'Deactivate' : 'Activate'}</button></div></td>}
              </tr>))}</tbody></table></div>)}
      {data && <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      <ActionStatus st={st} clear={clear} />
      {msg && <div className="result good" role="status">{msg}</div>}
      {edit && <EmployeeForm item={edit === 'new' ? null : edit} lists={lists.data || { branches: [], departments: [], teams: [] }} onClose={() => setEdit(null)}
        onDone={(m) => { setEdit(null); setMsg(m); reload() }} />}
    </section>)
}

function UserForm({ item, self, onClose, onDone }) {
  const [f, setF] = useState({ email: item?.email || '', password: '', full_name: item?.full_name || '', role: item?.role || 'employee' })
  const [run, st, clear] = useAction()
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })
  const submit = async (e) => {
    e.preventDefault()
    const ok = item ? await run(() => updateUser(item.id, { full_name: f.full_name.trim(), ...(self ? {} : { role: f.role }) }))
      : await run(() => createUser({ email: f.email.trim(), password: f.password, full_name: f.full_name.trim(), role: f.role }))
    if (ok) onDone(`User ${item ? 'updated' : 'created'}`)
  }
  return (
    <Modal title={item ? 'Edit user' : 'New user'} onClose={onClose}>
      <form className="pg-form" onSubmit={submit}>
        <label>Full name<input value={f.full_name} onChange={set('full_name')} required maxLength={255} autoFocus /></label>
        <label>Email<input type="email" value={f.email} onChange={set('email')} required disabled={!!item} /></label>
        {!item && <label>Password<input type="password" value={f.password} onChange={set('password')} required minLength={8} autoComplete="new-password" /></label>}
        <label>Role<select value={f.role} onChange={set('role')} disabled={self}>
          {ASSIGNABLE.map((r) => <option key={r} value={r}>{ROLE_LABEL(r)}</option>)}</select></label>
        {self && <p className="sub">You cannot change the role of your own account.</p>}
        <ActionStatus st={{ ...st, ok: null }} clear={clear} />
        <div className="pg-actions"><button type="submit" disabled={st.busy || !f.full_name.trim()}>{st.busy ? 'Saving…' : 'Save'}</button></div>
      </form>
    </Modal>)
}

function Users({ canManage, me }) {
  const [offset, setOffset] = useState(0)
  const { data, error, loading, reload } = useAsync(() => listUsers({ limit: LIMIT, offset }), [offset])
  const [edit, setEdit] = useState(null)
  const [run, st, clear] = useAction()
  const [msg, setMsg] = useState('')
  const toggle = async (u) => { setMsg(''); if (await run(() => updateUser(u.id, { is_active: !u.is_active }), `${u.full_name} ${u.is_active ? 'deactivated' : 'activated'}`)) reload() }
  return (
    <section className="panel" aria-label="Users">
      <div className="toolbar"><h3 style={{ margin: 0 }}>Users</h3>
        {canManage && <button style={{ marginLeft: 'auto' }} onClick={() => { setMsg(''); clear(); setEdit('new') }}>Add user</button>}</div>
      {loading && !data ? <Loading /> : error ? <ErrorBox error={error} onRetry={reload} />
        : !data?.items.length ? <Empty>No users found.</Empty> : (
          <div className="table-wrap"><table className="tbl">
            <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>Last login</th><th>Status</th>{canManage && <th>Actions</th>}</tr></thead>
            <tbody>{data.items.map((u) => (
              <tr key={u.id}><td>{u.full_name}{u.id === me && ' (you)'}</td><td>{u.email}</td><td>{ROLE_LABEL(u.role)}</td><td>{fmtDate(u.last_login)}</td>
                <td><Badge kind={u.is_active ? 'good' : 'bad'}>{u.is_active ? 'Active' : 'Inactive'}</Badge></td>
                {canManage && <td><div className="pg-actions"><button onClick={() => { setMsg(''); clear(); setEdit(u) }}>Edit</button>
                  <button disabled={st.busy || u.id === me} title={u.id === me ? 'You cannot deactivate yourself' : undefined} onClick={() => toggle(u)}>{u.is_active ? 'Deactivate' : 'Activate'}</button></div></td>}
              </tr>))}</tbody></table></div>)}
      {data && <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      <ActionStatus st={st} clear={clear} />
      {msg && <div className="result good" role="status">{msg}</div>}
      {edit && <UserForm item={edit === 'new' ? null : edit} self={edit !== 'new' && edit.id === me} onClose={() => setEdit(null)} onDone={(m) => { setEdit(null); setMsg(m); reload() }} />}
    </section>)
}

function Roles({ canManage }) {
  const { data, error, loading, reload } = useAsync(() => Promise.all([listRoles(), listPermissions()]), [])
  const [sel, setSel] = useState('')
  const [draft, setDraft] = useState(null)
  const [run, st, clear] = useAction()
  if (loading && !data) return <section className="panel"><Loading /></section>
  if (error) return <section className="panel"><ErrorBox error={error} onRetry={reload} /></section>
  const [roles, catalog] = data
  const role = roles.find((r) => r.role === sel) || roles[0]
  if (!role) return <section className="panel"><Empty>No roles available.</Empty></section>
  const editable = canManage && !role.locked
  const cur = draft && draft.role === role.role ? draft.set : new Set(role.permissions)
  const dirty = cur.size !== role.permissions.length || role.permissions.some((p) => !cur.has(p))
  const toggle = (code) => { const s = new Set(cur); s.has(code) ? s.delete(code) : s.add(code); setDraft({ role: role.role, set: s }) }
  const save = async () => { if (await run(() => setRolePermissions(role.role, [...cur]), `Permissions for ${ROLE_LABEL(role.role)} saved`)) { setDraft(null); reload() } }
  return (
    <section className="panel" aria-label="Roles">
      <div className="toolbar"><label>Role
        <select value={role.role} onChange={(e) => { setSel(e.target.value); setDraft(null); clear() }}>
          {roles.map((r) => <option key={r.role} value={r.role}>{ROLE_LABEL(r.role)}{r.locked ? ' (locked)' : ''}</option>)}</select></label>
        {role.locked && <Badge kind="warn">Locked - read only</Badge>}</div>
      <div className="pg-perms">
        {catalog.map((p) => (
          <label key={p.code} className="check" title={p.description}>
            <input type="checkbox" checked={cur.has(p.code)} disabled={!editable || st.busy} onChange={() => toggle(p.code)} />
            <span>{p.code} <span className="sub">- {p.description}</span></span></label>))}
      </div>
      {editable && <div className="toolbar"><button disabled={st.busy || !dirty} onClick={save}>{st.busy ? 'Saving…' : 'Save permissions'}</button>
        <button disabled={st.busy || !dirty} onClick={() => setDraft(null)}>Reset</button></div>}
      {!canManage && <p className="sub">You need the roles.manage permission to edit roles.</p>}
      <ActionStatus st={st} clear={clear} />
    </section>)
}

export default function PeoplePage({ user, permissions }) {
  const perms = permissions || user?.permissions || []
  const has = (p) => perms.includes(p)
  const tabs = [has('employees.read') && 'employees', has('users.read') && 'users', has('users.read') && 'roles'].filter(Boolean)
  const [tab, setTab] = useState(tabs[0])
  if (!tabs.length) return <section className="panel"><Empty>You do not have permission to view people.</Empty></section>
  const active = tabs.includes(tab) ? tab : tabs[0]
  const me = user?.user?.id || user?.id
  return (
    <div>
      <h1 className="page-title">People</h1>
      <div className="sub-tabs pg-tabs" role="tablist">
        {tabs.map((t) => <button key={t} role="tab" aria-selected={active === t} className={active === t ? 'active' : ''} onClick={() => setTab(t)}>{t[0].toUpperCase() + t.slice(1)}</button>)}
      </div>
      {active === 'employees' && <Employees canManage={has('employees.manage')} canStructure={has('structure.read')} />}
      {active === 'users' && <Users canManage={has('users.manage')} me={me} />}
      {active === 'roles' && <Roles canManage={has('roles.manage')} />}
    </div>)
}
