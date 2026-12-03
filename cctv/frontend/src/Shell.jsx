import { useEffect, useState } from 'react'
import App from './App.jsx'
import { clearSession, hasSession, logout, me } from './lib/saasApi.js'
import LoginPage from './pages/auth/LoginPage.jsx'
import PlatformPage from './pages/PlatformPage.jsx'
import './saas.css'

// Two tabs: the ORIGINAL local CCTV dashboard (unchanged, default) and the multi-tenant platform.
export default function Shell() {
  const [tab, setTab] = useState('local')
  const [user, setUser] = useState(null)
  const [checking, setChecking] = useState(hasSession())

  const loadMe = async () => { try { setUser(await me()) } catch { clearSession(); setUser(null) } setChecking(false) }
  useEffect(() => { if (hasSession()) loadMe(); else setChecking(false) }, [])

  return (
    <>
      <nav className="shell-tabs">
        <button className={tab === 'local' ? 'active' : ''} onClick={() => setTab('local')}>Local dashboard</button>
        <button className={tab === 'platform' ? 'active' : ''} onClick={() => setTab('platform')}>Platform cameras</button>
        {user && tab === 'platform' && (
          <span className="who">{user.user.full_name} · {user.organization_name}
            <button className="link" onClick={async () => { await logout(); setUser(null) }}>Sign out</button></span>
        )}
      </nav>
      {tab === 'local' && <App />}
      {tab === 'platform' && (
        <div className="app">
          {checking ? <p className="sub">Loading…</p>
            : !user ? <LoginPage onDone={loadMe} />
            : (user.permissions.includes('cameras.read') || user.permissions.includes('occupancy.read')) ? <PlatformPage permissions={user.permissions} />
            : <div className="banner">Your role does not have access to cameras.</div>}
        </div>
      )}
    </>
  )
}
