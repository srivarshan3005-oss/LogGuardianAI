import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import MessageBubble from '../MessageBubble'
import { mockClipboard } from './helpers'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))

const user = { id: 'U1', role: 'user', content: 'What is 2+2?', status: 'complete' }
const assistant = { id: 'A1', role: 'assistant', content: 'It is **4**.', status: 'complete', provider: 'ollama', model: 'llama3.2', prompt_tokens: 12, completion_tokens: 5 }

describe('MessageBubble', () => {
  let writeText
  beforeEach(() => { writeText = mockClipboard() })

  it('renders user text verbatim (no markdown) and assistant text as markdown', () => {
    const { rerender, container } = render(<MessageBubble message={{ ...user, content: '**not bold** <b>x</b>' }} />)
    expect(screen.getByText('**not bold** <b>x</b>')).toBeInTheDocument()
    expect(container.querySelector('strong')).toBeNull()
    rerender(<MessageBubble message={assistant} />)
    expect(container.querySelector('strong')).toHaveTextContent('4')
  })

  it('shows provider, model and reported token usage on assistant messages', () => {
    render(<MessageBubble message={assistant} />)
    expect(screen.getByText(/ollama · llama3\.2/)).toBeInTheDocument()
    expect(screen.getByText(/12 in \/ 5 out tokens/)).toBeInTheDocument()
  })

  it('omits usage when the provider reported none', () => {
    render(<MessageBubble message={{ ...assistant, prompt_tokens: null, completion_tokens: null }} />)
    expect(screen.queryByText(/tokens/)).toBeNull()
  })

  it('copies the raw message text', async () => {
    render(<MessageBubble message={assistant} />)
    fireEvent.click(screen.getByRole('button', { name: 'Copy message' }))
    await waitFor(() => expect(writeText).toHaveBeenCalledWith('It is **4**.'))
    expect(await screen.findByRole('button', { name: 'Copied' })).toBeInTheDocument()
  })

  it('edits a user message: save resends the new text, cancel and unchanged do not', () => {
    const onEdit = vi.fn()
    render(<MessageBubble message={user} onEdit={onEdit} />)
    fireEvent.click(screen.getByRole('button', { name: 'Edit message' }))
    const box = screen.getByRole('textbox', { name: 'Edit your message' })
    expect(box).toHaveValue('What is 2+2?')
    fireEvent.click(screen.getByRole('button', { name: 'Cancel' }))
    expect(onEdit).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Edit message' }))
    fireEvent.click(screen.getByRole('button', { name: /save/i })) // unchanged
    expect(onEdit).not.toHaveBeenCalled()

    fireEvent.click(screen.getByRole('button', { name: 'Edit message' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Edit your message' }), { target: { value: '  What is 3+3?  ' } })
    fireEvent.click(screen.getByRole('button', { name: /save/i }))
    expect(onEdit).toHaveBeenCalledWith('U1', 'What is 3+3?')
    expect(screen.queryByRole('textbox', { name: 'Edit your message' })).toBeNull()
  })

  it('does not allow saving a blank edit', () => {
    render(<MessageBubble message={user} onEdit={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Edit message' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'Edit your message' }), { target: { value: '   ' } })
    expect(screen.getByRole('button', { name: /save/i })).toBeDisabled()
  })

  it('offers regenerate only on the last assistant message and disables actions while busy', () => {
    const onRegenerate = vi.fn()
    const { rerender } = render(<MessageBubble message={assistant} onRegenerate={onRegenerate} />)
    expect(screen.queryByRole('button', { name: 'Regenerate response' })).toBeNull()
    rerender(<MessageBubble message={assistant} isLastAssistant onRegenerate={onRegenerate} />)
    fireEvent.click(screen.getByRole('button', { name: 'Regenerate response' }))
    expect(onRegenerate).toHaveBeenCalledTimes(1)
    rerender(<MessageBubble message={assistant} isLastAssistant busy onRegenerate={onRegenerate} />)
    expect(screen.getByRole('button', { name: 'Regenerate response' })).toBeDisabled()
    rerender(<MessageBubble message={user} busy onEdit={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Edit message' })).toBeDisabled()
  })

  it('labels stopped and errored answers as incomplete', () => {
    const { rerender } = render(<MessageBubble message={{ ...assistant, status: 'stopped' }} />)
    expect(screen.getByText(/generation stopped/i)).toBeInTheDocument()
    rerender(<MessageBubble message={{ ...assistant, status: 'error' }} />)
    expect(screen.getByText(/interrupted by an error/i)).toBeInTheDocument()
  })

  it('hides actions while the answer is still streaming', () => {
    render(<MessageBubble message={{ id: 's', role: 'assistant', content: 'partial' }} streaming />)
    expect(screen.queryByRole('button', { name: 'Copy message' })).toBeNull()
    expect(screen.getByText('partial')).toBeInTheDocument()
  })

  it('shows the files attached to a user message and opens them', () => {
    const onOpen = vi.fn()
    render(<MessageBubble message={{ ...user, attachments: [{ id: 'A1', filename: 'spec.docx', kind: 'docx', size_bytes: 2048 }] }} onOpenAttachment={onOpen} />)
    fireEvent.click(screen.getByRole('button', { name: 'View spec.docx' }))
    expect(onOpen).toHaveBeenCalledWith('A1', 'spec.docx')
    expect(screen.getByText('What is 2+2?')).toBeInTheDocument()
  })

  it('shows no attachment list for messages without files', () => {
    render(<MessageBubble message={user} />)
    expect(screen.queryByRole('list', { name: 'Attached files' })).toBeNull()
  })
})
