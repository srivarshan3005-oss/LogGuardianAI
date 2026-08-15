import apiClient from '../api/apiClient'

export async function listKnowledgeBase({ query, severity } = {}) {
  const params = {}
  if (query) params.query = query
  if (severity && severity !== 'ALL') params.severity = severity
  const { data } = await apiClient.get('/knowledge-base/', { params })
  return data
}

export async function compareEntries(ids) {
  const { data } = await apiClient.get('/knowledge-base/compare', {
    params: { ids: ids.join(',') },
  })
  return data
}

export async function getConfidenceTrend() {
  const { data } = await apiClient.get('/knowledge-base/confidence-trend')
  return data
}

export default { listKnowledgeBase, compareEntries, getConfidenceTrend }
