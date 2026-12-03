import apiClient from '../api/apiClient'

export async function uploadText(text) {
  const { data } = await apiClient.post('/logs/upload/text', { text })
  return data // { ingested }
}

export async function uploadFiles(files) {
  const form = new FormData()
  files.forEach((file) => form.append('files', file))
  const { data } = await apiClient.post('/logs/upload/files', form, {
    headers: { 'Content-Type': 'multipart/form-data' },
  })
  return data // { ingested, skipped_archives }
}

export async function searchLogs(filters = {}) {
  const params = {}
  if (filters.query) params.query = filters.query
  if (filters.level && filters.level !== 'ALL') params.level = filters.level
  if (filters.service && filters.service !== 'ALL') params.service = filters.service
  if (filters.dateFrom) params.date_from = filters.dateFrom
  if (filters.dateTo) params.date_to = filters.dateTo
  params.limit = filters.limit || 200

  const { data } = await apiClient.get('/logs/', { params })
  return data
}

export default { uploadText, uploadFiles, searchLogs }
