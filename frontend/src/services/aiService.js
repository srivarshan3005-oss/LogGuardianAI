import apiClient from '../api/apiClient'

export async function getAnalysis(incidentId, { refresh = false } = {}) {
  const { data } = await apiClient.get(`/incidents/${incidentId}/analysis`, {
    params: refresh ? { refresh: true } : {},
  })
  return data
}

export async function generateRunbook(incidentId) {
  const { data } = await apiClient.post(`/incidents/${incidentId}/runbook`)
  return data
}

export async function getSimilarIncidents(incidentId) {
  const { data } = await apiClient.get(`/incidents/${incidentId}/similar`)
  return data
}

export async function sendChatMessage(message) {
  const { data } = await apiClient.post('/chat/', { message })
  return data
}

export default { getAnalysis, generateRunbook, getSimilarIncidents, sendChatMessage }
