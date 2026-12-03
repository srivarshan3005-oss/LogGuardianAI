import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'

const mocks = vi.hoisted(() => ({
  client: { get: vi.fn(), post: vi.fn(), patch: vi.fn(), delete: vi.fn() },
  token: { value: 'tok-1' },
  tryRefreshToken: vi.fn(),
  notifyUnauthorized: vi.fn(),
}))

vi.mock('../../api/apiClient', () => ({
  default: mocks.client,
  API_URL: 'http://api.test/api',
  tokenStore: { get: () => mocks.token.value },
  tryRefreshToken: mocks.tryRefreshToken,
  notifyUnauthorized: mocks.notifyUnauthorized,
}))

import * as svc from '../chatService'

function streamOf(chunks, { hang = false } = {}) {
  const enc = new TextEncoder()
  return new ReadableStream({
    start(controller) {
      chunks.forEach((c) => controller.enqueue(enc.encode(c)))
      if (!hang) controller.close()
    },
  })
}
const okResponse = (chunks, opts) => ({ ok: true, status: 200, body: streamOf(chunks, opts) })
const errResponse = (status, json) => ({ ok: false, status, json: async () => json })

beforeEach(() => {
  mocks.token.value = 'tok-1'
  mocks.tryRefreshToken.mockReset()
  mocks.notifyUnauthorized.mockReset()
  Object.values(mocks.client).forEach((f) => f.mockReset())
})
afterEach(() => vi.unstubAllGlobals())

describe('REST helpers', () => {
  it('maps list params to the API names and drops empty ones', async () => {
    mocks.client.get.mockResolvedValue({ data: { items: [] } })
    await svc.listConversations({ q: 'abc', folderId: 'FLD-1', limit: 20, offset: 40 })
    expect(mocks.client.get).toHaveBeenCalledWith('/conversations', { params: { q: 'abc', folder_id: 'FLD-1', unfiled: undefined, limit: 20, offset: 40 } })
    await svc.listConversations({ unfiled: true })
    expect(mocks.client.get.mock.calls[1][1].params).toMatchObject({ q: undefined, folder_id: undefined, unfiled: true })
  })

  it('calls the documented endpoints and returns response data', async () => {
    mocks.client.post.mockResolvedValue({ data: { id: 'C1' } })
    mocks.client.patch.mockResolvedValue({ data: { id: 'C1', title: 'x' } })
    mocks.client.delete.mockResolvedValue({ data: '' })
    expect(await svc.createConversation({ title: 't' })).toEqual({ id: 'C1' })
    expect(await svc.updateConversation('C1', { pinned: true })).toEqual({ id: 'C1', title: 'x' })
    await svc.deleteConversation('C1')
    expect(mocks.client.delete).toHaveBeenCalledWith('/conversations/C1')
    await svc.createFolder('Work')
    expect(mocks.client.post).toHaveBeenLastCalledWith('/conversation-folders', { name: 'Work' })
    await svc.renameFolder('F1', 'Home')
    expect(mocks.client.patch).toHaveBeenLastCalledWith('/conversation-folders/F1', { name: 'Home' })
    await svc.deleteFolder('F1')
    await svc.testProvider('ollama')
    expect(mocks.client.post).toHaveBeenLastCalledWith('/ai/chat/test', { provider: 'ollama', model: undefined }, { timeout: 60000 })
  })
})

describe('attachment helpers', () => {
  it('uploads as multipart with progress, a long timeout and an abort signal', async () => {
    mocks.client.post.mockImplementation(async (_url, _form, cfg) => { cfg.onUploadProgress({ loaded: 5, total: 10 }); return { data: { id: 'ATT-1' } } })
    const onProgress = vi.fn()
    const controller = new AbortController()
    const file = new File(['hello'], 'a.txt', { type: 'text/plain' })
    expect(await svc.uploadAttachment('C1', file, { onProgress, signal: controller.signal })).toEqual({ id: 'ATT-1' })
    const [url, form, cfg] = mocks.client.post.mock.calls[0]
    expect(url).toBe('/conversations/C1/attachments')
    expect(form).toBeInstanceOf(FormData)
    expect(form.get('file').name).toBe('a.txt')
    expect(cfg).toMatchObject({ timeout: 120000, signal: controller.signal })
    expect(onProgress).toHaveBeenCalledWith(0.5)
  })

  it('reports unknown progress as null and uses the documented endpoints', async () => {
    mocks.client.post.mockImplementation(async (_u, _f, cfg) => { cfg.onUploadProgress({ loaded: 5, total: 0 }); return { data: {} } })
    const onProgress = vi.fn()
    await svc.uploadAttachment('C1', new File(['x'], 'a.txt'), { onProgress })
    expect(onProgress).toHaveBeenCalledWith(null)
    mocks.client.get.mockResolvedValue({ data: {} })
    mocks.client.delete.mockResolvedValue({ data: '' })
    await svc.getAttachment('A1')
    await svc.getAttachmentText('A1', { offset: 10, limit: 50 })
    await svc.searchAttachment('A1', 'needle')
    await svc.deleteAttachment('A1')
    expect(mocks.client.get.mock.calls.map((c) => [c[0], c[1]?.params])).toEqual([
      ['/attachments/A1', undefined], ['/attachments/A1/text', { offset: 10, limit: 50 }], ['/attachments/A1/search', { q: 'needle' }],
    ])
    expect(mocks.client.delete).toHaveBeenCalledWith('/attachments/A1')
  })

  it('downloads via an authenticated blob request and cleans up the object URL', async () => {
    vi.useFakeTimers()
    const blob = new Blob(['data'])
    mocks.client.get.mockResolvedValue({ data: blob })
    const create = vi.fn().mockReturnValue('blob:xyz')
    const revoke = vi.fn()
    vi.stubGlobal('URL', { createObjectURL: create, revokeObjectURL: revoke })
    const clicked = []
    const origCreate = document.createElement.bind(document)
    vi.spyOn(document, 'createElement').mockImplementation((tag) => {
      const el = origCreate(tag)
      if (tag === 'a') el.click = () => clicked.push({ href: el.href, download: el.download })
      return el
    })
    await svc.downloadAttachment('A1', 'report.pdf')
    expect(mocks.client.get).toHaveBeenCalledWith('/attachments/A1/download', { responseType: 'blob', timeout: 120000 })
    expect(create).toHaveBeenCalledWith(blob)
    expect(clicked).toEqual([{ href: 'blob:xyz', download: 'report.pdf' }])
    expect(document.querySelector('a[download]')).toBeNull()
    vi.advanceTimersByTime(1500)
    expect(revoke).toHaveBeenCalledWith('blob:xyz')
    vi.useRealTimers()
    vi.restoreAllMocks()
  })
})

describe('streamGeneration', () => {
  it('POSTs with auth + JSON body and delivers events across arbitrary chunk splits', async () => {
    const fetchMock = vi.fn().mockResolvedValue(okResponse([
      'event: meta\ndata: {"assistant_message_id":"A1"}\n\nevent: del', 'ta\ndata: {"text":"Hel"}\n\nevent: delta\ndata: {"te', 'xt":"lo"}\n\nevent: done\ndata: {}\n\n',
    ]))
    vi.stubGlobal('fetch', fetchMock)
    const events = []
    await svc.streamSend('C1', { content: 'hi', provider: 'ollama' }, { onEvent: (e) => events.push(e) })
    const [url, init] = fetchMock.mock.calls[0]
    expect(url).toBe('http://api.test/api/conversations/C1/messages')
    expect(init.method).toBe('POST')
    expect(init.headers.Authorization).toBe('Bearer tok-1')
    expect(init.headers.Accept).toBe('text/event-stream')
    expect(JSON.parse(init.body)).toEqual({ content: 'hi', provider: 'ollama' })
    expect(events.map((e) => e.event)).toEqual(['meta', 'delta', 'delta', 'done'])
    expect(events.filter((e) => e.event === 'delta').map((e) => e.data.text).join('')).toBe('Hello')
  })

  it('uses the right paths for edit and regenerate', async () => {
    const fetchMock = vi.fn().mockImplementation(async () => okResponse(['event: done\ndata: {}\n\n']))
    vi.stubGlobal('fetch', fetchMock)
    await svc.streamEdit('C1', 'M9', { content: 'x' }, { onEvent: () => {} })
    await svc.streamRegenerate('C1', {}, { onEvent: () => {} })
    expect(fetchMock.mock.calls[0][0]).toBe('http://api.test/api/conversations/C1/messages/M9/edit')
    expect(fetchMock.mock.calls[1][0]).toBe('http://api.test/api/conversations/C1/regenerate')
  })

  it('refreshes the token once on 401 and retries', async () => {
    const fetchMock = vi.fn()
      .mockResolvedValueOnce(errResponse(401, {}))
      .mockResolvedValueOnce(okResponse(['event: done\ndata: {}\n\n']))
    vi.stubGlobal('fetch', fetchMock)
    mocks.tryRefreshToken.mockImplementation(async () => { mocks.token.value = 'tok-2'; return true })
    const events = []
    await svc.streamSend('C1', { content: 'x' }, { onEvent: (e) => events.push(e) })
    expect(fetchMock).toHaveBeenCalledTimes(2)
    expect(fetchMock.mock.calls[1][1].headers.Authorization).toBe('Bearer tok-2')
    expect(events).toHaveLength(1)
  })

  it('signs the user out when the refresh fails', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(errResponse(401, {})))
    mocks.tryRefreshToken.mockResolvedValue(false)
    await expect(svc.streamSend('C1', { content: 'x' }, { onEvent: () => {} })).rejects.toMatchObject({ status: 401, kind: 'auth' })
    expect(mocks.notifyUnauthorized).toHaveBeenCalledTimes(1)
  })

  it('turns HTTP errors into StreamError with the server detail', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(errResponse(409, { detail: 'This conversation is already generating a response.' })))
    await expect(svc.streamSend('C1', { content: 'x' }, { onEvent: () => {} })).rejects.toMatchObject({ kind: 'busy', status: 409, message: 'This conversation is already generating a response.' })

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(errResponse(429, {})))
    await expect(svc.streamSend('C1', { content: 'x' }, { onEvent: () => {} })).rejects.toMatchObject({ kind: 'rate_limit', message: expect.stringContaining('Too many requests') })

    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(errResponse(422, { detail: [{ msg: 'message must not be blank' }, { msg: 'other' }] })))
    await expect(svc.streamSend('C1', { content: ' ' }, { onEvent: () => {} })).rejects.toMatchObject({ message: 'message must not be blank; other' })
  })

  it('resolves quietly when aborted mid-stream', async () => {
    const controller = new AbortController()
    const fetchMock = vi.fn().mockImplementation(async (_url, init) => {
      const body = new ReadableStream({
        start(c) {
          c.enqueue(new TextEncoder().encode('event: delta\ndata: {"text":"a"}\n\n'))
          init.signal.addEventListener('abort', () => c.error(new DOMException('aborted', 'AbortError')))
        },
      })
      return { ok: true, status: 200, body }
    })
    vi.stubGlobal('fetch', fetchMock)
    const events = []
    const p = svc.streamSend('C1', { content: 'x' }, { signal: controller.signal, onEvent: (e) => events.push(e) })
    await vi.waitFor(() => expect(events).toHaveLength(1))
    controller.abort()
    await expect(p).resolves.toBeUndefined()
  })

  it('reports an interrupted connection as a StreamError', async () => {
    const body = new ReadableStream({ start(c) { c.error(new TypeError('network down')) } })
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, status: 200, body }))
    await expect(svc.streamSend('C1', { content: 'x' }, { onEvent: () => {} })).rejects.toMatchObject({ name: 'StreamError', kind: 'unavailable' })
  })
})
