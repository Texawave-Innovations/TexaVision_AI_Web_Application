import { useState } from 'react'
import { useOccupancy } from '../hooks/useOccupancy.js'
import CamerasPage from './cameras/CamerasPage.jsx'
import OccupancyPage from './occupancy/OccupancyPage.jsx'
import { PageHeader, Segmented } from '../components/kit.jsx'

// Platform area: Cameras (live video + seat regions) and Occupancy (live seat board + vacancy events).
// Each section is only offered when the signed-in user's role grants the matching permission; the API enforces it too.
export default function PlatformPage({ permissions }) {
  const can = (p) => permissions.includes(p)
  const canCams = can('cameras.read'), canRead = can('occupancy.read'), canManage = can('occupancy.manage')
  const [sub, setSub] = useState(canCams ? 'cameras' : 'occupancy')
  const occ = useOccupancy(canRead)
  return (
    <div>
      <PageHeader icon="camera" title="Cameras & occupancy" crumbs={['Monitoring']}
        subtitle="Manage cameras, draw seat regions and watch live seat occupancy and vacancy history."
        actions={canCams && canRead && <Segmented tabs label="Section" value={sub} onChange={setSub} options={[['cameras', 'Cameras'], ['occupancy', 'Occupancy']]} />} />
      {sub === 'cameras' && canCams && <CamerasPage occ={occ} canRead={canRead} canManage={canManage} />}
      {sub === 'occupancy' && canRead && <OccupancyPage occ={occ} />}
    </div>
  )
}
