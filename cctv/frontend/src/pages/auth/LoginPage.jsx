import { useState } from 'react'
import { login, register } from '../../lib/saasApi.js'

export default function LoginPage({ onDone }) {
  const [mode, setMode] = useState('login')
  const [f, setF] = useState({ company_name: '', full_name: '', email: '', password: '' })
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr(null)
    try {
      if (mode === 'login') await login(f.email, f.password)
      else await register(f)
      onDone()
    } catch (x) { setErr(x.message) }
    setBusy(false)
  }

  return (
    <form className="panel auth" onSubmit={submit}>
      <h2>{mode === 'login' ? 'Sign in' : 'Create your organization'}</h2>
      {mode === 'register' && <>
        <label>Company name<input value={f.company_name} onChange={set('company_name')} required minLength={2} /></label>
        <label>Your name<input value={f.full_name} onChange={set('full_name')} required /></label>
      </>}
      <label>Email<input type="email" value={f.email} onChange={set('email')} required autoComplete="username" /></label>
      <label>Password<input type="password" value={f.password} onChange={set('password')} required
        autoComplete={mode === 'login' ? 'current-password' : 'new-password'} /></label>
      {err && <div className="banner">{err}</div>}
      <button type="submit" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : 'Create account'}</button>
      <button type="button" className="link" onClick={() => { setMode(mode === 'login' ? 'register' : 'login'); setErr(null) }}>
        {mode === 'login' ? 'New here? Create an organization' : 'Already have an account? Sign in'}
      </button>
    </form>
  )
}
