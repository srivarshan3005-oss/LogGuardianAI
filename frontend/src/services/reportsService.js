import apiClient from '../api/apiClient'

export async function getMarkdownReport(kind = 'incident') {
  const { data } = await apiClient.get('/reports/markdown', { params: { kind } })
  return data // raw markdown string
}

export async function getHtmlReport(kind = 'incident') {
  const { data } = await apiClient.get('/reports/html', { params: { kind } })
  return data // raw html string
}

export async function downloadCsvReport() {
  const response = await apiClient.get('/reports/csv', { responseType: 'blob' })
  return response.data // Blob
}

export default { getMarkdownReport, getHtmlReport, downloadCsvReport }
