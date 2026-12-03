import apiClient from '../api/apiClient'

// Real backend integration for the plugin marketplace.
//  - /v1/plugin-runtime/*  : signed-package lifecycle (verification, requests, approvals, audit). Server-enforced RBAC.
//  - /v1/plugins/catalog   : curated, METADATA-ONLY declarations. Never installable and never executable.
// This module never decides anything about security: it only transports requests and returns what the server says.

const RT = '/v1/plugin-runtime'
const data = (res) => res.data

/** Turns any normalized/raw API error into a displayable string (FastAPI may return an array of validation errors). */
export function errorText(err, fallback = 'Request failed.') {
  const m = err?.message
  if (typeof m === 'string' && m) return m
  if (Array.isArray(m)) return m.map((x) => x?.msg || String(x)).join('; ')
  return fallback
}

/** True when the server says the runtime is switched off / unconfigured (HTTP 503): execution stays BLOCKED. */
export const isRuntimeBlocked = (err) => err?.status === 503

const form = (file, fields = {}) => {
  const f = new FormData()
  f.append('package', file)
  Object.entries(fields).forEach(([k, v]) => { if (v !== undefined && v !== null) f.append(k, typeof v === 'string' ? v : JSON.stringify(v)) })
  return f
}
const UPLOAD = { timeout: 120000 }

// --- catalogue (metadata only) -------------------------------------------------------------------------------
export const getCatalogue = ({ query = '', category = '' } = {}) =>
  apiClient.get('/v1/plugins/catalog', { params: { ...(query ? { query } : {}), ...(category ? { category } : {}) } }).then(data)

// --- runtime -------------------------------------------------------------------------------------------------
export const getOverview = () => apiClient.get(`${RT}/overview`).then(data)
export const getStatus = () => apiClient.get(`${RT}/status`).then(data)
export const inspectPackage = (file) => apiClient.post(`${RT}/inspect`, form(file), UPLOAD).then(data)

export const requestInstall = (file, { permissions = [], hosts = null, config = {} } = {}) =>
  apiClient.post(`${RT}/requests/install`, form(file, { requested_permissions: permissions, requested_hosts: hosts, config }), UPLOAD).then(data)
export const installPackage = (file, { permissions = [], hosts = null, config = {} } = {}) =>
  apiClient.post(`${RT}/install`, form(file, { granted_permissions: permissions, granted_hosts: hosts, config }), UPLOAD).then(data)
export const updatePackage = (pluginId, file, { permissions = [], hosts = null, config = {} } = {}) =>
  apiClient.post(`${RT}/${encodeURIComponent(pluginId)}/update`, form(file, { granted_permissions: permissions, granted_hosts: hosts, config }), UPLOAD).then(data)

export const listRequests = (status) => apiClient.get(`${RT}/requests`, { params: status ? { status } : {} }).then(data)
export const approveRequest = (id, body = {}) => apiClient.post(`${RT}/requests/${encodeURIComponent(id)}/approve`, body).then(data)
export const denyRequest = (id, note = '') => apiClient.post(`${RT}/requests/${encodeURIComponent(id)}/deny`, { note }).then(data)
export const cancelRequest = (id) => apiClient.post(`${RT}/requests/${encodeURIComponent(id)}/cancel`).then(data)

export const getInstalledDetail = (pluginId) => apiClient.get(`${RT}/installed/${encodeURIComponent(pluginId)}`).then(data)
export const saveConfig = (pluginId, config) => apiClient.put(`${RT}/${encodeURIComponent(pluginId)}/config`, { config }).then(data)
export const enablePlugin = (pluginId) => apiClient.post(`${RT}/${encodeURIComponent(pluginId)}/enable`).then(data)
export const disablePlugin = (pluginId) => apiClient.post(`${RT}/${encodeURIComponent(pluginId)}/disable`).then(data)
export const rollbackPlugin = (pluginId) => apiClient.post(`${RT}/${encodeURIComponent(pluginId)}/rollback`).then(data)
export const uninstallPlugin = (pluginId) => apiClient.delete(`${RT}/${encodeURIComponent(pluginId)}`).then(data)
export const getVersions = (pluginId) => apiClient.get(`${RT}/${encodeURIComponent(pluginId)}/versions`).then(data)
export const getLogs = (pluginId) => apiClient.get(`${RT}/${encodeURIComponent(pluginId)}/logs`).then(data)
export const getAudit = (pluginId) => apiClient.get(`${RT}/audit`, { params: pluginId ? { plugin_id: pluginId } : {} }).then(data)
export const listApprovals = (status) => apiClient.get(`${RT}/approvals`, { params: status ? { status } : {} }).then(data)
export const approveToolCall = (id) => apiClient.post(`${RT}/approvals/${encodeURIComponent(id)}/approve`).then(data)
export const denyToolCall = (id) => apiClient.post(`${RT}/approvals/${encodeURIComponent(id)}/deny`).then(data)
export const getFailures = () => apiClient.get(`${RT}/failures`).then(data)
