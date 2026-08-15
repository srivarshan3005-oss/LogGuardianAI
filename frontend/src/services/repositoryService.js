import apiClient from '../api/apiClient'

export async function listRepositories() {
  const { data } = await apiClient.get('/repositories')
  return data
}

export async function connectRepository(owner, name, branch) {
  const { data } = await apiClient.post('/repositories', { owner, name, branch: branch || undefined })
  return data
}

export async function syncRepository(id) {
  const { data } = await apiClient.post(`/repositories/${id}/sync`)
  return data
}

export async function disconnectRepository(id) {
  await apiClient.delete(`/repositories/${id}`)
}

export async function listFiles(id) {
  const { data } = await apiClient.get(`/repositories/${id}/files`)
  return data
}

export async function getFileContent(id, path) {
  const { data } = await apiClient.get(`/repositories/${id}/files/content`, { params: { path } })
  return data
}

export async function searchCode(query, repositoryId) {
  const { data } = await apiClient.get('/repositories/search', {
    params: { q: query, repository_id: repositoryId || undefined },
  })
  return data
}

export async function searchSymbols(query, repositoryId, kind) {
  const { data } = await apiClient.get('/repositories/symbols/search', {
    params: { q: query, repository_id: repositoryId || undefined, kind: kind || undefined },
  })
  return data
}

export async function getRepositoryStats(id) {
  const { data } = await apiClient.get(`/repositories/${id}/stats`)
  return data
}

// --- Cross-reference search --------------------------------------------------

export async function findReferences(symbol, repositoryId, limit) {
  const { data } = await apiClient.get('/repositories/references', {
    params: { symbol, repository_id: repositoryId || undefined, limit: limit || undefined },
  })
  return data
}

export async function getSymbolReferences(symbolId) {
  const { data } = await apiClient.get(`/repositories/symbols/${symbolId}/references`)
  return data
}

// --- Dependency graph ---------------------------------------------------------

export async function getDependencyGraph(id) {
  const { data } = await apiClient.get(`/repositories/${id}/dependencies`)
  return data
}

export async function getFileDependencies(id, path) {
  const { data } = await apiClient.get(`/repositories/${id}/files/dependencies`, { params: { path } })
  return data
}

// --- Call graph ----------------------------------------------------------------

export async function getCallGraph(id) {
  const { data } = await apiClient.get(`/repositories/${id}/calls/graph`)
  return data
}

export async function getSymbolCallNeighborhood(symbolId) {
  const { data } = await apiClient.get(`/repositories/symbols/${symbolId}/calls`)
  return data
}

// --- File history & commit analysis --------------------------------------------

export async function getFileHistory(id, path, refresh) {
  const { data } = await apiClient.get(`/repositories/${id}/files/history`, {
    params: { path, refresh: refresh || undefined },
  })
  return data
}

export async function syncCommitHistory(id, limit) {
  const { data } = await apiClient.post(`/repositories/${id}/commits/sync`, null, {
    params: { limit: limit || undefined },
  })
  return data
}

export async function getCommitAnalysis(id) {
  const { data } = await apiClient.get(`/repositories/${id}/commits/analysis`)
  return data
}

// --- Semantic search & explain --------------------------------------------------

export async function semanticSearch(query, repositoryId, limit) {
  const { data } = await apiClient.get('/repositories/search/semantic', {
    params: { q: query, repository_id: repositoryId || undefined, limit: limit || undefined },
  })
  return data
}

export async function explainCode(code, language) {
  const { data } = await apiClient.post('/repositories/explain', { code, language: language || undefined })
  return data
}

// --- AI code understanding -------------------------------------------------------

export async function getFileSummary(id, path) {
  const { data } = await apiClient.get(`/repositories/${id}/files/summary`, { params: { path } })
  return data
}

export async function getSymbolSummary(symbolId) {
  const { data } = await apiClient.get(`/repositories/symbols/${symbolId}/summary`)
  return data
}

export async function getRelatedFiles(id, path) {
  const { data } = await apiClient.get(`/repositories/${id}/files/related`, { params: { path } })
  return data
}

export async function getImpactedFiles(id, path) {
  const { data } = await apiClient.get(`/repositories/${id}/files/impacted`, { params: { path } })
  return data
}

export async function navigateRepository(id, query) {
  const { data } = await apiClient.get(`/repositories/${id}/navigate`, { params: { q: query } })
  return data
}

// --- Repository Context Graph -------------------------------------------------

export async function getGraphOverview(id, maxNodes) {
  const { data } = await apiClient.get(`/repositories/${id}/graph/overview`, {
    params: { max_nodes: maxNodes || undefined },
  })
  return data
}

export async function getGraphNeighbors(id, nodeId, depth) {
  const { data } = await apiClient.get(`/repositories/${id}/graph/neighbors`, {
    params: { node_id: nodeId, depth: depth || undefined },
  })
  return data
}

export async function getGraphShortestPath(id, fromNode, toNode) {
  const { data } = await apiClient.get(`/repositories/${id}/graph/path`, {
    params: { from_node: fromNode, to_node: toNode },
  })
  return data
}

export async function getDependencyChain(id, path, maxDepth) {
  const { data } = await apiClient.get(`/repositories/${id}/graph/dependency-chain`, {
    params: { path, max_depth: maxDepth || undefined },
  })
  return data
}

export async function getImpactGraph(id, path, maxDepth) {
  const { data } = await apiClient.get(`/repositories/${id}/graph/impact`, {
    params: { path, max_depth: maxDepth || undefined },
  })
  return data
}

// --- Repository Health Dashboard -----------------------------------------------

export async function getRepositoryHealth(id) {
  const { data } = await apiClient.get(`/repositories/${id}/health`)
  return data
}

// --- AI Incident Prediction Engine ------------------------------------------------

export async function getPredictionDashboard(id) {
  const { data } = await apiClient.get(`/repositories/${id}/predictions/dashboard`)
  return data
}

// --- Repository Diff Engine ------------------------------------------------------

export async function getRepositoryDiff(id, base, head, deepLimit) {
  const { data } = await apiClient.get(`/repositories/${id}/diff`, {
    params: { base, head, deep_limit: deepLimit || undefined },
  })
  return data
}

export async function getDiffBranches(id) {
  const { data } = await apiClient.get(`/repositories/${id}/diff/branches`)
  return data
}

export async function getDiffCommits(id, branch) {
  const { data } = await apiClient.get(`/repositories/${id}/diff/commits`, {
    params: { branch: branch || undefined },
  })
  return data
}

// --- AI Repository Assistant -----------------------------------------------------

export async function askAssistant(id, question, path) {
  const { data } = await apiClient.post(`/repositories/${id}/assistant/ask`, { question, path: path || undefined })
  return data
}

export async function getAssistantContext(id, query, path) {
  const { data } = await apiClient.get(`/repositories/${id}/assistant/context`, {
    params: { q: query || undefined, path: path || undefined },
  })
  return data
}

export async function getAssistantArchitecture(id) {
  const { data } = await apiClient.get(`/repositories/${id}/assistant/architecture`)
  return data
}

export async function getAssistantSuggestions(id, path) {
  const { data } = await apiClient.get(`/repositories/${id}/assistant/suggestions`, {
    params: { path: path || undefined },
  })
  return data
}

export async function assistantNavigate(id, query) {
  const { data } = await apiClient.get(`/repositories/${id}/assistant/navigate`, { params: { q: query } })
  return data
}

export async function listAssistantConversations(id) {
  const { data } = await apiClient.get(`/repositories/${id}/assistant/conversations`)
  return data
}

export async function createAssistantConversation(id, title) {
  const { data } = await apiClient.post(`/repositories/${id}/assistant/conversations`, { title: title || undefined })
  return data
}

export async function getAssistantConversation(id, conversationId) {
  const { data } = await apiClient.get(`/repositories/${id}/assistant/conversations/${conversationId}`)
  return data
}

export async function deleteAssistantConversation(id, conversationId) {
  await apiClient.delete(`/repositories/${id}/assistant/conversations/${conversationId}`)
}

export async function postAssistantMessage(id, conversationId, message, path) {
  const { data } = await apiClient.post(
    `/repositories/${id}/assistant/conversations/${conversationId}/messages`,
    { message, path: path || undefined },
  )
  return data
}

// --- AI Multi-Agent Framework -----------------------------------------------------

export async function askAgents(id, message, path, forceAgents) {
  const { data } = await apiClient.post(`/repositories/${id}/agents/ask`, {
    message, path: path || undefined, force_agents: forceAgents || undefined,
  })
  return data
}

export async function getAgentRun(id, runId) {
  const { data } = await apiClient.get(`/repositories/${id}/agents/runs/${runId}`)
  return data
}

export async function listAgentSessions(id) {
  const { data } = await apiClient.get(`/repositories/${id}/agents/sessions`)
  return data
}

export async function createAgentSession(id, title) {
  const { data } = await apiClient.post(`/repositories/${id}/agents/sessions`, { title: title || undefined })
  return data
}

export async function getAgentSession(id, sessionId) {
  const { data } = await apiClient.get(`/repositories/${id}/agents/sessions/${sessionId}`)
  return data
}

export async function deleteAgentSession(id, sessionId) {
  await apiClient.delete(`/repositories/${id}/agents/sessions/${sessionId}`)
}

export async function postAgentSessionMessage(id, sessionId, message, path, forceAgents) {
  const { data } = await apiClient.post(
    `/repositories/${id}/agents/sessions/${sessionId}/messages`,
    { message, path: path || undefined, force_agents: forceAgents || undefined },
  )
  return data
}

export async function getAgentDashboard(id, limit) {
  const { data } = await apiClient.get(`/repositories/${id}/agents/dashboard`, {
    params: { limit: limit || undefined },
  })
  return data
}

// --- Workflow Automation Engine -----------------------------------------------------

export async function listWorkflowStepTypes() {
  const { data } = await apiClient.get('/workflows/step-types')
  return data
}

export async function listWorkflows(repositoryId, isActive) {
  const { data } = await apiClient.get('/workflows', {
    params: { repository_id: repositoryId || undefined, is_active: isActive === undefined ? undefined : isActive },
  })
  return data
}

export async function getWorkflow(workflowId) {
  const { data } = await apiClient.get(`/workflows/${workflowId}`)
  return data
}

export async function createWorkflow(payload) {
  const { data } = await apiClient.post('/workflows', payload)
  return data
}

export async function updateWorkflow(workflowId, payload) {
  const { data } = await apiClient.put(`/workflows/${workflowId}`, payload)
  return data
}

export async function deleteWorkflow(workflowId) {
  await apiClient.delete(`/workflows/${workflowId}`)
}

export async function duplicateWorkflow(workflowId) {
  const { data } = await apiClient.post(`/workflows/${workflowId}/duplicate`)
  return data
}

export async function enableWorkflow(workflowId) {
  const { data } = await apiClient.post(`/workflows/${workflowId}/enable`)
  return data
}

export async function disableWorkflow(workflowId) {
  const { data } = await apiClient.post(`/workflows/${workflowId}/disable`)
  return data
}

export async function validateWorkflow(workflowId) {
  const { data } = await apiClient.post(`/workflows/${workflowId}/validate`)
  return data
}

export async function runWorkflow(workflowId, triggerContext) {
  const { data } = await apiClient.post(`/workflows/${workflowId}/run`, {
    trigger_context: triggerContext || undefined,
  })
  return data
}

export async function listWorkflowRuns(workflowId, limit) {
  const { data } = await apiClient.get(`/workflows/${workflowId}/runs`, { params: { limit: limit || undefined } })
  return data
}

export async function getWorkflowRun(workflowId, runId) {
  const { data } = await apiClient.get(`/workflows/${workflowId}/runs/${runId}`)
  return data
}

export async function cancelWorkflowRun(workflowId, runId) {
  const { data } = await apiClient.post(`/workflows/${workflowId}/runs/${runId}/cancel`)
  return data
}

export async function getWorkflowDashboard(repositoryId) {
  const { data } = await apiClient.get('/workflows/dashboard/summary', {
    params: { repository_id: repositoryId || undefined },
  })
  return data
}

export async function getWorkflowNotifications(repositoryId, limit) {
  const { data } = await apiClient.get('/workflows/notifications/feed', {
    params: { repository_id: repositoryId || undefined, limit: limit || undefined },
  })
  return data
}

export default {
  listRepositories, connectRepository, syncRepository, disconnectRepository,
  listFiles, getFileContent, searchCode, searchSymbols, getRepositoryStats,
  findReferences, getSymbolReferences,
  getDependencyGraph, getFileDependencies,
  getCallGraph, getSymbolCallNeighborhood,
  getFileHistory, syncCommitHistory, getCommitAnalysis,
  semanticSearch, explainCode,
  getFileSummary, getSymbolSummary, getRelatedFiles, getImpactedFiles, navigateRepository,
  getGraphOverview, getGraphNeighbors, getGraphShortestPath, getDependencyChain, getImpactGraph,
  getRepositoryHealth,
  getPredictionDashboard,
  getRepositoryDiff, getDiffBranches, getDiffCommits,
  askAssistant, getAssistantContext, getAssistantArchitecture, getAssistantSuggestions, assistantNavigate,
  listAssistantConversations, createAssistantConversation, getAssistantConversation,
  deleteAssistantConversation, postAssistantMessage,
  askAgents, getAgentRun, listAgentSessions, createAgentSession, getAgentSession, deleteAgentSession,
  postAgentSessionMessage, getAgentDashboard,
  listWorkflowStepTypes, listWorkflows, getWorkflow, createWorkflow, updateWorkflow, deleteWorkflow,
  duplicateWorkflow, enableWorkflow, disableWorkflow, validateWorkflow, runWorkflow, listWorkflowRuns,
  getWorkflowRun, cancelWorkflowRun, getWorkflowDashboard, getWorkflowNotifications,
}
