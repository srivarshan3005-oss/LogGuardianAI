import { useCallback, useEffect, useRef, useState } from 'react'
import {
  createConversation,
  getConversation,
  streamEdit,
  streamRegenerate,
  streamSend,
} from '../services/chatService'

const tempId = () => `tmp-${Math.random().toString(36).slice(2, 10)}`

/**
 * Owns the state of the open conversation: its messages, an in-flight streamed
 * answer, and the actions that change them. All network calls go through
 * services/chatService; this hook contains no UI.
 *
 * `selection` passed to send/edit/regenerate is { provider, model, fallback }
 * ("auto" provider = the server picks).
 */
export function useConversationChat({ onConversationChanged } = {}) {
  const [conversationId, setConversationId] = useState(null)
  const [title, setTitle] = useState('')
  const [messages, setMessages] = useState([])
  const [loading, setLoading] = useState(false)
  const [loadError, setLoadError] = useState(null)
  const [streaming, setStreaming] = useState(false)
  const [streamText, setStreamText] = useState('')
  const [activeProvider, setActiveProvider] = useState(null)
  const [notices, setNotices] = useState([])
  const [error, setError] = useState(null)

  const abortRef = useRef(null)
  const creatingRef = useRef(null)
  const textRef = useRef('')
  const idRef = useRef(null)
  const notifyRef = useRef(onConversationChanged)
  useEffect(() => {
    notifyRef.current = onConversationChanged
  }, [onConversationChanged])

  const resetStreamState = useCallback(() => {
    textRef.current = ''
    setStreamText('')
    setActiveProvider(null)
    setNotices([])
  }, [])

  const stop = useCallback(() => {
    abortRef.current?.abort()
  }, [])

  // Abort any in-flight stream when the component using the hook unmounts.
  useEffect(() => () => abortRef.current?.abort(), [])

  const reset = useCallback(() => {
    abortRef.current?.abort()
    idRef.current = null
    setConversationId(null)
    setTitle('')
    setMessages([])
    setError(null)
    setLoadError(null)
    setStreaming(false)
    resetStreamState()
  }, [resetStreamState])

  const load = useCallback(
    async (id) => {
      abortRef.current?.abort()
      idRef.current = id
      setConversationId(id)
      setLoading(true)
      setLoadError(null)
      setError(null)
      setStreaming(false)
      resetStreamState()
      try {
        const conv = await getConversation(id)
        if (idRef.current !== id) return // user already switched away
        setTitle(conv.title)
        setMessages(conv.messages)
      } catch (err) {
        if (idRef.current !== id) return
        setMessages([])
        setLoadError(err?.status === 404 ? 'This conversation no longer exists.' : err?.message || 'Could not load the conversation.')
      } finally {
        if (idRef.current === id) setLoading(false)
      }
    },
    [resetStreamState],
  )

  // Re-reads the transcript from the server without touching the error banner
  // (used after a rejected edit/regenerate, which optimistically trimmed messages).
  const resync = useCallback(async (id) => {
    try {
      const conv = await getConversation(id)
      if (idRef.current === id) setMessages(conv.messages)
    } catch {
      // keep what we have; the error banner already explains the failure
    }
  }, [])

  // Shared event loop for send / edit / regenerate.
  const run = useCallback(
    async (convId, startStream, { optimisticUserId } = {}) => {
      const controller = new AbortController()
      abortRef.current = controller
      setStreaming(true)
      setError(null)
      resetStreamState()
      let assistantId = null
      let finished = false

      const onEvent = ({ event, data }) => {
        if (idRef.current !== convId) return
        switch (event) {
          case 'meta':
            assistantId = data.assistant_message_id
            if (optimisticUserId) {
              setMessages((prev) => prev.map((m) => (m.id === optimisticUserId ? { ...m, id: data.user_message_id } : m)))
            }
            if (data.title) setTitle(data.title)
            break
          case 'provider':
            setActiveProvider(data)
            break
          case 'notice':
            setNotices((prev) => [...prev, data.text])
            break
          case 'delta':
            textRef.current += data.text
            setStreamText(textRef.current)
            break
          case 'done':
            finished = true
            setMessages((prev) => [...prev, data.message])
            resetStreamState()
            break
          case 'error': {
            finished = true
            // Capture NOW: the updater below runs later, after resetStreamState() has cleared the ref.
            const partialText = textRef.current
            if (data.partial && partialText) {
              setMessages((prev) => [
                ...prev,
                {
                  id: data.message_id || assistantId || tempId(),
                  role: 'assistant',
                  content: partialText,
                  status: 'error',
                  provider: null,
                  model: null,
                },
              ])
            }
            setError({ kind: data.kind, message: data.message })
            resetStreamState()
            break
          }
          default:
            break
        }
      }

      let failed = false
      try {
        await startStream({ signal: controller.signal, onEvent })
      } catch (err) {
        failed = true
        if (idRef.current === convId) setError({ kind: err.kind || 'unknown', message: err.message || 'Something went wrong.' })
      } finally {
        if (idRef.current === convId) {
          // Stream ended without done/error: the user pressed Stop or the connection closed.
          // The server keeps the partial text as "stopped"; mirror that locally.
          const stoppedText = textRef.current // captured before resetStreamState() clears it
          if (!finished && stoppedText) {
            setMessages((prev) => [
              ...prev,
              { id: assistantId || tempId(), role: 'assistant', content: stoppedText, status: 'stopped', provider: null, model: null },
            ])
          }
          resetStreamState()
          setStreaming(false)
        }
        if (abortRef.current === controller) abortRef.current = null
      }
      notifyRef.current?.(convId)
      return !failed
    },
    [resetStreamState],
  )

  // Creates the conversation on demand (first message OR first attachment) exactly once, even if
  // several uploads start at the same moment. Resolves to the id, or null on failure.
  const ensureConversation = useCallback(async () => {
    if (idRef.current) return idRef.current
    if (!creatingRef.current) {
      creatingRef.current = createConversation({})
        .then((created) => {
          idRef.current = created.id
          setConversationId(created.id)
          setTitle(created.title)
          notifyRef.current?.(created.id, { created: true })
          return created.id
        })
        .catch((err) => {
          setError({ kind: 'unknown', message: err?.message || 'Could not start a conversation.' })
          return null
        })
        .finally(() => {
          creatingRef.current = null
        })
    }
    return creatingRef.current
  }, [])

  const send = useCallback(
    async (content, selection = {}, attachments = []) => {
      const convId = await ensureConversation()
      if (!convId) return false
      const optimistic = {
        id: tempId(), role: 'user', content, status: 'complete',
        attachments: attachments.map((a) => ({ id: a.id, filename: a.filename, kind: a.kind, size_bytes: a.size_bytes })),
      }
      setMessages((prev) => [...prev, optimistic])
      const body = { content, ...selection }
      if (attachments.length) body.attachment_ids = attachments.map((a) => a.id)
      const ok = await run(
        convId,
        (opts) => streamSend(convId, body, opts),
        { optimisticUserId: optimistic.id },
      )
      if (!ok) {
        // Rejected before the server accepted the message (validation, rate limit, busy): take it back.
        setMessages((prev) => prev.filter((m) => m.id !== optimistic.id))
      }
      return ok
    },
    [run, ensureConversation],
  )

  const regenerate = useCallback(
    async (selection = {}) => {
      const convId = idRef.current
      if (!convId) return false
      setMessages((prev) => (prev.length && prev[prev.length - 1].role === 'assistant' ? prev.slice(0, -1) : prev))
      const ok = await run(convId, (opts) => streamRegenerate(convId, selection, opts))
      if (!ok) await resync(convId)
      return ok
    },
    [run, resync],
  )

  const edit = useCallback(
    async (messageId, content, selection = {}) => {
      const convId = idRef.current
      if (!convId) return false
      setMessages((prev) => {
        const i = prev.findIndex((m) => m.id === messageId)
        return i === -1 ? prev : [...prev.slice(0, i), { ...prev[i], content }]
      })
      const ok = await run(convId, (opts) => streamEdit(convId, messageId, { content, ...selection }, opts))
      if (!ok) await resync(convId)
      return ok
    },
    [run, resync],
  )

  return {
    conversationId, title, messages, loading, loadError, streaming, streamText, activeProvider, notices, error,
    load, reset, send, ensureConversation, regenerate, edit, stop, dismissError: () => setError(null),
  }
}
