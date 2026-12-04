import { useEffect, useMemo, useState } from 'react'
import { ActionStatus, Badge, Empty, ErrorBox, Loading, Modal, Pager, fmtDate, roleLabel, useAction, useAsync } from '../../components/ui.jsx'
import { createEmployee, createUser, listEmployees, listPermissions, listRoles, listStructure, listUsers, setRolePermissions, updateEmployee, updateUser } from '../../lib/api/org.js'
import { Card, EmptyState, ErrorState, Icon, KpiCard, KpiGrid, PageHeader, SearchBox, Segmented, SkeletonBlock, StatusDot } from '../../components/kit.jsx'
import '../organization/pages.css'
import './people.css'

const initials = (n) => (n || '?').trim().split(/\s+/).slice(0, 2).map((w) => w[0]).join('').toUpperCase()
const Avatar = ({ name }) => <span className="avatar sm" aria-hidden="true">{initials(name)}</span>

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
  const [q, setQ] = useState('')
  const [dq, setDq] = useState('')
  const [status, setStatus] = useState('')
  const [offset, setOffset] = useState(0)
  useEffect(() => { const t = setTimeout(() => { setDq(q.trim()); setOffset(0) }, 300); return () => clearTimeout(t) }, [q])
  const { data, error, loading, reload } = useAsync(() => listEmployees({ q: dq, is_active: status, limit: LIMIT, offset }), [dq, status, offset])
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
  const filtered = !!(dq || status)
  return (
    <Card title="Employees" subtitle={data ? `${data.total} ${filtered ? 'match' : 'total'}` : undefined} icon="users" label="Employees"
      actions={<>
        <SearchBox value={q} onChange={setQ} placeholder="Search name or code" label="Search employees" />
        <Segmented label="Status filter" value={status} onChange={(v) => { setStatus(v); setOffset(0) }} options={[['', 'All'], ['true', 'Active'], ['false', 'Inactive']]} />
        {canManage && <button className="primary" onClick={() => { setMsg(''); clear(); setEdit('new') }}><Icon name="plus" size={15} /> Add employee</button>}
      </>}>
      {error ? <ErrorState error={error} onRetry={reload} />
        : loading && !data ? <SkeletonBlock rows={5} label="Loading employees" />
          : !data?.items.length ? <EmptyState icon="users" title={filtered ? 'No employees match' : 'No employees yet'} action={filtered ? <button onClick={() => { setQ(''); setStatus('') }}>Clear filters</button> : canManage && <button onClick={() => setEdit('new')}>Add employee</button>}>
            {filtered ? 'Try a different search or status.' : 'Add employees to assign them to branches, departments and teams.'}</EmptyState> : (
            <div className="table-wrap"><table className="tbl">
              <thead><tr><th>Employee</th><th>Code</th><th>Job title</th><th>Department</th><th>Team</th><th>Status</th>{canManage && <th>Actions</th>}</tr></thead>
              <tbody>{data.items.map((e) => (
                <tr key={e.id}>
                  <td><div className="person"><Avatar name={e.full_name} /><div><strong>{e.full_name}</strong><div className="sub">{e.email || 'no e-mail'}</div></div></div></td>
                  <td className="mono">{e.employee_code}</td><td>{e.job_title || '—'}</td>
                  <td>{nameOf('departments', e.department_id)}</td><td>{nameOf('teams', e.team_id)}</td>
                  <td><StatusDot tone={e.is_active ? 'green' : 'red'} label={e.is_active ? 'Active' : 'Inactive'} /></td>
                  {canManage && <td><div className="pg-actions"><button onClick={() => { setMsg(''); clear(); setEdit(e) }}><Icon name="edit" size={14} /> Edit</button>
                    <button disabled={st.busy} onClick={() => toggle(e)}>{e.is_active ? 'Deactivate' : 'Activate'}</button></div></td>}
                </tr>))}</tbody></table></div>)}
      {data && <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      <ActionStatus st={st} clear={clear} />
      {msg && <div className="result good" role="status">{msg}</div>}
      {edit && <EmployeeForm item={edit === 'new' ? null : edit} lists={lists.data || { branches: [], departments: [], teams: [] }} onClose={() => setEdit(null)}
        onDone={(m) => { setEdit(null); setMsg(m); reload() }} />}
    </Card>)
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
  const [q, setQ] = useState('')
  const [role, setRole] = useState('all')
  const toggle = async (u) => { setMsg(''); if (await run(() => updateUser(u.id, { is_active: !u.is_active }), `${u.full_name} ${u.is_active ? 'deactivated' : 'activated'}`)) reload() }
  const items = data?.items || []
  const shown = items.filter((u) => (role === 'all' || u.role === role) && `${u.full_name} ${u.email}`.toLowerCase().includes(q.trim().toLowerCase()))
  const roles = useMemo(() => [...new Set(items.map((u) => u.role))], [items])
  return (
    <Card title="Users" subtitle={data ? `${data.total} user(s) can sign in` : undefined} icon="user" label="Users"
      actions={<>
        <SearchBox value={q} onChange={setQ} placeholder="Search name or e-mail" label="Search users" />
        {roles.length > 1 && <Segmented label="Role filter" value={role} onChange={setRole} options={[['all', 'All roles'], ...roles.map((r) => [r, ROLE_LABEL(r)])]} />}
        {canManage && <button className="primary" onClick={() => { setMsg(''); clear(); setEdit('new') }}><Icon name="plus" size={15} /> Add user</button>}
      </>}>
      {error ? <ErrorState error={error} onRetry={reload} />
        : loading && !data ? <SkeletonBlock rows={5} label="Loading users" />
          : !items.length ? <EmptyState icon="user" title="No users found" />
            : !shown.length ? <EmptyState icon="search" title="No users match" action={<button onClick={() => { setQ(''); setRole('all') }}>Clear filters</button>} /> : (
              <div className="table-wrap"><table className="tbl">
                <thead><tr><th>User</th><th>Role</th><th>Last login</th><th>Status</th>{canManage && <th>Actions</th>}</tr></thead>
                <tbody>{shown.map((u) => (
                  <tr key={u.id}>
                    <td><div className="person"><Avatar name={u.full_name} /><div><strong>{u.full_name}{u.id === me && <span className="you"> you</span>}</strong><div className="sub">{u.email}</div></div></div></td>
                    <td><span className="chip2"><Icon name="shield" size={12} />{ROLE_LABEL(u.role)}</span></td><td>{fmtDate(u.last_login)}</td>
                    <td><StatusDot tone={u.is_active ? 'green' : 'red'} label={u.is_active ? 'Active' : 'Inactive'} /></td>
                    {canManage && <td><div className="pg-actions"><button onClick={() => { setMsg(''); clear(); setEdit(u) }}><Icon name="edit" size={14} /> Edit</button>
                      <button disabled={st.busy || u.id === me} title={u.id === me ? 'You cannot deactivate yourself' : undefined} onClick={() => toggle(u)}>{u.is_active ? 'Deactivate' : 'Activate'}</button></div></td>}
                  </tr>))}</tbody></table></div>)}
      {data && <Pager total={data.total} limit={LIMIT} offset={offset} onChange={setOffset} />}
      <ActionStatus st={st} clear={clear} />
      {msg && <div className="result good" role="status">{msg}</div>}
      {edit && <UserForm item={edit === 'new' ? null : edit} self={edit !== 'new' && edit.id === me} onClose={() => setEdit(null)} onDone={(m) => { setEdit(null); setMsg(m); reload() }} />}
    </Card>)
}

function Roles({ canManage }) {
  const { data, error, loading, reload } = useAsync(() => Promise.all([listRoles(), listPermissions()]), [])
  const [sel, setSel] = useState('')
  const [draft, setDraft] = useState(null)
  const [run, st, clear] = useAction()
  if (error) return <Card title="Roles & permissions" icon="shield"><ErrorState error={error} onRetry={reload} /></Card>
  if (loading && !data) return <Card title="Roles & permissions" icon="shield"><SkeletonBlock rows={5} /></Card>
  const [roles, catalog] = data
  const role = roles.find((r) => r.role === sel) || roles[0]
  if (!role) return <Card title="Roles & permissions" icon="shield"><EmptyState icon="shield" title="No roles available" /></Card>
  const editable = canManage && !role.locked
  const cur = draft && draft.role === role.role ? draft.set : new Set(role.permissions)
  const dirty = cur.size !== role.permissions.length || role.permissions.some((p) => !cur.has(p))
  const toggle = (code) => { const s = new Set(cur); s.has(code) ? s.delete(code) : s.add(code); setDraft({ role: role.role, set: s }) }
  const toggleGroup = (codes, on) => { const s = new Set(cur); codes.forEach((c) => (on ? s.add(c) : s.delete(c))); setDraft({ role: role.role, set: s }) }
  const save = async () => { if (await run(() => setRolePermissions(role.role, [...cur]), `Permissions for ${ROLE_LABEL(role.role)} saved`)) { setDraft(null); reload() } }
  const groups = {}
  for (const p of catalog) (groups[p.code.split('.')[0]] ||= []).push(p)
  return (
    <div className="roles-layout">
      <Card title="Roles" icon="shield" label="Role list">
        <ul className="role-list">{roles.map((r) => (
          <li key={r.role}><button className={r.role === role.role ? 'on' : ''} onClick={() => { setSel(r.role); setDraft(null); clear() }} aria-pressed={r.role === role.role}>
            <strong>{ROLE_LABEL(r.role)}</strong><small>{r.permissions.length} permission(s){r.locked ? ' · locked' : ''}</small></button></li>))}</ul>
      </Card>
      <Card title={`${ROLE_LABEL(role.role)} permissions`} icon="key" label="Roles"
        subtitle={role.locked ? 'This role is locked and read-only.' : `${cur.size} of ${catalog.length} permissions enabled`}
        actions={editable && <><button disabled={st.busy || !dirty} onClick={() => setDraft(null)}>Reset</button><button className="primary" disabled={st.busy || !dirty} onClick={save}>{st.busy ? 'Saving…' : 'Save permissions'}</button></>}>
        <label className="sr-only">Role
          <select value={role.role} onChange={(e) => { setSel(e.target.value); setDraft(null); clear() }}>
            {roles.map((r) => <option key={r.role} value={r.role}>{ROLE_LABEL(r.role)}{r.locked ? ' (locked)' : ''}</option>)}</select></label>
        <div className="perm-groups">
          {Object.entries(groups).map(([g, list]) => {
            const codes = list.map((p) => p.code), on = codes.filter((c) => cur.has(c)).length
            return (
              <fieldset key={g} className="perm-group"><legend>{g.replace(/_/g, ' ')} <small>{on}/{codes.length}</small></legend>
                {editable && <button type="button" className="link" onClick={() => toggleGroup(codes, on !== codes.length)}>{on === codes.length ? 'Clear all' : 'Select all'}</button>}
                {list.map((p) => (
                  <label key={p.code} className="check" title={p.description}>
                    <input type="checkbox" checked={cur.has(p.code)} disabled={!editable || st.busy} onChange={() => toggle(p.code)} />
                    <span>{p.code.split('.').slice(1).join('.')} <span className="sub">{p.description}</span></span></label>))}
              </fieldset>)
          })}
        </div>
        {!canManage && <p className="sub">You need the roles.manage permission to edit roles.</p>}
        <ActionStatus st={st} clear={clear} />
      </Card>
    </div>)
}

export default function PeoplePage({ user, permissions }) {
  const perms = permissions || user?.permissions || []
  const has = (p) => perms.includes(p)
  const tabs = [has('employees.read') && 'employees', has('users.read') && 'users', has('users.read') && 'roles'].filter(Boolean)
  const [tab, setTab] = useState(tabs[0])
  const emp = useAsync(() => (has('employees.read') ? listEmployees({ limit: 1 }) : Promise.resolve(null)), [])
  const usr = useAsync(() => (has('users.read') ? listUsers({ limit: 1 }) : Promise.resolve(null)), [])
  if (!tabs.length) return <div><PageHeader icon="users" title="People" crumbs={['Administration']} /><EmptyState icon="shield" title="Permission required">You do not have permission to view people.</EmptyState></div>
  const active = tabs.includes(tab) ? tab : tabs[0]
  const me = user?.user?.id || user?.id
  const label = { employees: 'Employees', users: 'Users', roles: 'Roles' }
  return (
    <div className="people">
      <PageHeader icon="users" title="People" crumbs={['Administration', label[active]]} subtitle="Employees, sign-in users and what each role is allowed to do."
        actions={<Segmented tabs label="Section" value={active} onChange={setTab} options={tabs.map((t) => [t, label[t]])} />} />
      <KpiGrid>
        {has('employees.read') && <KpiCard icon="users" tone="cyan" label="Employees" value={emp.data ? emp.data.total : null} loading={emp.loading && !emp.data} />}
        {has('users.read') && <KpiCard icon="user" tone="blue" label="Platform users" value={usr.data ? usr.data.total : null} loading={usr.loading && !usr.data} />}
      </KpiGrid>
      {active === 'employees' && <Employees canManage={has('employees.manage')} canStructure={has('structure.read')} />}
      {active === 'users' && <Users canManage={has('users.manage')} me={me} />}
      {active === 'roles' && <Roles canManage={has('roles.manage')} />}
    </div>)
}
