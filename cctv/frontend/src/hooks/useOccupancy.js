import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import * as api from '../lib/saasApi.js'

// Real data only: seat/workstation configuration (every 5 s) and the engine's live seat state (every second).
// Everything comes from the tenant-scoped /api/v1 endpoints; nothing is simulated in the browser.
export function useOccupancy(enabled) {
  const [cfg, setCfg] = useState({ seats: [], workstations: [], loaded: false, error: null })
  const [live, setLive] = useState({ seats: [], engineRunning: null, error: null, at: 0 })
  const alive = useRef(true)

  const refreshCfg = useCallback(async () => {
    if (!enabled) return
    try {
      const [s, w] = await Promise.all([api.listSeats(), api.listWorkstations()])
      if (alive.current) setCfg({ seats: s.items, workstations: w.items, loaded: true, error: null })
    } catch (e) { if (alive.current) setCfg((c) => ({ ...c, loaded: true, error: e.message })) }
  }, [enabled])

  const refreshLive = useCallback(async () => {
    if (!enabled) return
    try {
      const d = await api.occupancyLive()
      if (alive.current) setLive({ seats: d.seats, engineRunning: d.engine_running, error: null, at: Date.now() })
    } catch (e) { if (alive.current) setLive((l) => ({ ...l, error: e.message })) }
  }, [enabled])

  useEffect(() => {
    alive.current = true
    if (!enabled) return undefined
    refreshCfg(); refreshLive()
    const a = setInterval(refreshCfg, 5000), b = setInterval(refreshLive, 1000)
    return () => { alive.current = false; clearInterval(a); clearInterval(b) }
  }, [enabled, refreshCfg, refreshLive])

  const liveById = useMemo(() => Object.fromEntries(live.seats.map((s) => [s.seat_id, s])), [live.seats])
  const wsById = useMemo(() => Object.fromEntries(cfg.workstations.map((w) => [w.id, w])), [cfg.workstations])
  return { ...cfg, live, liveById, wsById, refresh: async () => { await Promise.all([refreshCfg(), refreshLive()]) } }
}
