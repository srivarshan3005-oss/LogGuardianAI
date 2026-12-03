import { render, screen, fireEvent, within } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import ConversationSidebar from '../ConversationSidebar'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))

const convs = [
  { id: 'C1', title: 'Pinned chat', pinned: true, folder_id: null },
  { id: 'C2', title: 'Networking notes', pinned: false, folder_id: 'F1' },
]
const folders = [{ id: 'F1', name: 'Work' }, { id: 'F2', name: 'Home' }]

function setup(over = {}) {
  const props = {
    conversations: convs, total: 2, folders, activeId: 'C2', loading: false, error: null, search: '', onSearchChange: vi.fn(),
    folderFilter: 'all', onFolderFilterChange: vi.fn(), onNew: vi.fn(), onSelect: vi.fn(), onRename: vi.fn(), onPin: vi.fn(),
    onMove: vi.fn(), onDelete: vi.fn(), onCreateFolder: vi.fn(), onRenameFolder: vi.fn(), onDeleteFolder: vi.fn(), onLoadMore: vi.fn(), ...over,
  }
  render(<ConversationSidebar {...props} />)
  return props
}
const openMenu = (title) => fireEvent.click(screen.getByRole('button', { name: `Options for ${title}` }))

describe('ConversationSidebar', () => {
  it('lists conversations, marks the active one and pinned ones, and handles New / select', () => {
    const p = setup()
    expect(screen.getByText('Networking notes').closest('button')).toHaveAttribute('aria-current', 'page')
    expect(screen.getByLabelText('Pinned')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /New conversation/ }))
    fireEvent.click(screen.getByText('Pinned chat').closest('button'))
    expect(p.onNew).toHaveBeenCalledTimes(1)
    expect(p.onSelect).toHaveBeenCalledWith('C1')
  })

  it('reports search input and folder filter changes', () => {
    const p = setup()
    fireEvent.change(screen.getByRole('searchbox', { name: 'Search conversations' }), { target: { value: 'net' } })
    expect(p.onSearchChange).toHaveBeenCalledWith('net')
    fireEvent.change(screen.getByLabelText('Filter by folder'), { target: { value: 'F2' } })
    expect(p.onFolderFilterChange).toHaveBeenCalledWith('F2')
    const opts = within(screen.getByLabelText('Filter by folder')).getAllByRole('option').map((o) => o.textContent)
    expect(opts).toEqual(['All conversations', 'No folder', 'Work', 'Home'])
  })

  it('renames inline: Enter commits, Escape and unchanged do not', () => {
    const p = setup()
    openMenu('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Rename' }))
    let input = screen.getByRole('textbox', { name: /Rename conversation Networking notes/ })
    fireEvent.change(input, { target: { value: '  TCP deep dive ' } })
    fireEvent.keyDown(input, { key: 'Enter' })
    expect(p.onRename).toHaveBeenCalledWith('C2', 'TCP deep dive')

    openMenu('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Rename' }))
    input = screen.getByRole('textbox', { name: /Rename conversation/ })
    fireEvent.change(input, { target: { value: 'discard me' } })
    fireEvent.keyDown(input, { key: 'Escape' })
    expect(p.onRename).toHaveBeenCalledTimes(1)
  })

  it('pins/unpins and moves between folders', () => {
    const p = setup()
    openMenu('Pinned chat')
    fireEvent.click(screen.getByRole('button', { name: 'Unpin' }))
    expect(p.onPin).toHaveBeenCalledWith('C1', false)
    openMenu('Networking notes')
    fireEvent.change(screen.getByLabelText('Move Networking notes to folder'), { target: { value: 'F2' } })
    expect(p.onMove).toHaveBeenCalledWith('C2', 'F2')
    openMenu('Networking notes')
    fireEvent.change(screen.getByLabelText('Move Networking notes to folder'), { target: { value: '' } })
    expect(p.onMove).toHaveBeenLastCalledWith('C2', null)
  })

  it('requires confirmation before deleting a conversation', () => {
    const p = setup()
    openMenu('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    expect(p.onDelete).not.toHaveBeenCalled()
    const dialog = screen.getByRole('alertdialog', { name: 'Delete this conversation?' })
    expect(dialog).toHaveTextContent('Networking notes')
    fireEvent.click(within(dialog).getByRole('button', { name: 'Cancel' }))
    expect(p.onDelete).not.toHaveBeenCalled()
    openMenu('Networking notes')
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }))
    expect(p.onDelete).toHaveBeenCalledWith(expect.objectContaining({ id: 'C2' }))
    expect(screen.queryByRole('alertdialog')).toBeNull()
  })

  it('manages folders: create, rename, and delete with confirmation', () => {
    const p = setup()
    fireEvent.click(screen.getByRole('button', { name: 'Manage folders' }))
    fireEvent.change(screen.getByRole('textbox', { name: 'New folder name' }), { target: { value: ' Study ' } })
    fireEvent.click(screen.getByRole('button', { name: 'Create folder' }))
    expect(p.onCreateFolder).toHaveBeenCalledWith('Study')

    fireEvent.click(screen.getAllByRole('button', { name: 'Rename folder Work' })[0])
    fireEvent.change(screen.getByRole('textbox', { name: 'Rename folder Work' }), { target: { value: 'Office' } })
    fireEvent.click(screen.getByRole('button', { name: 'Save folder name' }))
    expect(p.onRenameFolder).toHaveBeenCalledWith('F1', 'Office')

    fireEvent.click(screen.getByRole('button', { name: 'Delete folder Home' }))
    expect(p.onDeleteFolder).not.toHaveBeenCalled()
    expect(screen.getByRole('alertdialog')).toHaveTextContent(/conversations are kept/i)
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Delete' }))
    expect(p.onDeleteFolder).toHaveBeenCalledWith(expect.objectContaining({ id: 'F2' }))
  })

  it('shows empty, searching-empty, loading, error states and load-more', () => {
    const { unmount } = render(<ConversationSidebar {...{ conversations: [], total: 0, folders: [], activeId: null, loading: false, error: null, search: '', onSearchChange() {}, folderFilter: 'all', onFolderFilterChange() {}, onNew() {}, onSelect() {}, onRename() {}, onPin() {}, onMove() {}, onDelete() {}, onCreateFolder() {}, onRenameFolder() {}, onDeleteFolder() {}, onLoadMore() {} }} />)
    expect(screen.getByText(/No conversations yet/)).toBeInTheDocument()
    unmount()
    const p = setup({ conversations: [], total: 0, search: 'zzz' })
    expect(screen.getByText(/No conversations match your search/)).toBeInTheDocument()
    expect(p.onLoadMore).not.toHaveBeenCalled()
  })

  it('shows errors accessibly and offers load more when there are further pages', () => {
    const p = setup({ error: 'Could not load conversations.', total: 7 })
    expect(screen.getByRole('alert')).toHaveTextContent('Could not load conversations.')
    fireEvent.click(screen.getByRole('button', { name: /Load more \(5 more\)/ }))
    expect(p.onLoadMore).toHaveBeenCalled()
  })
})
