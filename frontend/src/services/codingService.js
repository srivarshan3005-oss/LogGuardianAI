import apiClient from '../api/apiClient'

export async function listCodingProjects() { return (await apiClient.get('/coding/projects')).data }
export async function importCodingProject(file, name) {
  const form = new FormData(); form.append('file', file); if (name) form.append('name', name)
  return (await apiClient.post('/coding/projects/import', form, { headers: { 'Content-Type': 'multipart/form-data' } })).data
}
export async function getCodingAnalysis(id) { return (await apiClient.get(`/coding/projects/${id}/analysis`)).data }
export async function getCodingFindings(id) { return (await apiClient.get(`/coding/projects/${id}/findings`)).data }
export async function getCodingChecks(id) { return (await apiClient.get(`/coding/projects/${id}/checks`)).data }
export async function executeCodingCheck(id, command_id) { return (await apiClient.post(`/coding/projects/${id}/execute`, { command_id })).data }
export async function createCodingCheckpoint(id) { return (await apiClient.post(`/coding/projects/${id}/checkpoints`)).data }
export async function listCodingCheckpoints(id) { return (await apiClient.get(`/coding/projects/${id}/checkpoints`)).data }
export async function listCodingRepairs(id) { return (await apiClient.get(`/coding/projects/${id}/repairs`)).data }
export async function listCodingExecutions(id) { return (await apiClient.get(`/coding/projects/${id}/executions`)).data }
export async function proposeCodingPatch(id, unified_diff) { return (await apiClient.post(`/coding/projects/${id}/patches`, { unified_diff })).data }
export async function decideCodingPatch(id, patchId, approved) { return (await apiClient.post(`/coding/projects/${id}/patches/${patchId}/approve`, { approved })).data }
