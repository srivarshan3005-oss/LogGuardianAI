import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import AttachmentPreviewDialog from '../AttachmentPreviewDialog'
import * as chat from '../../../services/chatService'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))
vi.mock('../../../services/chatService')

const META = { id: 'A1', filename: 'report.pdf', kind: 'pdf', size_bytes: 20480, page_count: 3, text_chars: 40000, warnings: ['No text found on page(s) 2. They may be scanned images; OCR is not implemented.'] }

beforeEach(() => {
  vi.resetAllMocks()
  chat.getAttachment.mockResolvedValue(META)
  chat.getAttachmentText.mockResolvedValue({ text: 'first chunk of text', total_chars: 40000 })
})

describe('AttachmentPreviewDialog', () => {
  it('renders nothing without an attachment id', () => {
    const { container } = render(<AttachmentPreviewDialog attachmentId={null} onClose={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows metadata, extraction warnings and the text the assistant can read', async () => {
    render(<AttachmentPreviewDialog attachmentId="A1" filename="report.pdf" onClose={vi.fn()} />)
    expect(await screen.findByText('first chunk of text')).toBeInTheDocument()
    expect(screen.getByRole('dialog', { name: 'report.pdf' })).toHaveAttribute('aria-modal', 'true')
    expect(screen.getByText(/pdf · 20 KB · .+ · 3 pages · 40,000 characters readable by the assistant/)).toBeInTheDocument()
    expect(screen.getByRole('list', { name: 'Warnings' })).toHaveTextContent(/scanned images/)
    expect(chat.getAttachmentText).toHaveBeenCalledWith('A1', { offset: 0, limit: 20000 })
  })

  it('pages through long text', async () => {
    chat.getAttachmentText.mockResolvedValueOnce({ text: 'AAAA', total_chars: 8 }).mockResolvedValueOnce({ text: 'BBBB', total_chars: 8 })
    render(<AttachmentPreviewDialog attachmentId="A1" filename="r.pdf" onClose={vi.fn()} />)
    fireEvent.click(await screen.findByRole('button', { name: /Load more \(4 characters left\)/ }))
    await waitFor(() => expect(screen.getByLabelText('Extracted text')).toHaveTextContent('AAAABBBB'))
    expect(chat.getAttachmentText).toHaveBeenLastCalledWith('A1', { offset: 4, limit: 20000 })
    expect(screen.queryByRole('button', { name: /Load more/ })).toBeNull()
  })

  it('searches inside the file and shows page/line locations', async () => {
    chat.searchAttachment.mockResolvedValue([{ label: 'page 2', start_line: null, end_line: null, snippet: 'three-way handshake', score: 2 }, { label: null, start_line: 4, end_line: 9, snippet: 'def connect', score: 1 }])
    render(<AttachmentPreviewDialog attachmentId="A1" filename="r.pdf" onClose={vi.fn()} />)
    await screen.findByText('first chunk of text')
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search inside this file' }), { target: { value: ' handshake ' } })
    fireEvent.click(screen.getByRole('button', { name: /^Search$/ }))
    const results = await screen.findByRole('region', { name: 'Search results' })
    expect(chat.searchAttachment).toHaveBeenCalledWith('A1', 'handshake')
    expect(results).toHaveTextContent('page 2')
    expect(results).toHaveTextContent('lines 4–9')
    chat.searchAttachment.mockResolvedValueOnce([])
    fireEvent.click(screen.getByRole('button', { name: /^Search$/ }))
    expect(await screen.findByText('No matches.')).toBeInTheDocument()
  })

  it('does not search for blank queries', async () => {
    render(<AttachmentPreviewDialog attachmentId="A1" filename="r.pdf" onClose={vi.fn()} />)
    await screen.findByText('first chunk of text')
    expect(screen.getByRole('button', { name: /^Search$/ })).toBeDisabled()
  })

  it('downloads through the authenticated service and reports download failures', async () => {
    chat.downloadAttachment.mockResolvedValueOnce().mockRejectedValueOnce({ message: 'File is no longer available' })
    render(<AttachmentPreviewDialog attachmentId="A1" filename="r.pdf" onClose={vi.fn()} />)
    await screen.findByText('first chunk of text')
    fireEvent.click(screen.getByRole('button', { name: /Download/ }))
    await waitFor(() => expect(chat.downloadAttachment).toHaveBeenCalledWith('A1', 'report.pdf'))
    fireEvent.click(screen.getByRole('button', { name: /Download/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('File is no longer available')
  })

  it('explains images instead of showing a text pane', async () => {
    chat.getAttachment.mockResolvedValue({ ...META, kind: 'image', filename: 'shot.png', page_count: null, text_chars: 0, warnings: [] })
    chat.getAttachmentText.mockResolvedValue({ text: '', total_chars: 0 })
    render(<AttachmentPreviewDialog attachmentId="A2" filename="shot.png" onClose={vi.fn()} />)
    expect(await screen.findByText(/Raw image pixels are sent only when server image-transmission opt-in and organization external-AI consent are both enabled/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Extracted text')).toBeNull()
  })

  it('shows a load error, and closes with Escape and the close button', async () => {
    chat.getAttachment.mockRejectedValue({ message: 'Attachment not found' })
    const onClose = vi.fn()
    render(<AttachmentPreviewDialog attachmentId="A1" filename="gone.txt" onClose={onClose} />)
    expect(await screen.findByRole('alert')).toHaveTextContent('Attachment not found')
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: 'Close file preview' }))
    expect(onClose).toHaveBeenCalledTimes(2)
    expect(screen.getByRole('button', { name: 'Close file preview' })).toHaveFocus()
  })
})
