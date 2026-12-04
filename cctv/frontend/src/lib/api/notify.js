// API wrappers for notifications, alert rules, templates and dashboard data.
import { call, body, qs } from '../saasApi.js'

export const unreadCount = () => call('/notifications/unread-count')
export const listNotifications = (params) => call(`/notifications${qs(params)}`)
export const markRead = (id) => call(`/notifications/${id}/read`, { method: 'POST' })
export const markAllRead = () => call('/notifications/read-all', { method: 'POST' })
export const getPreferences = () => call('/notifications/preferences')
export const savePreferences = (items) => call('/notifications/preferences', { method: 'PUT', ...body({ items }) })
export const deliveryStatus = () => call('/notifications/delivery')
export const sendTestEmail = () => call('/notifications/test-email', { method: 'POST' })

export const listRules = () => call('/alert-rules')
export const createRule = (r) => call('/alert-rules', { method: 'POST', ...body(r) })
export const patchRule = (id, patch) => call(`/alert-rules/${id}`, { method: 'PATCH', ...body(patch) })
export const templateCatalog = () => call('/notification-templates/catalog')
export const listTemplates = () => call('/notification-templates')
export const createTemplate = (t) => call('/notification-templates', { method: 'POST', ...body(t) })
export const patchTemplate = (id, patch) => call(`/notification-templates/${id}`, { method: 'PATCH', ...body(patch) })

export const listTeams = () => call('/teams')
export const listEmployees = (params) => call(`/employees${qs(params)}`)
export const currentOrg = () => call('/organizations/current')
export const listUsers = (params) => call(`/users${qs(params)}`)
export const analyticsSummary = (params) => call(`/analytics/summary${qs(params)}`)

// Permission check tolerant of array/Set `permissions` props, falling back to user.permissions.
export function hasPerm(user, permissions, p) {
  const src = permissions ?? user?.permissions
  if (!src) return false
  return Array.isArray(src) ? src.includes(p) : typeof src.has === 'function' ? src.has(p) : false
}

// "5 minutes ago" style relative time.
export function relTime(v) {
  if (!v) return ''
  const s = Math.round((Date.now() - new Date(v).getTime()) / 1000)
  if (s < 45) return 'just now'
  const m = Math.round(s / 60); if (m < 60) return `${m} min ago`
  const h = Math.round(m / 60); if (h < 24) return `${h} h ago`
  const d = Math.round(h / 24); return `${d} d ago`
}
