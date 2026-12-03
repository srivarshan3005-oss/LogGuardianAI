import apiClient from '../api/apiClient'

export async function getStats() {
  const { data } = await apiClient.get('/dashboard/stats')
  return data
}

export async function getHourlyTrend() {
  const { data } = await apiClient.get('/dashboard/trend/hourly')
  return data
}

export async function getWeeklyTrend() {
  const { data } = await apiClient.get('/dashboard/trend/weekly')
  return data
}

export async function getMonthlyTrend() {
  const { data } = await apiClient.get('/dashboard/trend/monthly')
  return data
}

export async function getInfrastructureSummary() {
  const { data } = await apiClient.get('/dashboard/infrastructure')
  return data
}

export default { getStats, getHourlyTrend, getWeeklyTrend, getMonthlyTrend, getInfrastructureSummary }
