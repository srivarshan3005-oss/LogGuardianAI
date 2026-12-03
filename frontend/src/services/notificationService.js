import { listIncidents } from './incidentService'

const NOTIFIABLE_SEVERITIES = new Set(['FATAL', 'CRITICAL'])

/**
 * Given the incident IDs we've already notified about, returns any incidents
 * in the latest fetch that are new AND severe enough to notify on.
 */
export function diffNewNotifiableIncidents(previousIds, incidents) {
  return incidents.filter(
    (inc) => NOTIFIABLE_SEVERITIES.has(inc.severity) && !previousIds.has(inc.id)
  )
}

export async function pollIncidents() {
  return listIncidents()
}

export default { diffNewNotifiableIncidents, pollIncidents }
