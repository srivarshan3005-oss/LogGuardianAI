import apiClient, { API_URL, tokenStore, tryRefreshToken, notifyUnauthorized } from '../api/apiClient'
import { createSSEParser } from './sse'

// ---------- REST ----------
const data = (res) => res.data

export const listConversations = ({ q, folderId, unfiled, limit = 50, offset = 0 } = {}) =>
  apiClient
    .get('/conversations', { params: { q: q || undefined, folder_id: folderId || undefined, unfiled: unfiled || undefined, limit, offset } })
    .then(data)
export const createConversation = (body = {}) => apiClient.post('/conversations', body).then(data)
export const getConversation = (id) => apiClient.get(`/conversations/${id}`).then(data)
export const updateConversation = (id, body) => apiClient.patch(`/conversations/${id}`, body).then(data)
export const deleteConversation = (id) => apiClient.delete(`/conversations/${id}`).then(data)

export const listFolders = () => apiClient.get('/conversation-folders').then(data)
export const createFolder = (name) => apiClient.post('/conversation-folders', { name }).then(data)
export const renameFolder = (id, name) => apiClient.patch(`/conversation-folders/${id}`, { name }).then(data)
export const deleteFolder = (id) => apiClient.delete(`/conversation-folders/${id}`).then(data)

export const getChatModels = () => apiClient.get('/ai/chat/models').then(data)
export const getProviderHealth = () => apiClient.get('/ai/chat/health', { timeout: 30000 }).then(data)
export const testProvider = (provider, model) =>
  apiClient.post('/ai/chat/test', { provider, model: model || undefined }, { timeout: 60000 }).then(data)

// ---------- attachments ----------
export const uploadAttachment = (conversationId, file, { onProgress, signal } = {}) => {
  const form = new FormData()
  form.append('file', file)
  return apiClient
    .post(`/conversations/${conversationId}/attachments`, form, {
      timeout: 120000,
      signal,
      onUploadProgress: (e) => onProgress?.(e.total ? e.loaded / e.total : null),
    })
    .then(data)
}
export const getAttachment = (id) => apiClient.get(`/attachments/${id}`).then(data)
export const getAttachmentText = (id, { offset = 0, limit = 20000 } = {}) =>
  apiClient.get(`/attachments/${id}/text`, { params: { offset, limit } }).then(data)
export const searchAttachment = (id, q) => apiClient.get(`/attachments/${id}/search`, { params: { q } }).then(data)
export const searchConversationAttachments = (conversationId, q, limit = 20) => apiClient.get(`/conversations/${conversationId}/attachments/search`, { params: { q, limit } }).then(data)
export const downloadExtractedTable = async (id, tableIndex) => { const res = await apiClient.get(`/attachments/${id}/tables/${tableIndex}.csv`, { responseType: 'blob' }); const url = URL.createObjectURL(res.data); try { const a = document.createElement('a'); a.href = url; a.download = `table-${tableIndex + 1}.csv`; document.body.appendChild(a); a.click(); a.remove() } finally { setTimeout(() => URL.revokeObjectURL(url), 1000) } }
export const deleteAttachment = (id) => apiClient.delete(`/attachments/${id}`).then(data)

/** Downloads through axios so the Authorization header is sent (a plain <a href> could not). */
export async function downloadAttachment(id, filename) {
  const res = await apiClient.get(`/attachments/${id}/download`, { responseType: 'blob', timeout: 120000 })
  const url = URL.createObjectURL(res.data)
  try {
    const a = document.createElement('a')
    a.href = url
    a.download = filename
    document.body.appendChild(a)
    a.click()
    document.body.removeChild(a)
  } finally {
    setTimeout(() => URL.revokeObjectURL(url), 1000)
  }
}

// ---------- streaming (SSE over fetch; axios cannot stream in browsers) ----------
export class StreamError extends Error {
  constructor(message, { status = null, kind = 'unknown' } = {}) {
    super(message)
    this.name = 'StreamError'
    this.status = status
    this.kind = kind
  }
}

async function openStream(path, body, signal) {
  const doFetch = () =>
    fetch(`${API_URL}${path}`, {
      method: 'POST',
      signal,
      headers: {
        'Content-Type': 'application/json',
        Accept: 'text/event-stream',
        ...(tokenStore.get() ? { Authorization: `Bearer ${tokenStore.get()}` } : {}),
      },
      body: JSON.stringify(body),
    })

  let res = await doFetch()
  if (res.status === 401 && (await tryRefreshToken())) res = await doFetch()
  if (res.status === 401) {
    notifyUnauthorized()
    throw new StreamError('Your session has expired. Please sign in again.', { status: 401, kind: 'auth' })
  }
  if (!res.ok) {
    let detail = ''
    try {
      const j = await res.json()
      detail = Array.isArray(j.detail) ? j.detail.map((d) => d.msg).join('; ') : j.detail
    } catch {
      // non-JSON error body
    }
    const fallback = res.status === 429 ? 'Too many requests. Please wait a moment and try again.' : `Request failed (HTTP ${res.status}).`
    throw new StreamError(detail || fallback, { status: res.status, kind: res.status === 429 ? 'rate_limit' : res.status === 409 ? 'busy' : 'unknown' })
  }
  return res
}

/**
 * Runs one streamed generation. Calls onEvent({event, data}) for every SSE event
 * (meta, provider, notice, delta, usage, done, error). Resolves when the stream
 * ends; rejects with StreamError for HTTP-level failures. Aborting `signal`
 * stops reading (the server then saves the partial answer as "stopped") and
 * resolves quietly.
 */
export async function streamGeneration(path, body, { signal, onEvent }) {
  const res = await openStream(path, body, signal)
  const reader = res.body.getReader()
  const decoder = new TextDecoder()
  const parser = createSSEParser(onEvent)
  try {
    for (;;) {
      const { value, done } = await reader.read()
      if (done) break
      parser.feed(decoder.decode(value, { stream: true }))
    }
    parser.feed(decoder.decode())
    parser.flush()
  } catch (err) {
    if (err?.name === 'AbortError' || signal?.aborted) return
    throw new StreamError('The connection was interrupted.', { kind: 'unavailable' })
  }
}

export const streamSend = (conversationId, body, opts) => streamGeneration(`/conversations/${conversationId}/messages`, body, opts)
export const streamEdit = (conversationId, messageId, body, opts) =>
  streamGeneration(`/conversations/${conversationId}/messages/${messageId}/edit`, body, opts)
export const streamRegenerate = (conversationId, body, opts) => streamGeneration(`/conversations/${conversationId}/regenerate`, body, opts)
