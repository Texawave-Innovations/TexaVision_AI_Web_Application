import { useState } from 'react'
import { useOccupancy } from '../hooks/useOccupancy.js'
import CamerasPage from './cameras/CamerasPage.jsx'
import OccupancyPage from './occupancy/OccupancyPage.jsx'

// Platform area: Cameras (live video + seat regions) and Occupancy (live seat board + vacancy events).
// Each section is only offered when the signed-in user's role grants the matching permission; the API enforces it too.
export default function PlatformPage({ permissions }) {
  const can = (p) => permissions.includes(p)
  const canCams = can('cameras.read'), canRead = can('occupancy.read'), canManage = can('occupancy.manage')
  const [sub, setSub] = useState(canCams ? 'cameras' : 'occupancy')
  const occ = useOccupancy(canRead)
  return (
    <div>
      <h1 className="page-title">Cameras &amp; occupancy</h1>
      <nav className="sub-tabs">
        {canCams && <button className={sub === 'cameras' ? 'active' : ''} onClick={() => setSub('cameras')}>Cameras</button>}
        {canRead && <button className={sub === 'occupancy' ? 'active' : ''} onClick={() => setSub('occupancy')}>Occupancy</button>}
      </nav>
      {sub === 'cameras' && canCams && <CamerasPage occ={occ} canRead={canRead} canManage={canManage} />}
      {sub === 'occupancy' && canRead && <OccupancyPage occ={occ} />}
    </div>
  )
}
