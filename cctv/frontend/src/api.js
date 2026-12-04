// Original (cameras.yaml) camera API. Every call now needs a signed-in user; a 401/404 surfaces as an Error with .status.
import { authed } from './lib/saasApi.js'

async function json(url, opts) {
  const r = await authed(url, opts)
  if (!r.ok) { const e = new Error(`${r.status} ${r.statusText}`); e.status = r.status; throw e }
  return r.json()
}

export const getCameras = () => json('/api/cameras')
export const getHealth = () => json('/api/health')
export const getStream = (id) => json(`/api/cameras/${id}/stream`)
export const getDetections = (id) => json(`/api/cameras/${id}/detections`)
export const setDetection = (id, enabled) => json(`/api/cameras/${id}/detection?enabled=${enabled}`, { method: 'POST' })
export const reconnect = (id) => json(`/api/cameras/${id}/reconnect`, { method: 'POST' })
