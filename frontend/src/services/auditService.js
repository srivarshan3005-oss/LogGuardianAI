import apiClient from '../api/apiClient'

// Admin-only audit trail — see backend app/routers/audit.py. Scoped
// server-side to the caller's own organization; the backend returns 403
// for non-admin users.

export async function getAuditLog(filters = {}) {
  const params = {}
  if (filters.action) params.action = filters.action
  if (filters.entityType) params.entity_type = filters.entityType
  if (filters.actorUserId) params.actor_user_id = filters.actorUserId
  if (filters.startDate) params.start_date = filters.startDate
  if (filters.endDate) params.end_date = filters.endDate
  if (filters.limit) params.limit = filters.limit
  if (filters.offset) params.offset = filters.offset

  const { data } = await apiClient.get('/audit-log', { params })
  return data
}

export async function getAuditLogActions() {
  const { data } = await apiClient.get('/audit-log/actions')
  return data
}
