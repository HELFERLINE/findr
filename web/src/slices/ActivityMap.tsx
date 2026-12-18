import OfficeMap from './management/OfficeMap'
import './activity-map.css'

/** Map: the same live map as Organization, filling the page, starting on Europe with offices and roll-out markets. */
export default function ActivityMap() {
  return (
    <div className="map-tab">
      <OfficeMap bleed height="100%" />
    </div>
  )
}
