import { useState } from 'react'
import { forgotPassword, login, register } from '../../lib/saasApi.js'

export default function LoginPage({ onDone, note }) {
  const [mode, setMode] = useState('login')
  const [f, setF] = useState({ company_name: '', full_name: '', email: '', password: '' })
  const [err, setErr] = useState(null)
  const [busy, setBusy] = useState(false)
  const [info, setInfo] = useState(null)
  const set = (k) => (e) => setF({ ...f, [k]: e.target.value })

  const submit = async (e) => {
    e.preventDefault(); setBusy(true); setErr(null)
    try {
      if (mode === 'forgot') { const r = await forgotPassword(f.email); setInfo(r.detail); setBusy(false); return }
      if (mode === 'login') await login(f.email, f.password)
      else await register(f)
      onDone()
    } catch (x) { setErr(x.message) }
    setBusy(false)
  }

  return (
    <div className="auth-stage">
      <aside className="auth-hero" aria-hidden="true">
        <div className="orb3d"><i className="ring r1" /><i className="ring r2" /><i className="ring r3" /><i className="core" /></div>
        <h2>See every seat. Understand every space.</h2>
        <p>AI-powered CCTV monitoring for occupancy, alerts and analytics, built for teams that run on real data.</p>
        <ul><li><i />Live camera monitoring over secure WebRTC</li><li><i />Seat occupancy and utilization analytics</li><li><i />Instant alerts to the right people</li></ul>
      </aside>
      <form className="panel auth" onSubmit={submit}>
      <h1 className="page-title">{mode === 'login' ? 'Sign in' : mode === 'forgot' ? 'Reset your password' : 'Create your organization'}</h1>
      {note && <p className="sub">{note}</p>}
      {mode === 'register' && <>
        <label>Company name<input value={f.company_name} onChange={set('company_name')} required minLength={2} /></label>
        <label>Your name<input value={f.full_name} onChange={set('full_name')} required /></label>
      </>}
      <label>Email<input type="email" value={f.email} onChange={set('email')} required autoComplete="username" /></label>
      {mode !== 'forgot' && <label>Password<input type="password" value={f.password} onChange={set('password')} required
        autoComplete={mode === 'login' ? 'current-password' : 'new-password'} /></label>}
      {err && <div className="banner" role="alert">{err}</div>}
      {info && <div className="result good" role="status">{info}</div>}
      <button type="submit" disabled={busy}>{busy ? 'Please wait…' : mode === 'login' ? 'Sign in' : mode === 'forgot' ? 'E-mail me a reset link' : 'Create account'}</button>
      {mode === 'login' && <button type="button" className="link" onClick={() => { setMode('forgot'); setErr(null); setInfo(null) }}>Forgot your password?</button>}
      <button type="button" className="link" onClick={() => { setMode(mode === 'register' ? 'login' : mode === 'forgot' ? 'login' : 'register'); setErr(null); setInfo(null) }}>
        {mode === 'login' ? 'New here? Create an organization' : mode === 'forgot' ? 'Back to sign in' : 'Already have an account? Sign in'}
      </button>
      </form>
    </div>
  )
}
