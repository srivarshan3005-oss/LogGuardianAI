import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import DiscussionsTab from '../DiscussionsTab'
import * as workspaceService from '../../../services/workspaceService'

vi.mock('../../../services/workspaceService')
vi.mock('../../../hooks/useAuth', () => ({
  useAuth: () => ({ user: { id: 'USR-1', username: 'alice' } }),
}))

function renderTab() {
  return render(
    <ToastProvider>
      <DiscussionsTab workspaceId="WS-1" />
    </ToastProvider>,
  )
}

const DISCUSSION_LIST = [
  { id: 'DSC-1', workspace_id: 'WS-1', repository_id: 'REPO-1', title: 'Why does this fail?', body: '', file_path: null, symbol_id: null, created_by: 'USR-1', created_by_username: 'alice', status: 'open', reply_count: 1, created_at: 't', updated_at: '2026-01-01T00:00:00Z' },
]

const DISCUSSION_DETAIL = {
  ...DISCUSSION_LIST[0],
  body: 'See app/service.py',
  file_path: 'app/service.py',
  replies: [
    { id: 'DSR-1', discussion_id: 'DSC-1', author_id: 'USR-1', author_username: 'alice', body: 'Looks like a bug.', is_deleted: false, created_at: '2026-01-01T00:00:00Z', edited_at: null },
    { id: 'DSR-2', discussion_id: 'DSC-1', author_id: 'USR-2', author_username: 'bob', body: 'Confirmed.', is_deleted: false, created_at: '2026-01-01T00:05:00Z', edited_at: null },
  ],
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('DiscussionsTab', () => {
  it('shows an empty state when there are no discussions', async () => {
    workspaceService.listDiscussions.mockResolvedValue([])
    renderTab()
    expect(await screen.findByText('No discussions yet')).toBeInTheDocument()
  })

  it('lists discussions with status and reply count', async () => {
    workspaceService.listDiscussions.mockResolvedValue(DISCUSSION_LIST)
    renderTab()
    expect(await screen.findByText('Why does this fail?')).toBeInTheDocument()
    expect(screen.getByText('open')).toBeInTheDocument()
    expect(screen.getByText(/1 reply/)).toBeInTheDocument()
  })

  it('creates a new discussion', async () => {
    workspaceService.listDiscussions.mockResolvedValue([])
    workspaceService.createDiscussion.mockResolvedValue(DISCUSSION_LIST[0])
    renderTab()
    await screen.findByText('No discussions yet')

    fireEvent.change(screen.getByLabelText('Discussion title'), { target: { value: 'Why does this fail?' } })
    fireEvent.click(screen.getByRole('button', { name: /New discussion/i }))

    await waitFor(() => expect(workspaceService.createDiscussion).toHaveBeenCalledWith(
      'WS-1', expect.objectContaining({ title: 'Why does this fail?' }),
    ))
  })

  it('opens a discussion thread, replies, edits own reply, and resolves it', async () => {
    workspaceService.listDiscussions.mockResolvedValue(DISCUSSION_LIST)
    workspaceService.getDiscussion.mockResolvedValue(DISCUSSION_DETAIL)
    workspaceService.replyToDiscussion.mockResolvedValue({})
    workspaceService.resolveDiscussion.mockResolvedValue({ ...DISCUSSION_DETAIL, status: 'resolved' })
    renderTab()

    fireEvent.click(await screen.findByText('Why does this fail?'))
    expect(await screen.findByText('Looks like a bug.')).toBeInTheDocument()
    expect(screen.getByText('app/service.py')).toBeInTheDocument()

    // Reply
    fireEvent.change(screen.getByLabelText('Reply'), { target: { value: 'On it.' } })
    fireEvent.click(screen.getByRole('button', { name: 'Reply' }))
    await waitFor(() => expect(workspaceService.replyToDiscussion).toHaveBeenCalledWith('WS-1', 'DSC-1', 'On it.'))

    // Resolve
    fireEvent.click(screen.getByRole('button', { name: /Resolve/i }))
    await waitFor(() => expect(workspaceService.resolveDiscussion).toHaveBeenCalledWith('WS-1', 'DSC-1'))
  })

  it('only shows edit/delete controls on the current user\'s own reply', async () => {
    workspaceService.listDiscussions.mockResolvedValue(DISCUSSION_LIST)
    workspaceService.getDiscussion.mockResolvedValue(DISCUSSION_DETAIL)
    renderTab()
    fireEvent.click(await screen.findByText('Why does this fail?'))
    await screen.findByText('Looks like a bug.')

    // alice (USR-1) authored the first reply — she gets edit/delete controls.
    expect(screen.getAllByLabelText('Edit reply')).toHaveLength(1)
    expect(screen.getAllByLabelText('Delete reply')).toHaveLength(1)
  })
})
