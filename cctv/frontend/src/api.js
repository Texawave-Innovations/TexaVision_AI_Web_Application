async function json(url, opts) {
  const r = await fetch(url, { cache: 'no-store', ...opts })
  if (!r.ok) throw new Error(`${r.status} ${r.statusText}`)
  return r.json()
}

export const getCameras = () => json('/api/cameras')
export const getHealth = () => json('/api/health')
export const getStream = (id) => json(`/api/cameras/${id}/stream`)
export const getDetections = (id) => json(`/api/cameras/${id}/detections`)
export const setDetection = (id, enabled) => json(`/api/cameras/${id}/detection?enabled=${enabled}`, { method: 'POST' })
export const reconnect = (id) => json(`/api/cameras/${id}/reconnect`, { method: 'POST' })
