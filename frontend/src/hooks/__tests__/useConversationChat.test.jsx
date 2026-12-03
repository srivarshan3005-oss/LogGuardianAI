import { renderHook, act, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { useConversationChat } from '../useConversationChat'
import * as chat from '../../services/chatService'

vi.mock('../../services/chatService')

const meta = (over = {}) => ({ event: 'meta', data: { conversation_id: 'C1', user_message_id: 'U1', assistant_message_id: 'A1', title: 'Hello', ...over } })
const delta = (text) => ({ event: 'delta', data: { text } })
const done = (content = 'Hi there') => ({ event: 'done', data: { message: { id: 'A1', role: 'assistant', content, status: 'complete', provider: 'ollama', model: 'm' } } })

function scripted(events) {
  return async (_id, _body, { onEvent }) => { events.forEach(onEvent) }
}
// streamEdit has one more leading argument: (conversationId, messageId, body, opts)
function scriptedEdit(events) {
  return async (_id, _mid, _body, { onEvent }) => { events.forEach(onEvent) }
}

beforeEach(() => {
  vi.resetAllMocks()
  chat.createConversation.mockResolvedValue({ id: 'C1', title: 'New conversation' })
})

describe('useConversationChat', () => {
  it('creates a conversation lazily on first send, streams, and ends with the saved message', async () => {
    chat.streamSend.mockImplementation(scripted([meta(), { event: 'provider', data: { provider: 'ollama', model: 'm' } }, delta('Hi '), delta('there'), done()]))
    const onChanged = vi.fn()
    const { result } = renderHook(() => useConversationChat({ onConversationChanged: onChanged }))
    let ok
    await act(async () => { ok = await result.current.send('hello', { provider: 'ollama' }) })
    expect(ok).toBe(true)
    expect(chat.createConversation).toHaveBeenCalledTimes(1)
    expect(chat.streamSend).toHaveBeenCalledWith('C1', { content: 'hello', provider: 'ollama' }, expect.objectContaining({ signal: expect.any(AbortSignal) }))
    expect(result.current.conversationId).toBe('C1')
    expect(result.current.title).toBe('Hello')
    expect(result.current.messages.map((m) => [m.id, m.role, m.content])).toEqual([['U1', 'user', 'hello'], ['A1', 'assistant', 'Hi there']])
    expect(result.current.streaming).toBe(false)
    expect(result.current.streamText).toBe('')
    expect(onChanged).toHaveBeenCalledWith('C1', { created: true })
  })

  it('exposes streaming text, provider and notices while generating', async () => {
    let release
    chat.streamSend.mockImplementation(async (_i, _b, { onEvent }) => {
      onEvent(meta())
      onEvent({ event: 'provider', data: { provider: 'openai', model: 'g1' } })
      onEvent({ event: 'notice', data: { text: 'retrying in 0.5s' } })
      onEvent(delta('par'))
      await new Promise((r) => { release = r })
    })
    const { result } = renderHook(() => useConversationChat())
    let p
    act(() => { p = result.current.send('q') })
    await waitFor(() => expect(result.current.streamText).toBe('par'))
    expect(result.current.streaming).toBe(true)
    expect(result.current.activeProvider).toEqual({ provider: 'openai', model: 'g1' })
    expect(result.current.notices).toEqual(['retrying in 0.5s'])
    await act(async () => { release(); await p })
  })

  it('Stop keeps what was generated as a "stopped" message', async () => {
    chat.streamSend.mockImplementation((_i, _b, { onEvent, signal }) => new Promise((resolve) => {
      onEvent(meta()); onEvent(delta('partial answer'))
      signal.addEventListener('abort', () => resolve())
    }))
    const { result } = renderHook(() => useConversationChat())
    let p
    act(() => { p = result.current.send('q') })
    await waitFor(() => expect(result.current.streamText).toBe('partial answer'))
    act(() => result.current.stop())
    await act(async () => { await p })
    const last = result.current.messages.at(-1)
    expect(last).toMatchObject({ id: 'A1', role: 'assistant', content: 'partial answer', status: 'stopped' })
    expect(result.current.streaming).toBe(false)
    expect(result.current.error).toBeNull()
  })

  it('a provider error event shows the message; partial output is kept with error status', async () => {
    chat.streamSend.mockImplementation(scripted([meta(), delta('half'), { event: 'error', data: { kind: 'unavailable', message: 'Provider fell over', partial: true, message_id: 'A1' } }]))
    const { result } = renderHook(() => useConversationChat())
    await act(async () => { await result.current.send('q') })
    expect(result.current.error).toEqual({ kind: 'unavailable', message: 'Provider fell over' })
    expect(result.current.messages.at(-1)).toMatchObject({ id: 'A1', content: 'half', status: 'error' })
    expect(result.current.messages[0].role).toBe('user') // the question stays (server saved it)
  })

  it('an error before any output keeps the question and adds no assistant message', async () => {
    chat.streamSend.mockImplementation(scripted([meta(), { event: 'error', data: { kind: 'not_configured', message: 'No provider', partial: false } }]))
    const { result } = renderHook(() => useConversationChat())
    let ok
    await act(async () => { ok = await result.current.send('q') })
    expect(ok).toBe(true)
    expect(result.current.messages.map((m) => m.role)).toEqual(['user'])
    expect(result.current.error.kind).toBe('not_configured')
  })

  it('an HTTP-level rejection removes the optimistic message and reports failure so the text can be restored', async () => {
    chat.streamSend.mockRejectedValue(Object.assign(new Error('Too many requests.'), { kind: 'rate_limit' }))
    const { result } = renderHook(() => useConversationChat())
    let ok
    await act(async () => { ok = await result.current.send('q') })
    expect(ok).toBe(false)
    expect(result.current.messages).toEqual([])
    expect(result.current.error).toEqual({ kind: 'rate_limit', message: 'Too many requests.' })
  })

  it('failing to create the conversation is reported without sending', async () => {
    chat.createConversation.mockRejectedValue(new Error('Server down'))
    const { result } = renderHook(() => useConversationChat())
    let ok
    await act(async () => { ok = await result.current.send('q') })
    expect(ok).toBe(false)
    expect(chat.streamSend).not.toHaveBeenCalled()
    expect(result.current.error.message).toBe('Server down')
  })

  it('load() fetches the transcript; a 404 gives a friendly message', async () => {
    chat.getConversation.mockResolvedValueOnce({ id: 'C9', title: 'Old chat', messages: [{ id: 'M1', role: 'user', content: 'a' }] })
    const { result } = renderHook(() => useConversationChat())
    await act(async () => { await result.current.load('C9') })
    expect(result.current.title).toBe('Old chat')
    expect(result.current.messages).toHaveLength(1)
    chat.getConversation.mockRejectedValueOnce({ status: 404, message: 'x' })
    await act(async () => { await result.current.load('C404') })
    expect(result.current.loadError).toBe('This conversation no longer exists.')
    expect(result.current.messages).toEqual([])
  })

  it('ignores a slow load that finishes after the user switched conversations', async () => {
    let resolveSlow
    chat.getConversation.mockImplementation((id) => id === 'SLOW'
      ? new Promise((r) => { resolveSlow = () => r({ id: 'SLOW', title: 'slow', messages: [{ id: 's', role: 'user', content: 'slow' }] }) })
      : Promise.resolve({ id: 'FAST', title: 'fast', messages: [{ id: 'f', role: 'user', content: 'fast' }] }))
    const { result } = renderHook(() => useConversationChat())
    let slow
    act(() => { slow = result.current.load('SLOW') })
    await act(async () => { await result.current.load('FAST') })
    await act(async () => { resolveSlow(); await slow })
    expect(result.current.title).toBe('fast')
    expect(result.current.messages[0].content).toBe('fast')
  })

  it('regenerate drops the trailing assistant message and streams a new one', async () => {
    chat.getConversation.mockResolvedValue({ id: 'C1', title: 't', messages: [{ id: 'U1', role: 'user', content: 'q' }, { id: 'A0', role: 'assistant', content: 'old' }] })
    chat.streamRegenerate.mockImplementation(scripted([meta(), delta('new'), done('new')]))
    const { result } = renderHook(() => useConversationChat())
    await act(async () => { await result.current.load('C1') })
    await act(async () => { await result.current.regenerate({ provider: 'ollama' }) })
    expect(chat.streamRegenerate).toHaveBeenCalledWith('C1', { provider: 'ollama' }, expect.anything())
    expect(result.current.messages.map((m) => m.content)).toEqual(['q', 'new'])
  })

  it('edit replaces the message, drops everything after it, and streams a new answer', async () => {
    chat.getConversation.mockResolvedValue({ id: 'C1', title: 't', messages: [
      { id: 'U1', role: 'user', content: 'first' }, { id: 'A1', role: 'assistant', content: 'a1' },
      { id: 'U2', role: 'user', content: 'second' }, { id: 'A2', role: 'assistant', content: 'a2' } ] })
    chat.streamEdit.mockImplementation(scriptedEdit([meta(), done('after edit')]))
    const { result } = renderHook(() => useConversationChat())
    await act(async () => { await result.current.load('C1') })
    await act(async () => { await result.current.edit('U1', 'first (edited)', {}) })
    expect(chat.streamEdit).toHaveBeenCalledWith('C1', 'U1', { content: 'first (edited)' }, expect.anything())
    expect(result.current.messages.map((m) => m.content)).toEqual(['first (edited)', 'after edit'])
  })

  it('a rejected edit resyncs the transcript from the server instead of leaving a trimmed view', async () => {
    const original = [{ id: 'U1', role: 'user', content: 'first' }, { id: 'A1', role: 'assistant', content: 'a1' }]
    chat.getConversation.mockResolvedValue({ id: 'C1', title: 't', messages: original })
    chat.streamEdit.mockRejectedValue(Object.assign(new Error('busy'), { kind: 'busy' }))
    const { result } = renderHook(() => useConversationChat())
    await act(async () => { await result.current.load('C1') })
    await act(async () => { await result.current.edit('U1', 'changed', {}) })
    expect(result.current.messages).toEqual(original)
    expect(result.current.error.kind).toBe('busy')
  })

  it('reset() clears everything and aborts an in-flight stream', async () => {
    let aborted = false
    chat.streamSend.mockImplementation((_i, _b, { onEvent, signal }) => new Promise((resolve) => {
      onEvent(meta()); onEvent(delta('x'))
      signal.addEventListener('abort', () => { aborted = true; resolve() })
    }))
    const { result } = renderHook(() => useConversationChat())
    let p
    act(() => { p = result.current.send('q') })
    await waitFor(() => expect(result.current.streamText).toBe('x'))
    act(() => result.current.reset())
    await act(async () => { await p })
    expect(aborted).toBe(true)
    expect(result.current.conversationId).toBeNull()
    expect(result.current.messages).toEqual([])
    expect(result.current.streaming).toBe(false)
  })

  it('aborts the stream when the component unmounts', async () => {
    let aborted = false
    chat.streamSend.mockImplementation((_i, _b, { onEvent, signal }) => new Promise((resolve) => {
      onEvent(meta())
      signal.addEventListener('abort', () => { aborted = true; resolve() })
    }))
    const { result, unmount } = renderHook(() => useConversationChat())
    act(() => { result.current.send('q') })
    await waitFor(() => expect(chat.streamSend).toHaveBeenCalled())
    unmount()
    expect(aborted).toBe(true)
  })

  it('ensureConversation creates exactly one conversation even when called concurrently', async () => {
    const { result } = renderHook(() => useConversationChat())
    let ids
    await act(async () => { ids = await Promise.all([result.current.ensureConversation(), result.current.ensureConversation(), result.current.ensureConversation()]) })
    expect(ids).toEqual(['C1', 'C1', 'C1'])
    expect(chat.createConversation).toHaveBeenCalledTimes(1)
    expect(result.current.conversationId).toBe('C1')
    await act(async () => { expect(await result.current.ensureConversation()).toBe('C1') })
    expect(chat.createConversation).toHaveBeenCalledTimes(1)
  })

  it('ensureConversation reports failure as null with an error', async () => {
    chat.createConversation.mockRejectedValue(new Error('Server down'))
    const { result } = renderHook(() => useConversationChat())
    let id
    await act(async () => { id = await result.current.ensureConversation() })
    expect(id).toBeNull()
    expect(result.current.error.message).toBe('Server down')
  })

  it('send() with attachments posts their ids and shows them on the optimistic message', async () => {
    chat.streamSend.mockImplementation(scripted([meta(), done()]))
    const { result } = renderHook(() => useConversationChat())
    const files = [{ id: 'ATT-1', filename: 'a.pdf', kind: 'pdf', size_bytes: 10, extra: 'x' }, { id: 'ATT-2', filename: 'b.png', kind: 'image', size_bytes: 5 }]
    await act(async () => { await result.current.send('summarise', { provider: 'ollama' }, files) })
    expect(chat.streamSend).toHaveBeenCalledWith('C1', { content: 'summarise', provider: 'ollama', attachment_ids: ['ATT-1', 'ATT-2'] }, expect.anything())
    expect(result.current.messages[0].attachments).toEqual([
      { id: 'ATT-1', filename: 'a.pdf', kind: 'pdf', size_bytes: 10 }, { id: 'ATT-2', filename: 'b.png', kind: 'image', size_bytes: 5 }])
  })

  it('send() without attachments sends no attachment_ids key', async () => {
    chat.streamSend.mockImplementation(scripted([meta(), done()]))
    const { result } = renderHook(() => useConversationChat())
    await act(async () => { await result.current.send('hi') })
    expect(chat.streamSend.mock.calls[0][1]).toEqual({ content: 'hi' })
  })

  it('reuses a conversation already created by an earlier upload', async () => {
    chat.streamSend.mockImplementation(scripted([meta(), done()]))
    const { result } = renderHook(() => useConversationChat())
    await act(async () => { await result.current.ensureConversation() })
    await act(async () => { await result.current.send('hello') })
    expect(chat.createConversation).toHaveBeenCalledTimes(1)
  })
})
