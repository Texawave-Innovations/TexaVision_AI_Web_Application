import { useState } from 'react'
import { changePassword, resetPassword } from '../../lib/saasApi.js'
import { Card, Icon, PageHeader, Progress, StatusDot } from '../../components/kit.jsx'
import { fmtDate, roleLabel } from '../../components/ui.jsx'
import './account.css'

const checks = (p) => [['At least 10 characters', p.length >= 10], ['Contains a letter', /[A-Za-z]/.test(p)], ['Contains a number', /\d/.test(p)], ['Contains an upper-case letter', /[A-Z]/.test(p)]]

const strong = (p) => p.length >= 10

// Opened from the e-mailed link: #/reset-password?token=...
export function ResetPasswordPage({ token, onDone }) {
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault(); setErr(null)
    if (pw !== pw2) { setErr('The two passwords do not match'); return }
    setBusy(true)
    try { await resetPassword(token, pw); setMsg('Password updated. You can sign in now.') } catch (x) { setErr(x.message) }
    setBusy(false)
  }
  return (
    <form className="panel auth" onSubmit={submit} aria-label="Reset password">
      <h1 className="page-title">Choose a new password</h1>
      {!token && <div className="banner" role="alert">This link is incomplete. Open the link from the e-mail again.</div>}
      {msg ? <><div className="result good" role="status">{msg}</div><button type="button" onClick={onDone}>Go to sign in</button></> : <>
        <label>New password (at least 10 characters)<input type="password" value={pw} onChange={(e) => setPw(e.target.value)} required minLength={10} autoComplete="new-password" /></label>
        <label>Repeat new password<input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} required minLength={10} autoComplete="new-password" /></label>
        {err && <div className="banner" role="alert">{err}</div>}
        <button type="submit" disabled={busy || !token || !strong(pw)}>{busy ? 'Saving…' : 'Set new password'}</button></>}
    </form>)
}

// Profile + change password (password change signs out every other session).
export function AccountPage({ user, onSignOut }) {
  const u = user?.user || {}
  const [cur, setCur] = useState('')
  const [pw, setPw] = useState('')
  const [pw2, setPw2] = useState('')
  const [msg, setMsg] = useState(null)
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const submit = async (e) => {
    e.preventDefault(); setErr(null); setMsg(null)
    if (pw !== pw2) { setErr('The two new passwords do not match'); return }
    setBusy(true)
    try { await changePassword(cur, pw); setMsg('Password changed. Your other sessions were signed out.'); setCur(''); setPw(''); setPw2('') } catch (x) { setErr(x.message) }
    setBusy(false)
  }
  const rules = checks(pw), score = rules.filter(([, ok]) => ok).length
  const perms = user?.permissions || []
  return (
    <div className="account">
      <PageHeader icon="user" title="Account" crumbs={['Account']} subtitle="Your profile, security and session." actions={onSignOut && <button onClick={onSignOut}>Sign out</button>} />
      <div className="layout-2 acc-grid">
        <div className="stack-gap">
          <Card title="Profile" icon="user" label="Profile">
            <div className="acc-id"><span className="avatar lg" aria-hidden="true">{(u.full_name || '?').slice(0, 1).toUpperCase()}</span>
              <div><strong>{u.full_name}</strong><div className="sub">{u.email}</div></div></div>
            <dl className="kv">
              <dt>Role</dt><dd>{roleLabel(u.role)}</dd>
              <dt>Organization</dt><dd>{user?.organization_name || 'Platform (no organization)'}</dd>
              <dt>Status</dt><dd><StatusDot tone={u.is_active === false ? 'red' : 'green'} label={u.is_active === false ? 'Inactive' : 'Active'} /></dd>
              <dt>Last sign-in</dt><dd>{u.last_login ? fmtDate(u.last_login) : '—'}</dd>
              <dt>Permissions</dt><dd>{perms.length}</dd>
            </dl>
          </Card>
          <Card title="Your permissions" icon="shield" subtitle="Granted by your role" label="Permissions">
            {perms.length === 0 ? <p className="sub">No permissions.</p> : <div className="chips">{perms.map((p) => <span key={p} className="chip2">{p}</span>)}</div>}
          </Card>
        </div>
        <Card title="Change password" icon="key" subtitle="You will stay signed in here; every other session is signed out." label="Change password">
          <form className="acc-form" onSubmit={submit} aria-label="Change password">
            <label>Current password<input type="password" value={cur} onChange={(e) => setCur(e.target.value)} required autoComplete="current-password" /></label>
            <label>New password (at least 10 characters)<input type="password" value={pw} onChange={(e) => setPw(e.target.value)} required minLength={10} autoComplete="new-password" /></label>
            {pw && <div className="pw-meter"><Progress value={score} max={4} tone={score >= 4 ? 'green' : score >= 3 ? 'amber' : 'red'} label="Password strength" />
              <ul>{rules.map(([t, ok]) => <li key={t} className={ok ? 'ok' : ''}><Icon name={ok ? 'check' : 'x'} size={12} />{t}</li>)}</ul></div>}
            <label>Repeat new password<input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} required minLength={10} autoComplete="new-password" /></label>
            {pw2 && pw !== pw2 && <div className="sub warn">Passwords do not match yet.</div>}
            {err && <div className="banner" role="alert">{err}</div>}
            {msg && <div className="result good" role="status">{msg}</div>}
            <button type="submit" disabled={busy || !cur || !strong(pw)}>{busy ? 'Saving…' : 'Change password'}</button>
          </form>
        </Card>
      </div>
    </div>)
}
