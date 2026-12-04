// Small shared UI kit for the SaaS pages (plain React, no dependencies).
import { useCallback, useEffect, useRef, useState } from 'react'
import { createPortal } from 'react-dom'

// useAsync(fn, deps) -> { data, error, loading, reload }. Ignores results of stale calls.
export function useAsync(fn, deps = []) {
  const [state, setState] = useState({ data: null, error: null, loading: true })
  const seq = useRef(0)
  const run = useCallback(() => {
    const id = ++seq.current
    setState((s) => ({ ...s, loading: true, error: null }))
    Promise.resolve().then(fn).then(
      (data) => { if (id === seq.current) setState({ data, error: null, loading: false }) },
      (error) => { if (id === seq.current) setState({ data: null, error: error.message || String(error), loading: false }) })
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, deps)
  useEffect(() => { run(); return () => { seq.current++ } }, [run])
  return { ...state, reload: run }
}

export const Loading = ({ text = 'Loading…' }) => <p className="sub" role="status">{text}</p>
export const ErrorBox = ({ error, onRetry }) => error ? (
  <div className="banner" role="alert">{error}{onRetry && <> <button className="link" onClick={onRetry}>Retry</button></>}</div>) : null
export const Empty = ({ children }) => <p className="empty">{children}</p>
export const Notice = ({ kind = 'good', children, onClose }) => children ? (
  <div className={`result ${kind}`} role={kind === 'bad' ? 'alert' : 'status'}>{children}
    {onClose && <button className="link" style={{ float: 'right' }} onClick={onClose}>Dismiss</button>}</div>) : null

// Status helper for async button actions: const [run, st] = useAction(); await run(() => api())
export function useAction() {
  const [st, setSt] = useState({ busy: false, error: null, ok: null })
  const run = useCallback(async (fn, okMsg = 'Saved') => {
    setSt({ busy: true, error: null, ok: null })
    try { const r = await fn(); setSt({ busy: false, error: null, ok: okMsg }); return r }
    catch (e) { setSt({ busy: false, error: e.message || String(e), ok: null }); return undefined }
  }, [])
  const clear = useCallback(() => setSt({ busy: false, error: null, ok: null }), [])
  return [run, st, clear]
}

export function ActionStatus({ st, clear }) {
  return <>{st.error && <Notice kind="bad" onClose={clear}>{st.error}</Notice>}{st.ok && <Notice onClose={clear}>{st.ok}</Notice>}</>
}

export function Modal({ title, onClose, children }) {
  useEffect(() => {
    const k = (e) => { if (e.key === 'Escape') onClose() }
    window.addEventListener('keydown', k); return () => window.removeEventListener('keydown', k)
  }, [onClose])
  // Rendered into document.body: a `position: fixed` overlay must not live inside a glass card / animated wrapper, because
  // backdrop-filter and transform animations make those the containing block and would anchor the modal to the card instead of the viewport.
  return createPortal(
    <div className="modal" role="dialog" aria-modal="true" aria-label={title} onClick={onClose}>
      <div className="modal-body" onClick={(e) => e.stopPropagation()}>
        <div className="toolbar"><h3 style={{ margin: 0 }}>{title}</h3>
          <button style={{ marginLeft: 'auto' }} onClick={onClose} aria-label="Close">Close</button></div>
        {children}
      </div>
    </div>, document.body)
}

export const Badge = ({ kind = '', children }) => <span className={`badge ${kind}`}>{children}</span>

export function Stat({ label, value, hint }) {
  return <div className="stat"><div className="stat-v">{value ?? '—'}</div><div className="stat-l">{label}</div>{hint && <div className="stat-h">{hint}</div>}</div>
}

export function Pager({ total, limit, offset, onChange }) {
  if (total <= limit) return null
  const page = Math.floor(offset / limit) + 1, pages = Math.ceil(total / limit)
  return (
    <div className="toolbar">
      <button disabled={offset <= 0} onClick={() => onChange(Math.max(0, offset - limit))}>Previous</button>
      <span className="sub">Page {page} of {pages} · {total} total</span>
      <button disabled={offset + limit >= total} onClick={() => onChange(offset + limit)}>Next</button>
    </div>)
}

export const fmtDate = (v) => (v ? new Date(v).toLocaleString() : '—')
export const fmtDuration = (s) => {
  if (s == null) return '—'
  s = Math.round(s); const h = Math.floor(s / 3600), m = Math.floor((s % 3600) / 60)
  return h ? `${h}h ${m}m` : m ? `${m}m ${s % 60}s` : `${s}s`
}
export const can = (user, perm) => !!user?.permissions?.includes(perm)

// One primary heading per page (screen-reader landmark); styled like the old section titles.
export const PageTitle = ({ children, id }) => <h1 className="page-title" id={id}>{children}</h1>

// Display labels for the internal role codes (API values and permissions keep using the codes).
const ROLE_LABELS = { company_admin: 'Company admin', manager: 'Manager', team_lead: 'Team lead', employee: 'Employee', viewer: 'Viewer', super_admin: 'Super admin' }
export const roleLabel = (r) => ROLE_LABELS[String(r || '').toLowerCase()] || String(r || '').replace(/_/g, ' ').replace(/^./, (c) => c.toUpperCase())
