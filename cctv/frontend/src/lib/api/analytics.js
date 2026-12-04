// Analytics + report export wrappers. `params` = { from, to, tz, period, camera_id, workstation_id, team_id }.
import { call, qs, download } from '../saasApi.js'

export const currentOrganization = () => call('/organizations/current')
export const listCamerasForFilter = () => call('/cameras?limit=200')
export const listWorkstationsForFilter = () => call('/workstations?limit=500')
export const listTeams = () => call('/teams')

export const analyticsSummary = (p) => call(`/analytics/summary${qs(p)}`)
export const analyticsTimeseries = (p) => call(`/analytics/timeseries${qs(p)}`)
export const analyticsSeats = (p) => call(`/analytics/seats${qs(p)}`)
export const analyticsWorkstations = (p) => call(`/analytics/workstations${qs(p)}`)
export const analyticsCameras = (p) => call(`/analytics/cameras${qs(p)}`)

export const exportReport = (report, format, p) =>
  download(`/reports/export${qs({ report, format, ...p })}`, `${report}.${format}`)
