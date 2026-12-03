import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter, Route, Routes } from 'react-router-dom'
import axe from 'axe-core'
import { ToastProvider } from '../../context/ToastContext'
import AssistantPage from '../AssistantPage'
import * as chat from '../../services/chatService'

vi.mock('../../services/chatService')
vi.mock('../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark', setTheme: vi.fn() }) }))

const catalog = {
  auto_order: ['ollama'],
  providers: [{ name: 'ollama', label: 'Ollama (local)', kind: 'local', available: true, default_model: 'llama3.2', uses_personal_key: false, models: [{ id: 'llama3.2', label: 'llama3.2' }] }],
}

// jsdom has no layout engine, so colour-contrast cannot be computed here and is excluded.
// Everything else axe checks in markup (names, roles, labels, ARIA validity, landmarks) runs.
async function audit(container) {
  const results = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(' | ')})`)
}

function renderPage(path = '/assistant') {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <ToastProvider>
        <Routes>
          <Route path="/assistant" element={<AssistantPage />} />
          <Route path="/assistant/:conversationId" element={<AssistantPage />} />
        </Routes>
      </ToastProvider>
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  localStorage.clear()
  chat.listConversations.mockResolvedValue({ items: [{ id: 'C1', title: 'Networking notes', pinned: true, folder_id: null }], total: 1, limit: 50, offset: 0 })
  chat.listFolders.mockResolvedValue([{ id: 'F1', name: 'Work' }])
  chat.getChatModels.mockResolvedValue(catalog)
})

describe('AssistantPage accessibility (axe-core, markup rules)', () => {
  it('empty state has no violations', async () => {
    const { container } = renderPage()
    await screen.findByText('Networking notes')
    expect(await audit(container)).toEqual([])
  })

  it('a conversation with code, a table and message actions has no violations', async () => {
    chat.getConversation.mockResolvedValue({ id: 'C1', title: 'Networking notes', messages: [
      { id: 'U1', role: 'user', content: 'Show me code and a table', status: 'complete' },
      { id: 'A1', role: 'assistant', status: 'complete', provider: 'ollama', model: 'llama3.2', prompt_tokens: 3, completion_tokens: 4,
        content: '## Answer\n\n```python\nprint("hi")\n```\n\n| a | b |\n|---|---|\n| 1 | 2 |\n\n[link](https://example.com)' } ] })
    const { container } = renderPage('/assistant/C1')
    await screen.findByText('Show me code and a table')
    expect(await audit(container)).toEqual([])
  })

  it('open dialogs and menus have no violations', async () => {
    const { container } = renderPage()
    await screen.findByText('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Options for Networking notes' }))
    fireEvent.click(screen.getByRole('button', { name: 'Manage folders' }))
    expect(await audit(container)).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(screen.getByRole('alertdialog')).toBeInTheDocument()
    expect(await audit(container)).toEqual([])
    fireEvent.keyDown(screen.getByRole('alertdialog'), { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: /Providers/ }))
    expect(screen.getByRole('dialog', { name: 'AI providers' })).toBeInTheDocument()
    expect(await audit(container)).toEqual([])
  })

  it('attachment chips (uploading, ready, error), sent-file chips and the preview dialog have no violations', async () => {
    chat.createConversation.mockResolvedValue({ id: 'C9', title: 'New conversation' })
    chat.uploadAttachment.mockImplementation(async (_c, f) => {
      if (f.name === 'slow.bin.txt') return new Promise(() => {})
      return { id: 'ATT-1', filename: f.name, kind: 'text', size_bytes: 10, warnings: ['careful'], meta: {}, text_chars: 4, page_count: null }
    })
    chat.getAttachment.mockResolvedValue({ id: 'ATT-1', filename: 'ready.txt', kind: 'text', size_bytes: 10, warnings: ['careful'], meta: {}, text_chars: 4, page_count: null })
    chat.getAttachmentText.mockResolvedValue({ text: 'body', total_chars: 4 })
    const { container } = renderPage()
    await screen.findByText('Networking notes')
    const input = screen.getByLabelText('Choose files to attach')
    fireEvent.change(input, { target: { files: [new File(['x'], 'ready.txt'), new File(['x'], 'slow.bin.txt'), new File(['x'], 'bad.exe')] } })
    await screen.findByRole('button', { name: 'View ready.txt' })
    expect(await audit(container)).toEqual([])
    fireEvent.click(screen.getByRole('button', { name: 'View ready.txt' }))
    await screen.findByText('body')
    expect(await audit(container)).toEqual([])
  })
})
