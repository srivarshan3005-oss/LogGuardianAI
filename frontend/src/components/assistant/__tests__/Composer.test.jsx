import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import Composer, { MAX_MESSAGE_CHARS } from '../Composer'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))

const box = () => screen.getByRole('textbox', { name: 'Message' })
const type = (text) => fireEvent.change(box(), { target: { value: text } })

describe('Composer', () => {
  it('sends on Enter, clears the box, and does not send on Shift+Enter', async () => {
    const onSend = vi.fn().mockResolvedValue(true)
    render(<Composer onSend={onSend} onStop={vi.fn()} streaming={false} />)
    type('hello')
    fireEvent.keyDown(box(), { key: 'Enter', shiftKey: true })
    expect(onSend).not.toHaveBeenCalled()
    fireEvent.keyDown(box(), { key: 'Enter' })
    await waitFor(() => expect(onSend).toHaveBeenCalledWith('hello'))
    expect(box()).toHaveValue('')
  })

  it('does not send while an IME composition is in progress', () => {
    const onSend = vi.fn()
    render(<Composer onSend={onSend} onStop={vi.fn()} streaming={false} />)
    type('こん')
    fireEvent.keyDown(box(), { key: 'Enter', isComposing: true })
    expect(onSend).not.toHaveBeenCalled()
  })

  it('disables Send for empty/whitespace input', () => {
    render(<Composer onSend={vi.fn()} onStop={vi.fn()} streaming={false} />)
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
    type('   ')
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
    type('x')
    expect(screen.getByRole('button', { name: 'Send message' })).toBeEnabled()
  })

  it('gives the text back when the send is rejected', async () => {
    const onSend = vi.fn().mockResolvedValue(false)
    render(<Composer onSend={onSend} onStop={vi.fn()} streaming={false} />)
    type('keep me')
    fireEvent.click(screen.getByRole('button', { name: 'Send message' }))
    await waitFor(() => expect(box()).toHaveValue('keep me'))
  })

  it('shows Stop while streaming (button and Esc) and blocks sending', () => {
    const onStop = vi.fn()
    const onSend = vi.fn()
    render(<Composer onSend={onSend} onStop={onStop} streaming />)
    expect(screen.queryByRole('button', { name: 'Send message' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'Stop generating' }))
    fireEvent.keyDown(box(), { key: 'Escape' })
    expect(onStop).toHaveBeenCalledTimes(2)
    type('x')
    fireEvent.keyDown(box(), { key: 'Enter' })
    expect(onSend).not.toHaveBeenCalled()
  })

  it('warns and blocks sending beyond the maximum length', () => {
    const onSend = vi.fn()
    render(<Composer onSend={onSend} onStop={vi.fn()} streaming={false} />)
    type('a'.repeat(MAX_MESSAGE_CHARS + 1))
    expect(screen.getByRole('alert')).toHaveTextContent(/32,001|32\u202f001|32.001/)
    expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
    fireEvent.keyDown(box(), { key: 'Enter' })
    expect(onSend).not.toHaveBeenCalled()
  })

  it('can be prefilled from outside (starter prompts)', () => {
    const { rerender } = render(<Composer onSend={vi.fn()} onStop={vi.fn()} streaming={false} initialValue="" />)
    rerender(<Composer onSend={vi.fn()} onStop={vi.fn()} streaming={false} initialValue="Explain HTTPS" />)
    expect(box()).toHaveValue('Explain HTTPS')
  })

  describe('attachments', () => {
    const hook = (over = {}) => ({ items: [], uploading: false, addFiles: vi.fn(), remove: vi.fn(), ...over })

    it('has no attach controls unless attachments are enabled', () => {
      render(<Composer onSend={vi.fn()} onStop={vi.fn()} streaming={false} />)
      expect(screen.queryByRole('button', { name: 'Attach files' })).toBeNull()
    })

    it('the attach button opens a multi-file picker restricted to supported types, and forwards chosen files', () => {
      const a = hook()
      render(<Composer onSend={vi.fn()} onStop={vi.fn()} streaming={false} attachments={a} />)
      const input = screen.getByLabelText('Choose files to attach')
      expect(input).toHaveAttribute('multiple')
      expect(input.getAttribute('accept')).toContain('.pdf')
      expect(input.getAttribute('accept')).not.toContain('.exe')
      const click = vi.spyOn(input, 'click')
      fireEvent.click(screen.getByRole('button', { name: 'Attach files' }))
      expect(click).toHaveBeenCalled()
      const file = new File(['x'], 'a.txt', { type: 'text/plain' })
      fireEvent.change(input, { target: { files: [file] } })
      expect(a.addFiles).toHaveBeenCalledWith([file])
    })

    it('pasting a screenshot attaches it, but pasting text is left to the browser', () => {
      const a = hook()
      render(<Composer onSend={vi.fn()} onStop={vi.fn()} streaming={false} attachments={a} />)
      const img = new File(['png'], 'shot.png', { type: 'image/png' })
      fireEvent.paste(box(), { clipboardData: { files: [img], getData: () => '' } })
      expect(a.addFiles).toHaveBeenCalledWith([img])
      a.addFiles.mockClear()
      fireEvent.paste(box(), { clipboardData: { files: [img], getData: () => 'some pasted text' } })
      expect(a.addFiles).not.toHaveBeenCalled()
    })

    it('shows chips, blocks sending while uploading, and says why', () => {
      const a = hook({ uploading: true, items: [{ localId: 'u', name: 'big.pdf', size: 1, status: 'uploading', progress: 0.1 }] })
      const onSend = vi.fn()
      render(<Composer onSend={onSend} onStop={vi.fn()} streaming={false} attachments={a} />)
      expect(screen.getByText('big.pdf')).toBeInTheDocument()
      type('hello')
      expect(screen.getByRole('button', { name: 'Send message' })).toBeDisabled()
      fireEvent.keyDown(box(), { key: 'Enter' })
      expect(onSend).not.toHaveBeenCalled()
      expect(screen.getByText('Waiting for uploads to finish…')).toBeInTheDocument()
    })

    it('disables attaching while a reply is streaming', () => {
      render(<Composer onSend={vi.fn()} onStop={vi.fn()} streaming attachments={hook()} />)
      expect(screen.getByRole('button', { name: 'Attach files' })).toBeDisabled()
    })
  })
})
