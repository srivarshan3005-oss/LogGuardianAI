import apiClient from '../api/apiClient'

export async function getTopRootCauses() {
  const { data } = await apiClient.get('/dashboard/analytics/top-root-causes')
  return data
}

export async function getMostFailingServices() {
  const { data } = await apiClient.get('/dashboard/analytics/most-failing-services')
  return data
}

export async function getIncidentGrowth() {
  const { data } = await apiClient.get('/dashboard/analytics/incident-growth')
  return data
}

export async function getRecoveryTime() {
  const { data } = await apiClient.get('/dashboard/analytics/recovery-time')
  return data
}

export default { getTopRootCauses, getMostFailingServices, getIncidentGrowth, getRecoveryTime }
