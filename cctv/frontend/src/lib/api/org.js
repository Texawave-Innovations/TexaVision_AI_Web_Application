// Organization / people / audit API wrappers (tenant-scoped server-side by the bearer token).
import { call, body, qs } from '../saasApi.js'

const send = (method, path, data) => call(path, { method, ...body(data) })
export const getOrg = () => call('/organizations/current')
export const getPayments = () => call('/organizations/current/payments')
export const getSubscription = () => call('/organizations/current/subscription')
export const updateOrg = (p) => send('PATCH', '/organizations/current', p)

// structure: kind is 'branches' | 'departments' | 'teams'
export const listStructure = (kind) => call(`/${kind}`)
export const createStructure = (kind, d) => send('POST', `/${kind}`, d)
export const updateStructure = (kind, id, d) => send('PATCH', `/${kind}/${id}`, d)

export const listEmployees = (p) => call(`/employees${qs(p)}`)
export const createEmployee = (d) => send('POST', '/employees', d)
export const updateEmployee = (id, d) => send('PATCH', `/employees/${id}`, d)

export const listUsers = (p) => call(`/users${qs(p)}`)
export const createUser = (d) => send('POST', '/users', d)
export const updateUser = (id, d) => send('PATCH', `/users/${id}`, d)

export const listRoles = () => call('/roles')
export const listPermissions = () => call('/permissions')
export const setRolePermissions = (role, permissions) => send('PUT', `/roles/${role}/permissions`, { permissions })

export const listAudit = (p) => call(`/audit-logs${qs(p)}`)
