// Client for the multi-tenant /api/v1 backend. Access token lives in memory; the refresh token in sessionStorage
// (cleared when the tab closes). On a 401 the access token is refreshed once (refresh tokens rotate server-side).
const RK = 'tv_refresh'
const NO_REFRESH = ['/auth/login', '/auth/register', '/auth/refresh', '/auth/logout']  // /auth/me DOES refresh
let access = null
let refreshing = null

export const hasSession = () => !!(access || sessionStorage.getItem(RK))
export function setTokens(t) { access = t.access_token; sessionStorage.setItem(RK, t.refresh_token) }
export function clearSession() { access = null; sessionStorage.removeItem(RK) }

async function raw(path, opts = {}) {
  const headers = { ...(opts.headers || {}) }
  if (opts.body && !headers['Content-Type']) headers['Content-Type'] = 'application/json'
  if (access) headers.Authorization = `Bearer ${access}`
  return fetch(`/api/v1${path}`, { cache: 'no-store', ...opts, headers })
}

async function refresh() {
  const rt = sessionStorage.getItem(RK)
  if (!rt) throw new Error('Not signed in')
  refreshing ??= fetch('/api/v1/auth/refresh', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ refresh_token: rt }),
  }).then(async (r) => {
    if (!r.ok) { clearSession(); throw new Error('Session expired') }
    setTokens(await r.json())
  }).finally(() => { refreshing = null })
  return refreshing
}

export async function call(path, opts) {
  let r = await raw(path, opts)
  if (r.status === 401 && sessionStorage.getItem(RK) && !NO_REFRESH.includes(path)) {
    await refresh()
    r = await raw(path, opts)
  }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try {
      const d = await r.json()
      msg = typeof d.detail === 'string' ? d.detail : Array.isArray(d.detail) ? d.detail.map((x) => x.msg).join('; ') : msg
    } catch { /* non-JSON error body */ }
    const e = new Error(msg); e.status = r.status; throw e
  }
  return r.status === 204 ? null : r.json()
}

// Authenticated fetch for non-/api/v1 URLs (the original /api/cameras* endpoints): bearer token + one refresh retry on 401.
export async function authed(url, opts = {}) {
  const go = () => fetch(url, { cache: 'no-store', ...opts, headers: { ...(opts.headers || {}), ...(access ? { Authorization: `Bearer ${access}` } : {}) } })
  let r = await go()
  if (r.status === 401 && sessionStorage.getItem(RK)) { await refresh(); r = await go() }
  return r
}

export const body = (o) => ({ body: JSON.stringify(o) })

export async function login(email, password) {
  const r = await call('/auth/login', { method: 'POST', ...body({ email, password }) })
  setTokens(r); return r
}
export async function register(form) {
  const r = await call('/auth/register', { method: 'POST', ...body(form) })
  setTokens(r); return r
}
export const me = () => call('/auth/me')
export const forgotPassword = (email) => call('/auth/forgot-password', { method: 'POST', ...body({ email }) })
export const resetPassword = (token, new_password) => call('/auth/reset-password', { method: 'POST', ...body({ token, new_password }) })
export async function changePassword(current_password, new_password) {
  const r = await call('/auth/change-password', { method: 'POST', ...body({ current_password, new_password }) })
  setTokens(r); return r          // every other session was signed out; this one continues with the new pair
}
export async function logout() {
  const rt = sessionStorage.getItem(RK)
  try { if (rt) await call('/auth/logout', { method: 'POST', ...body({ refresh_token: rt }) }) } catch { /* ignore */ }
  clearSession()
}

export const listCameras = () => call('/cameras?limit=200')
export const brands = () => call('/cameras/brands')
export const createCamera = (c) => call('/cameras', { method: 'POST', ...body(c) })
export const deleteCamera = (id) => call(`/cameras/${id}`, { method: 'DELETE' })
export const testNewCamera = (c) => call('/cameras/test', { method: 'POST', ...body(c) })
export const testCamera = (id) => call(`/cameras/${id}/test`, { method: 'POST' })
export const discover = () => call('/cameras/discover', { method: 'POST', ...body({ timeout_seconds: 3 }) })
export const reconnectCamera = (id) => call(`/cameras/${id}/reconnect`, { method: 'POST' })
export const streamInfo = (id) => call(`/cameras/${id}/stream`)
export const detections = (id) => call(`/cameras/${id}/detections`)
export const setCameraDetection = (id, on) => call(`/cameras/${id}/detection?enabled=${on}`, { method: 'POST' })

// ---- Phase 5: seat occupancy (all calls are tenant-scoped server-side by the bearer token) ----
export const qs = (o) => { const p = new URLSearchParams(); for (const [k, v] of Object.entries(o || {})) if (v !== '' && v != null) p.set(k, v); const s = p.toString(); return s ? `?${s}` : '' }
export const listWorkstations = () => call('/workstations?limit=500')
export const createWorkstation = (w) => call('/workstations', { method: 'POST', ...body(w) })
export const listSeats = () => call('/seats?limit=1000')
export const createSeat = (s) => call('/seats', { method: 'POST', ...body(s) })
export const updateSeat = (id, patch) => call(`/seats/${id}`, { method: 'PATCH', ...body(patch) })
export const deleteSeat = (id) => call(`/seats/${id}`, { method: 'DELETE' })
export const occupancyLive = () => call('/occupancy/live')
export const listEvents = (params) => call(`/occupancy/events${qs(params)}`)

// Snapshot images need the bearer token, so they are fetched (with the same refresh logic) and shown from a blob URL.
export async function eventSnapshotUrl(id) {
  const path = `/occupancy/events/${id}/snapshot`
  let r = await raw(path)
  if (r.status === 401 && sessionStorage.getItem(RK)) { await refresh(); r = await raw(path) }
  if (!r.ok) throw new Error(r.status === 404 ? 'No snapshot for this event' : `${r.status} ${r.statusText}`)
  return URL.createObjectURL(await r.blob())
}

// Authenticated file download (CSV/PDF): fetched with the bearer token (and refresh), then saved via a temporary blob link.
export async function download(path, fallbackName) {
  let r = await raw(path)
  if (r.status === 401 && sessionStorage.getItem(RK)) { await refresh(); r = await raw(path) }
  if (!r.ok) {
    let msg = `${r.status} ${r.statusText}`
    try { const d = await r.json(); if (typeof d.detail === 'string') msg = d.detail } catch { /* not JSON */ }
    throw new Error(msg)
  }
  const cd = r.headers.get('content-disposition') || ''
  const m = /filename="?([^";]+)"?/.exec(cd)
  const url = URL.createObjectURL(await r.blob())
  const a = document.createElement('a')
  a.href = url; a.download = m ? m[1] : fallbackName; document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(url), 5000)
}
