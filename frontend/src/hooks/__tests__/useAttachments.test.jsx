import { renderHook, act, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useAttachments } from '../useAttachments'
import * as chat from '../../services/chatService'

vi.mock('../../services/chatService')

const file = (name, size = 100) => ({ name, size })
const att = (id, name = 'a.txt') => ({ id, filename: name, kind: 'text', size_bytes: 100, warnings: [] })
const setup = (ensure = vi.fn().mockResolvedValue('C1')) => ({ ensure, ...renderHook(() => useAttachments({ ensureConversation: ensure })) })

beforeEach(() => {
  vi.resetAllMocks()
  chat.deleteAttachment.mockResolvedValue('')
})

describe('useAttachments', () => {
  it('uploads a valid file into the (created) conversation and reports progress then ready', async () => {
    chat.uploadAttachment.mockImplementation(async (_c, _f, { onProgress }) => { onProgress(0.5); return att('A1') })
    const { result, ensure } = setup()
    act(() => result.current.addFiles([file('a.txt')]))
    expect(result.current.items[0]).toMatchObject({ name: 'a.txt', status: 'uploading' })
    expect(result.current.uploading).toBe(true)
    await waitFor(() => expect(result.current.items[0].status).toBe('ready'))
    expect(ensure).toHaveBeenCalledTimes(1)
    expect(chat.uploadAttachment).toHaveBeenCalledWith('C1', expect.objectContaining({ name: 'a.txt' }), expect.objectContaining({ signal: expect.any(AbortSignal) }))
    expect(result.current.uploading).toBe(false)
    expect(result.current.ready).toEqual([att('A1')])
  })

  it('rejects invalid files locally without calling the server', async () => {
    const { result } = setup()
    act(() => result.current.addFiles([file('tool.exe'), file('archive.rar'), file('empty.txt', 0)]))
    expect(result.current.items.map((i) => i.status)).toEqual(['error', 'error', 'error'])
    expect(result.current.items[0].error).toMatch(/aren't supported/)
    expect(chat.uploadAttachment).not.toHaveBeenCalled()
    expect(result.current.ready).toEqual([])
  })

  it('accepts legacy Office files (.doc) and leaves their validation to the server-side converter', async () => {
    chat.uploadAttachment.mockImplementation(async (_c, f) => att(`A-${f.name}`, f.name))
    const { result } = setup()
    act(() => result.current.addFiles([file('old.doc')]))
    await waitFor(() => expect(result.current.items.map((i) => i.status)).toEqual(['ready']))
    expect(chat.uploadAttachment).toHaveBeenCalledTimes(1)
  })

  it('enforces the per-message cap, counting only non-error items', async () => {
    chat.uploadAttachment.mockImplementation(async (_c, f) => att(`A-${f.name}`, f.name))
    const { result } = setup()
    act(() => result.current.addFiles([file('bad.exe'), ...['1', '2', '3', '4', '5', '6'].map((n) => file(`f${n}.txt`))]))
    await waitFor(() => expect(result.current.items.filter((i) => i.status === 'ready')).toHaveLength(5))
    const sixth = result.current.items.find((i) => i.name === 'f6.txt')
    expect(sixth.status).toBe('error')
    expect(sixth.error).toMatch(/at most 5 files/)
  })

  it('shows the server error message when an upload fails', async () => {
    chat.uploadAttachment.mockRejectedValue({ message: 'This PDF is password-protected, so its text can\'t be read.' })
    const { result } = setup()
    act(() => result.current.addFiles([file('enc.pdf')]))
    await waitFor(() => expect(result.current.items[0].status).toBe('error'))
    expect(result.current.items[0].error).toMatch(/password-protected/)
    expect(result.current.ready).toEqual([])
  })

  it('reports a failure to create the conversation', async () => {
    const { result } = setup(vi.fn().mockResolvedValue(null))
    act(() => result.current.addFiles([file('a.txt')]))
    await waitFor(() => expect(result.current.items[0].status).toBe('error'))
    expect(chat.uploadAttachment).not.toHaveBeenCalled()
  })

  it('removing a ready item deletes the stored file; removing an uploading item aborts it', async () => {
    let signal
    chat.uploadAttachment.mockImplementationOnce(async () => att('A1'))
    chat.uploadAttachment.mockImplementationOnce((_c, _f, o) => new Promise((_, reject) => { signal = o.signal; o.signal.addEventListener('abort', () => reject(new Error('canceled'))) }))
    const { result } = setup()
    act(() => result.current.addFiles([file('done.txt')]))
    await waitFor(() => expect(result.current.items[0].status).toBe('ready'))
    act(() => result.current.addFiles([file('slow.txt')]))
    await waitFor(() => expect(signal).toBeDefined())
    const [done, slow] = result.current.items
    act(() => result.current.remove(slow.localId))
    expect(signal.aborted).toBe(true)
    expect(chat.deleteAttachment).not.toHaveBeenCalled()
    act(() => result.current.remove(done.localId))
    expect(chat.deleteAttachment).toHaveBeenCalledWith('A1')
    expect(result.current.items).toEqual([])
  })

  it('an error item can be dismissed without any server call', () => {
    const { result } = setup()
    act(() => result.current.addFiles([file('x.exe')]))
    act(() => result.current.remove(result.current.items[0].localId))
    expect(result.current.items).toEqual([])
    expect(chat.deleteAttachment).not.toHaveBeenCalled()
  })

  it('clear() forgets items locally without deleting (they now belong to a sent message)', async () => {
    chat.uploadAttachment.mockResolvedValue(att('A1'))
    const { result } = setup()
    act(() => result.current.addFiles([file('a.txt')]))
    await waitFor(() => expect(result.current.ready).toHaveLength(1))
    act(() => result.current.clear())
    expect(result.current.items).toEqual([])
    expect(chat.deleteAttachment).not.toHaveBeenCalled()
  })

  it('discard() aborts uploads and deletes unsent stored files', async () => {
    let signal
    chat.uploadAttachment.mockImplementationOnce(async () => att('A1'))
    chat.uploadAttachment.mockImplementationOnce((_c, _f, o) => new Promise(() => { signal = o.signal }))
    const { result } = setup()
    act(() => result.current.addFiles([file('a.txt')]))
    await waitFor(() => expect(result.current.ready).toHaveLength(1))
    act(() => result.current.addFiles([file('b.txt')]))
    await waitFor(() => expect(signal).toBeDefined())
    act(() => result.current.discard())
    expect(signal.aborted).toBe(true)
    expect(chat.deleteAttachment).toHaveBeenCalledWith('A1')
    expect(result.current.items).toEqual([])
  })

  it('aborts in-flight uploads on unmount', async () => {
    let signal
    chat.uploadAttachment.mockImplementation((_c, _f, o) => new Promise(() => { signal = o.signal }))
    const { result, unmount } = setup()
    act(() => result.current.addFiles([file('a.txt')]))
    await waitFor(() => expect(signal).toBeDefined())
    unmount()
    expect(signal.aborted).toBe(true)
  })
})
