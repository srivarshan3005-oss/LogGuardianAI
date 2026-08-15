import apiClient from '../api/apiClient'

// --- Workspace CRUD -------------------------------------------------------------

export async function listWorkspaces() {
  const { data } = await apiClient.get('/workspaces')
  return data
}

export async function createWorkspace(payload) {
  const { data } = await apiClient.post('/workspaces', payload)
  return data
}

export async function getWorkspace(id) {
  const { data } = await apiClient.get(`/workspaces/${id}`)
  return data
}

export async function updateWorkspace(id, payload) {
  const { data } = await apiClient.patch(`/workspaces/${id}`, payload)
  return data
}

export async function deleteWorkspace(id) {
  await apiClient.delete(`/workspaces/${id}`)
}

// --- Members ---------------------------------------------------------------------

export async function listMembers(id) {
  const { data } = await apiClient.get(`/workspaces/${id}/members`)
  return data
}

export async function addMember(id, username, role) {
  const { data } = await apiClient.post(`/workspaces/${id}/members`, { username, role })
  return data
}

export async function updateMemberRole(id, userId, role) {
  const { data } = await apiClient.patch(`/workspaces/${id}/members/${userId}`, { role })
  return data
}

export async function removeMember(id, userId) {
  await apiClient.delete(`/workspaces/${id}/members/${userId}`)
}

// --- Discussions -------------------------------------------------------------------

export async function listDiscussions(id, status) {
  const { data } = await apiClient.get(`/workspaces/${id}/discussions`, { params: { status: status || undefined } })
  return data
}

export async function getDiscussion(id, discussionId) {
  const { data } = await apiClient.get(`/workspaces/${id}/discussions/${discussionId}`)
  return data
}

export async function createDiscussion(id, payload) {
  const { data } = await apiClient.post(`/workspaces/${id}/discussions`, payload)
  return data
}

export async function replyToDiscussion(id, discussionId, body) {
  const { data } = await apiClient.post(`/workspaces/${id}/discussions/${discussionId}/replies`, { body })
  return data
}

export async function editReply(id, discussionId, replyId, body) {
  const { data } = await apiClient.patch(
    `/workspaces/${id}/discussions/${discussionId}/replies/${replyId}`, { body },
  )
  return data
}

export async function deleteReply(id, discussionId, replyId) {
  await apiClient.delete(`/workspaces/${id}/discussions/${discussionId}/replies/${replyId}`)
}

export async function resolveDiscussion(id, discussionId) {
  const { data } = await apiClient.post(`/workspaces/${id}/discussions/${discussionId}/resolve`)
  return data
}

export async function reopenDiscussion(id, discussionId) {
  const { data } = await apiClient.post(`/workspaces/${id}/discussions/${discussionId}/reopen`)
  return data
}

// --- Code review (reuses the existing Repository Diff Engine) ----------------------

export async function listReviews(id, status) {
  const { data } = await apiClient.get(`/workspaces/${id}/reviews`, { params: { status: status || undefined } })
  return data
}

export async function getReview(id, reviewId) {
  const { data } = await apiClient.get(`/workspaces/${id}/reviews/${reviewId}`)
  return data
}

export async function createReview(id, payload) {
  const { data } = await apiClient.post(`/workspaces/${id}/reviews`, payload)
  return data
}

export async function getReviewDiff(id, reviewId) {
  const { data } = await apiClient.get(`/workspaces/${id}/reviews/${reviewId}/diff`)
  return data
}

export async function updateReview(id, reviewId, payload) {
  const { data } = await apiClient.patch(`/workspaces/${id}/reviews/${reviewId}`, payload)
  return data
}

export async function addReviewComment(id, reviewId, payload) {
  const { data } = await apiClient.post(`/workspaces/${id}/reviews/${reviewId}/comments`, payload)
  return data
}

export async function resolveReviewComment(id, reviewId, commentId) {
  const { data } = await apiClient.post(`/workspaces/${id}/reviews/${reviewId}/comments/${commentId}/resolve`)
  return data
}

// --- Activity + notifications (reuse the existing AuditLog) ------------------------

export async function getActivity(id, limit) {
  const { data } = await apiClient.get(`/workspaces/${id}/activity`, { params: { limit: limit || undefined } })
  return data
}

export async function getNotifications(id, limit) {
  const { data } = await apiClient.get(`/workspaces/${id}/notifications`, { params: { limit: limit || undefined } })
  return data
}

// --- Shared AI analysis (delegates to the existing AI/analysis engines) ------------

export async function requestAIAnalysis(id, payload) {
  const { data } = await apiClient.post(`/workspaces/${id}/ai-analysis`, payload)
  return data
}

// --- Dashboard ---------------------------------------------------------------------

export async function getDashboard(id) {
  const { data } = await apiClient.get(`/workspaces/${id}/dashboard`)
  return data
}
