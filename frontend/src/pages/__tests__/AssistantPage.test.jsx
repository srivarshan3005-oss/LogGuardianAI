import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter, Route, Routes, useLocation } from 'react-router-dom'
import { ToastProvider } from '../../context/ToastContext'
import AssistantPage from '../AssistantPage'
import * as chat from '../../services/chatService'

vi.mock('../../services/chatService')
vi.mock('../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark', setTheme: vi.fn() }) }))

const catalog = {
  auto_order: ['ollama', 'openai'],
  providers: [
    { name: 'ollama', label: 'Ollama (local)', kind: 'local', available: true, default_model: 'llama3.2', models: [{ id: 'llama3.2', label: 'llama3.2' }] },
    { name: 'openai', label: 'OpenAI', kind: 'external', available: true, default_model: 'g1', models: [{ id: 'g1', label: 'g1' }] },
  ],
}
const existing = [
  { id: 'C1', title: 'Networking notes', pinned: false, folder_id: null },
  { id: 'C2', title: 'Python help', pinned: false, folder_id: null },
]

function Where() {
  return <div data-testid="where">{useLocation().pathname}</div>
}
function renderAt(path = '/assistant') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <ToastProvider>
        <Where />
        <Routes>
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="/assistant/:conversationId" element={<AssistantPage />} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  )
}

const meta = { event: 'meta', data: { conversation_id: 'C9', user_message_id: 'U1', assistant_message_id: 'A1', title: 'Explain HTTPS' } }
const box = () => screen.getByRole('textbox', { name: 'Message' })
const sendText = (t) => { fireEvent.change(box(), { target: { value: t } }); fireEvent.keyDown(box(), { key: 'Enter' }) }

beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  chat.listConversations.mockResolvedValue({ items: existing, total: 2, limit: 50, offset: 0 })
  chat.listFolders.mockResolvedValue([])
  chat.getChatModels.mockResolvedValue(catalog)
  chat.createConversation.mockResolvedValue({ id: 'C9', title: 'New conversation' })
})

describe('AssistantPage', () => {
  it('shows the sidebar, the empty state, the model selector and the honest capability note', async () => {
    renderAt()
    expect(await screen.findByText('Networking notes')).toBeInTheDocument()
    expect(screen.getByText('How can I help?')).toBeInTheDocument()
    expect(screen.getByText(/attach files \(PDF, Word, Excel, PowerPoint, CSV, ZIP projects, code, images\).*cannot browse the web or run code yet/)).toBeInTheDocument()
    expect(screen.getByLabelText('Provider')).toHaveValue('auto')
    expect(chat.listConversations).toHaveBeenCalledWith(expect.objectContaining({ q: '', unfiled: false, limit: 50, offset: 0 }))
  })

  it('fills the composer from a starter prompt', async () => {
    renderAt()
    fireEvent.click(await screen.findByRole('button', { name: /Explain how HTTPS works/ }))
    expect(box()).toHaveValue('Explain how HTTPS works, step by step.')
  })

  it('warns when no provider is available and points at the docs', async () => {
    chat.getChatModels.mockResolvedValue({ auto_order: [], providers: catalog.providers.map((p) => ({ ...p, available: false })) })
    renderAt()
    expect(await screen.findByRole('alert')).toHaveTextContent(/No AI provider is available.*AI_PROVIDERS\.md/)
  })

  it('sends a message end to end: creates the conversation, streams, renders markdown, updates the URL and list', async () => {
    chat.streamSend.mockImplementation(async (_id, _body, { onEvent }) => {
      onEvent(meta)
      onEvent({ event: 'provider', data: { provider: 'ollama', model: 'llama3.2', kind: 'local' } })
      onEvent({ event: 'delta', data: { text: 'HTTPS uses **TLS**.' } })
      onEvent({ event: 'done', data: { message: { id: 'A1', role: 'assistant', content: 'HTTPS uses **TLS**.', status: 'complete', provider: 'ollama', model: 'llama3.2', prompt_tokens: 9, completion_tokens: 4 } } })
    })
    renderAt()
    await screen.findByText('Networking notes')
    sendText('Explain HTTPS')
    expect(await screen.findByText('TLS')).toBeInTheDocument()
    expect(screen.getByText('TLS').tagName).toBe('STRONG')
    expect(screen.getByText('Explain HTTPS', { selector: 'p' })).toBeInTheDocument()
    expect(screen.getByText(/ollama · llama3\.2/)).toBeInTheDocument()
    expect(chat.createConversation).toHaveBeenCalledTimes(1)
    expect(chat.streamSend).toHaveBeenCalledWith('C9', { content: 'Explain HTTPS' }, expect.anything()) // "auto" sends no provider
    await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/assistant/C9'))
    expect(chat.listConversations.mock.calls.length).toBeGreaterThan(1) // sidebar refreshed
    expect(box()).toHaveValue('')
  })

  it('sends the chosen provider/model/fallback and remembers the choice across reloads', async () => {
    chat.streamSend.mockImplementation(async (_i, _b, { onEvent }) => { onEvent(meta); onEvent({ event: 'done', data: { message: { id: 'A1', role: 'assistant', content: 'ok', status: 'complete' } } }) })
    const { unmount } = renderAt()
    await screen.findByText('Networking notes')
    fireEvent.change(screen.getByLabelText('Provider'), { target: { value: 'openai' } })
    fireEvent.change(screen.getByLabelText('Model'), { target: { value: 'g1-mini' } })
    fireEvent.click(screen.getByLabelText('Fall back if it fails'))
    sendText('hi')
    await waitFor(() => expect(chat.streamSend).toHaveBeenCalled())
    expect(chat.streamSend.mock.calls[0][1]).toEqual({ content: 'hi', provider: 'openai', model: 'g1-mini', fallback: true })
    unmount()
    renderAt()
    await screen.findByText('Networking notes')
    expect(screen.getByLabelText('Provider')).toHaveValue('openai')
    expect(screen.getByLabelText('Model')).toHaveValue('g1-mini')
  })

  it('stopping a generation keeps the partial answer and labels it incomplete', async () => {
    chat.streamSend.mockImplementation((_i, _b, { onEvent, signal }) => new Promise((resolve) => {
      onEvent(meta); onEvent({ event: 'delta', data: { text: 'Part of an answer' } })
      signal.addEventListener('abort', () => resolve())
    }))
    renderAt()
    await screen.findByText('Networking notes')
    sendText('long question')
    expect(await screen.findByText('Part of an answer')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Stop generating' }))
    expect(await screen.findByText(/generation stopped/i)).toBeInTheDocument()
    expect(screen.getByText('Part of an answer')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Send message' })).toBeInTheDocument()
  })

  it('shows provider errors with Try again and opens provider status when configuration is the problem', async () => {
    chat.streamSend.mockImplementation(async (_i, _b, { onEvent }) => {
      onEvent(meta)
      onEvent({ event: 'error', data: { kind: 'not_configured', message: 'No AI provider is available.', partial: false } })
    })
    renderAt()
    await screen.findByText('Networking notes')
    sendText('hello')
    const banner = await screen.findByText('No AI provider is available.', { selector: 'span' })
    expect(banner).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Provider status' }))
    expect(screen.getByRole('dialog', { name: 'AI providers' })).toBeInTheDocument()
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss' }))
    expect(screen.queryByText('No AI provider is available.', { selector: 'span' })).toBeNull()
  })

  it('puts the text back in the composer when the server rejects the send', async () => {
    chat.streamSend.mockRejectedValue(Object.assign(new Error('Too many requests. Please wait a moment and try again.'), { kind: 'rate_limit' }))
    renderAt()
    await screen.findByText('Networking notes')
    sendText('please answer')
    await waitFor(() => expect(box()).toHaveValue('please answer'))
    expect(await screen.findByText(/Too many requests/)).toBeInTheDocument()
  })

  it('opens an existing conversation from the URL and can regenerate the last answer', async () => {
    chat.getConversation.mockResolvedValue({ id: 'C1', title: 'Networking notes', messages: [
      { id: 'U1', role: 'user', content: 'What is TCP?', status: 'complete' },
      { id: 'A1', role: 'assistant', content: 'TCP is a **reliable** transport.', status: 'complete', provider: 'ollama', model: 'llama3.2' } ] })
    chat.streamRegenerate.mockImplementation(async (_i, _b, { onEvent }) => {
      onEvent({ event: 'meta', data: { assistant_message_id: 'A2', user_message_id: 'U1', conversation_id: 'C1' } })
      onEvent({ event: 'done', data: { message: { id: 'A2', role: 'assistant', content: 'A second take.', status: 'complete' } } })
    })
    renderAt('/assistant/C1')
    expect(await screen.findByText('What is TCP?')).toBeInTheDocument()
    expect(screen.getByRole('heading', { level: 1 })).toHaveTextContent('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Regenerate response' }))
    expect(await screen.findByText('A second take.')).toBeInTheDocument()
    expect(screen.queryByText(/reliable/)).toBeNull()
    expect(chat.streamRegenerate).toHaveBeenCalledWith('C1', {}, expect.anything())
  })

  it('shows a clear message when a conversation does not exist', async () => {
    chat.getConversation.mockRejectedValue({ status: 404, message: 'Conversation not found' })
    renderAt('/assistant/NOPE')
    expect(await screen.findByText('This conversation no longer exists.')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Start a new conversation' })).toBeInTheDocument()
  })

  it('debounces search and queries the server', async () => {
    renderAt()
    await screen.findByText('Networking notes')
    chat.listConversations.mockClear()
    chat.listConversations.mockResolvedValue({ items: [existing[1]], total: 1, limit: 50, offset: 0 })
    const input = screen.getByRole('searchbox', { name: 'Search conversations' })
    fireEvent.change(input, { target: { value: 'py' } })
    fireEvent.change(input, { target: { value: 'pyth' } })
    expect(chat.listConversations).not.toHaveBeenCalled()
    await waitFor(() => expect(chat.listConversations).toHaveBeenCalledWith(expect.objectContaining({ q: 'pyth' })), { timeout: 2000 })
    expect(chat.listConversations).toHaveBeenCalledTimes(1)
    await waitFor(() => expect(screen.queryByText('Networking notes')).toBeNull())
    expect(screen.getByText('Python help')).toBeInTheDocument()
  })

  it('deletes a conversation only after confirmation', async () => {
    chat.deleteConversation.mockResolvedValue('')
    renderAt()
    await screen.findByText('Python help')
    fireEvent.click(screen.getByRole('button', { name: 'Options for Python help' }))
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(chat.deleteConversation).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }))
    await waitFor(() => expect(chat.deleteConversation).toHaveBeenCalledWith('C2'))
    await waitFor(() => expect(screen.queryByText('Python help')).toBeNull())
    expect(screen.getByText('Networking notes')).toBeInTheDocument()
  })

  it('creates folders and filters the list by folder', async () => {
    chat.createFolder.mockResolvedValue({ id: 'F1', name: 'Work' })
    renderAt()
    await screen.findByText('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Manage folders' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'New folder name' }), { target: { value: 'Work' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create folder' }))
    await waitFor(() => expect(chat.createFolder).toHaveBeenCalledWith('Work'))
    chat.listConversations.mockClear()
    fireEvent.change(await screen.findByLabelText('Filter by folder'), { target: { value: 'F1' } })
    await waitFor(() => expect(chat.listConversations).toHaveBeenCalledWith(expect.objectContaining({ folderId: 'F1' })))
  })

  it('renames a conversation from the sidebar', async () => {
    chat.updateConversation.mockResolvedValue({ id: 'C1', title: 'TCP deep dive', pinned: false, folder_id: null })
    renderAt()
    await screen.findByText('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Options for Networking notes' }))
    fireEvent.click(screen.getByRole('button', { name: 'Rename' }))
    const input = screen.getByRole('textbox', { name: /Rename conversation/ })
    fireEvent.change(input, { target: { value: 'TCP deep dive' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    await waitFor(() => expect(chat.updateConversation).toHaveBeenCalledWith('C1', { title: 'TCP deep dive' }))
    expect(await screen.findByText('TCP deep dive')).toBeInTheDocument()
  })

  it('exposes the conversation as a polite live region and labels the key regions', async () => {
    renderAt()
    await screen.findByText('Networking notes')
    const log = screen.getByRole('log', { name: 'Conversation' })
    expect(log).toHaveAttribute('aria-live', 'polite')
    expect(screen.getByRole('navigation', { name: 'Conversations' })).toBeInTheDocument()
    expect(screen.getByRole('region', { name: 'Chat' })).toBeInTheDocument()
  })

  describe('file attachments', () => {
    const ATT = { id: 'ATT-1', filename: 'notes.txt', kind: 'text', size_bytes: 2048, conversation_id: 'C9', warnings: [], meta: {}, text_chars: 100, page_count: null }
    const pick = (...files) => fireEvent.change(screen.getByLabelText('Choose files to attach'), { target: { files } })
    const txt = (name = 'notes.txt', size = 2048) => Object.defineProperty(new File(['x'], name, { type: 'text/plain' }), 'size', { value: size })
    const section = () => screen.getByRole('region', { name: 'Chat' })
    const finishSend = () => chat.streamSend.mockImplementation(async (_i, _b, { onEvent }) => {
      onEvent(meta)
      onEvent({ event: 'done', data: { message: { id: 'A1', role: 'assistant', content: 'It says hello.', status: 'complete' } } })
    })

    beforeEach(() => {
      chat.uploadAttachment.mockResolvedValue(ATT)
      chat.deleteAttachment.mockResolvedValue('')
      chat.getAttachment.mockResolvedValue({ ...ATT, warnings: ['Some warning'] })
      chat.getAttachmentText.mockResolvedValue({ text: 'file contents here', total_chars: 18 })
    })

    it('attaching a file creates the conversation, uploads into it, and shows a chip', async () => {
      renderAt()
      await screen.findByText('Networking notes')
      pick(txt())
      expect(await screen.findByRole('button', { name: 'View notes.txt' })).toBeInTheDocument()
      expect(chat.createConversation).toHaveBeenCalledTimes(1)
      expect(chat.uploadAttachment).toHaveBeenCalledWith('C9', expect.objectContaining({ name: 'notes.txt' }), expect.anything())
      await waitFor(() => expect(screen.getByTestId('where')).toHaveTextContent('/assistant/C9'))
    })

    it('sends the attachment ids with the message, clears the draft chips, and shows the file on the sent message', async () => {
      finishSend()
      renderAt()
      await screen.findByText('Networking notes')
      pick(txt())
      await screen.findByRole('button', { name: 'View notes.txt' })
      sendText('what does it say?')
      expect(await screen.findByText('It says hello.')).toBeInTheDocument()
      expect(chat.streamSend).toHaveBeenCalledWith('C9', { content: 'what does it say?', attachment_ids: ['ATT-1'] }, expect.anything())
      expect(chat.createConversation).toHaveBeenCalledTimes(1)       // the upload's conversation was reused
      const chips = screen.getAllByRole('list', { name: 'Attached files' })
      expect(chips).toHaveLength(1)                                  // draft area cleared; only the sent message's chip remains
      expect(within(chips[0]).getByText('notes.txt')).toBeInTheDocument()
      expect(screen.queryByRole('button', { name: 'Remove notes.txt' })).toBeNull()
    })

    it('clicking a chip opens the preview of what the assistant can read', async () => {
      renderAt()
      await screen.findByText('Networking notes')
      pick(txt())
      fireEvent.click(await screen.findByRole('button', { name: 'View notes.txt' }))
      expect(await screen.findByText('file contents here')).toBeInTheDocument()
      expect(screen.getByRole('list', { name: 'Warnings' })).toHaveTextContent('Some warning')
      fireEvent.keyDown(screen.getByRole('dialog', { name: 'notes.txt' }), { key: 'Escape' })
      expect(screen.queryByRole('dialog', { name: 'notes.txt' })).toBeNull()
    })

    it('blocks sending while an upload is still running, then allows it', async () => {
      let finish
      chat.uploadAttachment.mockImplementation(() => new Promise((r) => { finish = () => r(ATT) }))
      finishSend()
      renderAt()
      await screen.findByText('Networking notes')
      pick(txt())
      fireEvent.change(box(), { target: { value: 'hello' } })
      await waitFor(() => expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled())
      expect(screen.getByText('Waiting for uploads to finish…')).toBeInTheDocument()
      finish()
      await waitFor(() => expect(screen.getByRole('button', { name: 'Send message' })).toBeEnabled())
    })

    it('rejects unsupported files locally with a reason, without any upload', async () => {
      renderAt()
      await screen.findByText('Networking notes')
      pick(new File(['MZ'], 'tool.exe'), new File(['x'], 'archive.rar'))
      expect(await screen.findByText(/\.exe files aren't supported/)).toBeInTheDocument()
      expect(screen.getByText(/\.rar files aren't supported/)).toBeInTheDocument()
      expect(chat.uploadAttachment).not.toHaveBeenCalled()
      fireEvent.click(screen.getByRole('button', { name: 'Dismiss tool.exe' }))
      expect(screen.queryByText('tool.exe')).toBeNull()
    })

    it('shows the server\'s reason when an upload is refused, and the message can still be sent without it', async () => {
      chat.uploadAttachment.mockRejectedValue({ message: "This PDF is password-protected, so its text can't be read." })
      finishSend()
      renderAt()
      await screen.findByText('Networking notes')
      pick(new File(['%PDF'], 'enc.pdf'))
      expect(await screen.findByText(/password-protected/)).toBeInTheDocument()
      sendText('never mind')
      await waitFor(() => expect(chat.streamSend).toHaveBeenCalled())
      expect(chat.streamSend.mock.calls[0][1]).toEqual({ content: 'never mind' })
    })

    it('removing a ready chip deletes the stored file', async () => {
      renderAt()
      await screen.findByText('Networking notes')
      pick(txt())
      fireEvent.click(await screen.findByRole('button', { name: 'Remove notes.txt' }))
      expect(chat.deleteAttachment).toHaveBeenCalledWith('ATT-1')
      expect(screen.queryByRole('button', { name: 'View notes.txt' })).toBeNull()
    })

    it('starting a new conversation discards unsent attachments', async () => {
      renderAt()
      await screen.findByText('Networking notes')
      pick(txt())
      await screen.findByRole('button', { name: 'View notes.txt' })
      fireEvent.click(screen.getByRole('button', { name: /New conversation/ }))
      await waitFor(() => expect(chat.deleteAttachment).toHaveBeenCalledWith('ATT-1'))
      expect(screen.queryByRole('button', { name: 'View notes.txt' })).toBeNull()
    })

    it('accepts files dropped on the chat area and shows a drop overlay only for file drags', async () => {
      renderAt()
      await screen.findByText('Networking notes')
      fireEvent.dragEnter(section(), { dataTransfer: { types: ['text/plain'] } })
      expect(screen.queryByTestId('drop-overlay')).toBeNull()
      fireEvent.dragEnter(section(), { dataTransfer: { types: ['Files'] } })
      expect(screen.getByTestId('drop-overlay')).toHaveTextContent('Drop files to attach')
      fireEvent.dragLeave(section(), { relatedTarget: document.body })
      expect(screen.queryByTestId('drop-overlay')).toBeNull()
      fireEvent.dragEnter(section(), { dataTransfer: { types: ['Files'] } })
      fireEvent.drop(section(), { dataTransfer: { types: ['Files'], files: [txt('dropped.txt')] } })
      expect(screen.queryByTestId('drop-overlay')).toBeNull()
      expect(await screen.findByRole('button', { name: 'View dropped.txt' })).toBeInTheDocument()
      expect(chat.uploadAttachment.mock.calls[0][1].name).toBe('dropped.txt')
    })

    it('ignores non-file drops (e.g. dragged text)', async () => {
      renderAt()
      await screen.findByText('Networking notes')
      fireEvent.drop(section(), { dataTransfer: { types: ['text/plain'], files: [] } })
      expect(chat.uploadAttachment).not.toHaveBeenCalled()
    })

    it('shows the files attached to earlier messages when a conversation is opened', async () => {
      chat.getConversation.mockResolvedValue({ id: 'C1', title: 'Networking notes', messages: [
        { id: 'U1', role: 'user', content: 'summarise', status: 'complete', attachments: [{ id: 'ATT-7', filename: 'report.pdf', kind: 'pdf', size_bytes: 40960 }] },
        { id: 'A1', role: 'assistant', content: 'Here is a summary.', status: 'complete' } ] })
      renderAt('/assistant/C1')
      fireEvent.click(await screen.findByRole('button', { name: 'View report.pdf' }))
      expect(chat.getAttachment).toHaveBeenCalledWith('ATT-7')
    })
  })
})
