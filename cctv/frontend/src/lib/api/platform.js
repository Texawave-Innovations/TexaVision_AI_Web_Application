// Super Admin API wrappers (all need platform.manage).
import { call, body, qs } from '../saasApi.js'

export const platformStats = () => call('/platform/stats')
export const platformUsage = (p) => call(`/platform/usage${qs(p)}`)
export const orgDetail = (id) => call(`/platform/organizations/${id}`)
export const orgSubscriptions = (id) => call(`/platform/organizations/${id}/subscriptions`)
export const suspendOrg = (id, reason) => call(`/platform/organizations/${id}/suspend`, { method: 'POST', ...body({ reason }) })
export const reactivateOrg = (id) => call(`/platform/organizations/${id}/reactivate`, { method: 'POST' })
export const updateOrgLimits = (id, patch) => call(`/platform/organizations/${id}`, { method: 'PATCH', ...body(patch) })
export const assignSubscription = (id, b) => call(`/platform/organizations/${id}/subscription`, { method: 'POST', ...body(b) })
export const updateSubscription = (id, patch) => call(`/platform/organizations/${id}/subscription`, { method: 'PATCH', ...body(patch) })

export const renewSubscription = (id, days) => call(`/platform/organizations/${id}/subscription/renew`, { method: 'POST', ...body({ duration_days: days }) })
export const orgPayments = (id) => call(`/platform/organizations/${id}/payments`)
export const recordPayment = (id, b) => call(`/platform/organizations/${id}/payments`, { method: 'POST', ...body(b) })
export const legacyCameras = () => call('/platform/legacy-cameras')
export const linkLegacyCamera = (orgId, legacyId) => call(`/platform/organizations/${orgId}/legacy-cameras/${legacyId}`, { method: 'POST' })

export const listPlans = () => call('/platform/plans')
export const createPlan = (b) => call('/platform/plans', { method: 'POST', ...body(b) })
export const updatePlan = (id, patch) => call(`/platform/plans/${id}`, { method: 'PATCH', ...body(patch) })

export const platformAudit = (p) => call(`/platform/audit-logs${qs(p)}`)
