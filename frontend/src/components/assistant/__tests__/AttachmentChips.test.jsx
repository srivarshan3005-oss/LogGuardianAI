import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import AttachmentChips from '../AttachmentChips'

describe('AttachmentChips', () => {
  it('renders nothing for an empty list', () => {
    const { container } = render(<AttachmentChips items={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows pending items by state: uploading with percent, ready with size, error with reason', () => {
    render(<AttachmentChips items={[
      { localId: 'u1', name: 'big.pdf', size: 2048, status: 'uploading', progress: 0.42 },
      { localId: 'r1', name: 'notes.txt', size: 4096, status: 'ready', progress: 1, attachment: { id: 'A1', kind: 'text', warnings: [] } },
      { localId: 'e1', name: 'bad.exe', size: 10, status: 'error', error: "Unsupported type." },
    ]} onRemove={vi.fn()} onOpen={vi.fn()} />)
    expect(screen.getByText('42%')).toBeInTheDocument()
    expect(screen.getByText('4.0 KB')).toBeInTheDocument()
    expect(screen.getByRole('alert')).toHaveTextContent('Unsupported type.')
    expect(screen.getByRole('list', { name: 'Attached files' })).toBeInTheDocument()
  })

  it('removes/dismisses with accurate labels', () => {
    const onRemove = vi.fn()
    render(<AttachmentChips items={[
      { localId: 'r1', name: 'a.txt', size: 1, status: 'ready', attachment: { id: 'A1', kind: 'text' } },
      { localId: 'e1', name: 'b.exe', size: 1, status: 'error', error: 'no' },
    ]} onRemove={onRemove} />)
    fireEvent.click(screen.getByRole('button', { name: 'Remove a.txt' }))
    fireEvent.click(screen.getByRole('button', { name: 'Dismiss b.exe' }))
    expect(onRemove.mock.calls).toEqual([['r1'], ['e1']])
  })

  it('only ready files open the preview; uploading and errored ones are not clickable', () => {
    const onOpen = vi.fn()
    render(<AttachmentChips items={[
      { localId: 'u1', name: 'up.txt', size: 1, status: 'uploading', progress: 0 },
      { localId: 'r1', name: 'ok.txt', size: 1, status: 'ready', attachment: { id: 'A1', kind: 'text' } },
    ]} onOpen={onOpen} />)
    expect(screen.queryByRole('button', { name: 'View up.txt' })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'View ok.txt' }))
    expect(onOpen).toHaveBeenCalledWith('A1', 'ok.txt')
  })

  it('flags files that came back with extraction warnings', () => {
    render(<AttachmentChips items={[{ localId: 'r', name: 'scan.pdf', size: 1, status: 'ready', attachment: { id: 'A', kind: 'pdf', warnings: ['a', 'b'] } }]} />)
    expect(screen.getByLabelText('2 warnings')).toBeInTheDocument()
  })

  it('renders the files of a sent message (no remove buttons)', () => {
    const onOpen = vi.fn()
    render(<AttachmentChips files={[{ id: 'A1', filename: 'proj.zip', kind: 'zip', size_bytes: 1048576 }]} onOpen={onOpen} />)
    expect(screen.getByText('1.0 MB')).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Remove/ })).toBeNull()
    fireEvent.click(screen.getByRole('button', { name: 'View proj.zip' }))
    expect(onOpen).toHaveBeenCalledWith('A1', 'proj.zip')
  })
})
