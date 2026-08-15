import apiClient from '../api/apiClient'

export async function listIncidents() {
  const { data } = await apiClient.get('/incidents/')
  return data
}

export async function getIncident(id) {
  const { data } = await apiClient.get(`/incidents/${id}`)
  return data
}

export async function rebuildIncidents() {
  const { data } = await apiClient.post('/incidents/rebuild')
  return data
}

export default { listIncidents, getIncident, rebuildIncidents }
