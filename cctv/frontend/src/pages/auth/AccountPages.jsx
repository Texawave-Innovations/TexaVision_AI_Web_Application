import { useState } from 'react'
import { changePassword, resetPassword } from '../../lib/saasApi.js'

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

// Signed-in users change their own password; all their other sessions are signed out.
export function AccountPage() {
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
  return (
    <form className="panel auth" onSubmit={submit} aria-label="Change password">
      <h1 className="page-title">Change password</h1>
      <label>Current password<input type="password" value={cur} onChange={(e) => setCur(e.target.value)} required autoComplete="current-password" /></label>
      <label>New password (at least 10 characters)<input type="password" value={pw} onChange={(e) => setPw(e.target.value)} required minLength={10} autoComplete="new-password" /></label>
      <label>Repeat new password<input type="password" value={pw2} onChange={(e) => setPw2(e.target.value)} required minLength={10} autoComplete="new-password" /></label>
      {err && <div className="banner" role="alert">{err}</div>}
      {msg && <div className="result good" role="status">{msg}</div>}
      <button type="submit" disabled={busy || !cur || !strong(pw)}>{busy ? 'Saving…' : 'Change password'}</button>
    </form>)
}
