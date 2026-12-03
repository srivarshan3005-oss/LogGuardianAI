import apiClient from '../api/apiClient'

// --- Connections -------------------------------------------------------------

export async function listConnections() {
  const { data } = await apiClient.get('/infrastructure/connections')
  return data
}

export async function createConnection(payload) {
  const { data } = await apiClient.post('/infrastructure/connections', payload)
  return data
}

export async function getConnection(id) {
  const { data } = await apiClient.get(`/infrastructure/connections/${id}`)
  return data
}

export async function updateConnection(id, payload) {
  const { data } = await apiClient.patch(`/infrastructure/connections/${id}`, payload)
  return data
}

export async function deleteConnection(id) {
  await apiClient.delete(`/infrastructure/connections/${id}`)
}

export async function testConnection(id) {
  const { data } = await apiClient.post(`/infrastructure/connections/${id}/test`)
  return data
}

// --- Dashboard -------------------------------------------------------------

export async function getOverview() {
  const { data } = await apiClient.get('/infrastructure/overview')
  return data
}

export async function getDockerHealth() {
  const { data } = await apiClient.get('/infrastructure/docker')
  return data
}

export async function getKubernetesHealth() {
  const { data } = await apiClient.get('/infrastructure/kubernetes')
  return data
}

export async function getCicdHealth() {
  const { data } = await apiClient.get('/infrastructure/cicd')
  return data
}

// --- Events -------------------------------------------------------------

export async function listEvents(params = {}) {
  const { data } = await apiClient.get('/infrastructure/events', { params })
  return data
}

// --- Deployment timeline & correlation -------------------------------------------------------------

export async function getDeploymentTimeline(params = {}) {
  const { data } = await apiClient.get('/infrastructure/deployments/timeline', { params })
  return data
}

export async function getDeploymentCorrelation(eventId) {
  const { data } = await apiClient.get(`/infrastructure/deployments/${eventId}/correlation`)
  return data
}
