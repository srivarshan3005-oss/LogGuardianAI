import apiClient from '../api/apiClient'

export async function generateMessage(incidentId, channel, enhance = false) {
  const { data } = await apiClient.post(`/incidents/${incidentId}/comms`, { channel, enhance })
  return data // { message, source }
}

export default { generateMessage }
