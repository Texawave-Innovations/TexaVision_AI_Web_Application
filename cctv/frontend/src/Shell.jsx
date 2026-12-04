import { Suspense, lazy, useEffect, useMemo, useState } from 'react'
import App from './App.jsx'
import NotificationBell from './components/NotificationBell.jsx'
import { clearSession, hasSession, logout, me } from './lib/saasApi.js'
import LoginPage from './pages/auth/LoginPage.jsx'
import { AccountPage, ResetPasswordPage } from './pages/auth/AccountPages.jsx'
import { roleLabel } from './components/ui.jsx'
import './saas.css'
import './polish.css'
import './components/kit.css'
import './components/fx.css'
import './components/theme.css'
import { Icon } from './components/kit.jsx'
import { installFx } from './lib/fx.js'

installFx()

// Theme: saved choice, else the OS preference. Applied before the first render so there is no flash.
const initialTheme = () => {
  try { const t = localStorage.getItem('tv_theme'); if (t === 'light' || t === 'dark') return t } catch { /* storage blocked */ }
  return window.matchMedia?.('(prefers-color-scheme: light)').matches ? 'light' : 'dark'
}
document.documentElement.dataset.theme = initialTheme()

const PlatformPage = lazy(() => import('./pages/PlatformPage.jsx'))
const DashboardPage = lazy(() => import('./pages/dashboard/DashboardPage.jsx'))
const NotificationsPage = lazy(() => import('./pages/notifications/NotificationsPage.jsx'))
const AlertsPage = lazy(() => import('./pages/alerts/AlertsPage.jsx'))
const AnalyticsPage = lazy(() => import('./pages/analytics/AnalyticsPage.jsx'))
const OrganizationPage = lazy(() => import('./pages/organization/OrganizationPage.jsx'))
const PeoplePage = lazy(() => import('./pages/people/PeoplePage.jsx'))
const AuditPage = lazy(() => import('./pages/audit/AuditPage.jsx'))
const SuperAdminPage = lazy(() => import('./pages/platform/SuperAdminPage.jsx'))

// Navigation. `show(user)` decides visibility from the signed-in user's permissions (the API enforces them again).
// `org` items need an organization account; the Super Admin (platform) account only sees the Super Admin area.
const has = (u, p) => u.permissions.includes(p)
const NAV = [
  { id: 'dashboard', label: 'Dashboard', org: true, show: () => true, Page: DashboardPage },
  { id: 'cameras', label: 'Cameras & occupancy', org: true, show: (u) => has(u, 'cameras.read') || has(u, 'occupancy.read'), Page: PlatformPage },
  { id: 'analytics', label: 'Analytics', org: true, show: (u) => has(u, 'analytics.read'), Page: AnalyticsPage },
  { id: 'notifications', label: 'Notifications', org: true, show: () => true, Page: NotificationsPage },
  { id: 'alerts', label: 'Alert rules', org: true, show: (u) => has(u, 'notifications.manage'), Page: AlertsPage },
  { id: 'organization', label: 'Organization', org: true, show: (u) => has(u, 'org.read') || has(u, 'structure.read'), Page: OrganizationPage },
  { id: 'people', label: 'People', org: true, show: (u) => has(u, 'employees.read') || has(u, 'users.read'), Page: PeoplePage },
  { id: 'audit', label: 'Audit log', org: true, show: (u) => has(u, 'audit.read'), Page: AuditPage },
  { id: 'platform', label: 'Super Admin', org: false, show: (u) => has(u, 'platform.manage'), Page: SuperAdminPage },
]

const route = () => (window.location.hash.replace(/^#\/?/, '').split('?')[0] || 'local')
const hashQuery = () => new URLSearchParams(window.location.hash.split('?')[1] || '')

export default function Shell() {
  const [page, setPage] = useState(route())
  const [user, setUser] = useState(null)
  const [checking, setChecking] = useState(hasSession())
  const [menu, setMenu] = useState(false)
  const [theme, setTheme] = useState(() => document.documentElement.dataset.theme || 'dark')
  const toggleTheme = () => {
    const next = theme === 'light' ? 'dark' : 'light'
    const root = document.documentElement
    root.classList.add('theme-anim'); root.dataset.theme = next
    setTimeout(() => root.classList.remove('theme-anim'), 400)
    try { localStorage.setItem('tv_theme', next) } catch { /* storage blocked */ }
    setTheme(next)
  }

  const loadMe = async () => { try { setUser(await me()) } catch { clearSession(); setUser(null) } setChecking(false) }
  useEffect(() => { if (hasSession()) loadMe(); else setChecking(false) }, [])
  useEffect(() => {
    const on = () => { setPage(route()); setMenu(false) }
    window.addEventListener('hashchange', on); return () => window.removeEventListener('hashchange', on)
  }, [])

  const isPlatform = !!user && user.user.organization_id == null
  const items = useMemo(() => (user ? NAV.filter((n) => (isPlatform ? !n.org : true) && n.show(user)) : []), [user, isPlatform])
  const go = (id) => { window.location.hash = `/${id}` }
  const signOut = async () => { await logout(); setUser(null); go('local') }
  const afterLogin = async () => { await loadMe(); go(page || 'dashboard') }

  const current = items.find((n) => n.id === page)
  const fallback = items[0]

  let body
  if (page === 'reset-password') body = <div className="app"><ResetPasswordPage token={hashQuery().get('token') || ''} onDone={() => go('dashboard')} /></div>
  else if (checking) body = <div className="app"><p className="sub">Loading…</p></div>
  else if (!user) body = <div className="app"><LoginPage onDone={afterLogin} note={page === 'local' ? 'Sign in to view the local camera dashboard. Video is protected: only users of the organization a camera is assigned to can watch it.' : undefined} /></div>
  else if (page === 'local') body = <App orgName={user.organization_name} isPlatform={isPlatform} />
  else if (page === 'account') body = <div className="app"><AccountPage user={user} onSignOut={signOut} /></div>
  else if (!current) {
    body = <div className="app"><div className="banner">That page is not available for your role.
      {fallback && <> <button className="link" onClick={() => go(fallback.id)}>Go to {fallback.label}</button></>}</div></div>
  } else {
    const P = current.Page
    body = <div className="app"><Suspense fallback={<p className="sub">Loading…</p>}><P user={user} permissions={user.permissions} /></Suspense></div>
  }

  return (
    <>
      <header className="topbar">
        <a className="brand" href="#/local" aria-label="TexaVision AI home"><span className="brand-mark" aria-hidden="true">T</span><span className="brand-text">TexaVision<b> AI</b></span></a>
        <button className="burger" aria-label="Menu" aria-expanded={menu} onClick={() => setMenu(!menu)}>☰</button>
        <nav className={`topnav ${menu ? 'open' : ''}`} aria-label="Main">
          <button className={page === 'local' ? 'active' : ''} onClick={() => go('local')}>Local dashboard</button>
          {items.map((n) => <button key={n.id} className={page === n.id ? 'active' : ''} onClick={() => go(n.id)}>{n.label}</button>)}
          {!user && !checking && <button className={page !== 'local' ? 'active' : ''} onClick={() => go('dashboard')}>Sign in</button>}
        </nav>
        {!user && <button className="theme-toggle" style={{ marginLeft: 'auto' }} onClick={toggleTheme} aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
            title={theme === 'light' ? 'Dark mode' : 'Light mode'}><Icon name={theme === 'light' ? 'moon' : 'sun'} size={18} /></button>}
        {user && (
          <span className="who">
            <button className="theme-toggle" onClick={toggleTheme} aria-label={theme === 'light' ? 'Switch to dark mode' : 'Switch to light mode'}
            title={theme === 'light' ? 'Dark mode' : 'Light mode'}><Icon name={theme === 'light' ? 'moon' : 'sun'} size={18} /></button>
            {!isPlatform && <NotificationBell onOpen={() => go('notifications')} />}
            <span className="avatar" aria-hidden="true">{(user.user.full_name || '?').trim().slice(0, 1).toUpperCase()}</span>
            <span className="who-name"><b>{user.user.full_name}</b><small>{user.organization_name || 'Platform'} · {roleLabel(user.user.role)}</small></span>
            <button className="link" onClick={() => go('account')}>Account</button>
            <button className="link" onClick={signOut}>Sign out</button>
          </span>
        )}
      </header>
      {body}
    </>
  )
}
