import apiClient from '../api/apiClient'

export async function getSystemHealth() {
  const { data } = await apiClient.get('/health/system')
  return data
}

export default { getSystemHealth }
