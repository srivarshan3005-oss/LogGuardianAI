import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import { OverviewTab, MembersTab, ActivityTab, NotificationsTab, AIAnalysisTab } from '../WorkspacePanel'
import * as workspaceService from '../../../services/workspaceService'

vi.mock('../../../services/workspaceService')

vi.mock('../../../hooks/useAuth', () => ({
  useAuth: () => ({ user: { id: 'USR-1', username: 'alice' } }),
}))

function withToast(ui) {
  return render(<ToastProvider>{ui}</ToastProvider>)
}

const DASHBOARD = {
  workspace: { id: 'WS-1', name: 'Backend team', description: '', repository_id: 'REPO-1', owner_user_id: 'USR-1', my_role: 'owner', member_count: 2, created_at: 't', updated_at: 't' },
  members: [{ id: 'WSM-1', user_id: 'USR-1', username: 'alice', role: 'owner', joined_at: 't' }],
  recent_activity: [{ id: 'AUD-1', action: 'workspace.discussion_created', entity_type: 'discussion', entity_id: 'DSC-1', actor_user_id: 'USR-1', details: {}, created_at: '2026-01-01T00:00:00Z' }],
  open_discussions: [{ id: 'DSC-1', workspace_id: 'WS-1', repository_id: 'REPO-1', title: 'Why does this fail?', body: '', file_path: null, symbol_id: null, created_by: 'USR-1', created_by_username: 'alice', status: 'open', reply_count: 0, created_at: 't', updated_at: '2026-01-01T00:00:00Z' }],
  open_reviews: [{ id: 'REV-1', workspace_id: 'WS-1', repository_id: 'REPO-1', title: 'Fix validation', description: '', base_ref: 'main', head_ref: 'feature-x', status: 'open', created_by: 'USR-1', reviewer_id: null, comment_count: 0, created_at: 't', updated_at: 't' }],
  recent_ai_activity: [],
  repository_health: { quality_score: 82 },
  incident_predictions: null,
  notifications: [],
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('OverviewTab', () => {
  it('loads and renders the dashboard', async () => {
    workspaceService.getDashboard.mockResolvedValue(DASHBOARD)
    withToast(<OverviewTab workspaceId="WS-1" />)
    expect(await screen.findByText('Fix validation')).toBeInTheDocument()
    expect(screen.getByText('Why does this fail?')).toBeInTheDocument()
    expect(screen.getByText('82')).toBeInTheDocument()
  })

  it('shows an error state on failure with a working retry', async () => {
    workspaceService.getDashboard.mockRejectedValueOnce({ message: 'boom' })
    withToast(<OverviewTab workspaceId="WS-1" />)
    expect(await screen.findByText('boom')).toBeInTheDocument()

    workspaceService.getDashboard.mockResolvedValue(DASHBOARD)
    fireEvent.click(screen.getByText(/Retry/i))
    expect(await screen.findByText('Fix validation')).toBeInTheDocument()
  })
})

describe('MembersTab', () => {
  const MEMBERS = [
    { id: 'WSM-1', user_id: 'USR-1', username: 'alice', role: 'owner', joined_at: '2026-01-01T00:00:00Z' },
    { id: 'WSM-2', user_id: 'USR-2', username: 'bob', role: 'member', joined_at: '2026-01-02T00:00:00Z' },
  ]

  it('owners/admins can add a member', async () => {
    workspaceService.listMembers.mockResolvedValue(MEMBERS)
    workspaceService.addMember.mockResolvedValue({ id: 'WSM-3', user_id: 'USR-3', username: 'carol', role: 'viewer', joined_at: 't' })
    withToast(<MembersTab workspaceId="WS-1" myRole="owner" />)
    await screen.findByText('bob')

    fireEvent.change(screen.getByLabelText('Username to add'), { target: { value: 'carol' } })
    fireEvent.click(screen.getByRole('button', { name: /Add member/i }))

    await waitFor(() => expect(workspaceService.addMember).toHaveBeenCalledWith('WS-1', 'carol', 'member'))
    expect(await screen.findByText('carol')).toBeInTheDocument()
  })

  it('viewers cannot see the add-member form or role/remove controls', async () => {
    workspaceService.listMembers.mockResolvedValue(MEMBERS)
    withToast(<MembersTab workspaceId="WS-1" myRole="viewer" />)
    await screen.findByText('bob')

    expect(screen.queryByLabelText('Username to add')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Remove bob')).not.toBeInTheDocument()
    // Read-only role badge, not an editable <select>, for a viewer.
    expect(screen.queryByLabelText('Role for bob')).not.toBeInTheDocument()
  })

  it('an admin can change a member role', async () => {
    workspaceService.listMembers.mockResolvedValue(MEMBERS)
    workspaceService.updateMemberRole.mockResolvedValue({ ...MEMBERS[1], role: 'admin' })
    withToast(<MembersTab workspaceId="WS-1" myRole="admin" />)
    await screen.findByText('bob')

    fireEvent.change(screen.getByLabelText('Role for bob'), { target: { value: 'admin' } })
    await waitFor(() => expect(workspaceService.updateMemberRole).toHaveBeenCalledWith('WS-1', 'USR-2', 'admin'))
  })

  it('removes a member after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    workspaceService.listMembers.mockResolvedValue(MEMBERS)
    workspaceService.removeMember.mockResolvedValue(undefined)
    withToast(<MembersTab workspaceId="WS-1" myRole="owner" />)
    await screen.findByText('bob')

    fireEvent.click(screen.getByLabelText('Remove bob'))
    await waitFor(() => expect(workspaceService.removeMember).toHaveBeenCalledWith('WS-1', 'USR-2'))
    await waitFor(() => expect(screen.queryByText('bob')).not.toBeInTheDocument())
  })

  it('marks the current user with "(you)"', async () => {
    workspaceService.listMembers.mockResolvedValue(MEMBERS)
    withToast(<MembersTab workspaceId="WS-1" myRole="owner" />)
    expect(await screen.findByText('(you)')).toBeInTheDocument()
  })
})

describe('ActivityTab', () => {
  it('shows an empty state with no activity', async () => {
    workspaceService.getActivity.mockResolvedValue([])
    withToast(<ActivityTab workspaceId="WS-1" />)
    expect(await screen.findByText('No activity yet')).toBeInTheDocument()
  })

  it('renders activity entries with readable action names', async () => {
    workspaceService.getActivity.mockResolvedValue([
      { id: 'AUD-1', action: 'workspace.discussion_created', entity_type: 'discussion', entity_id: 'DSC-1', actor_user_id: 'USR-1', details: {}, created_at: '2026-01-01T00:00:00Z' },
    ])
    withToast(<ActivityTab workspaceId="WS-1" />)
    expect(await screen.findByText('discussion created')).toBeInTheDocument()
  })
})

describe('NotificationsTab', () => {
  it('shows an empty state with no notifications', async () => {
    workspaceService.getNotifications.mockResolvedValue([])
    withToast(<NotificationsTab workspaceId="WS-1" />)
    expect(await screen.findByText('No notifications')).toBeInTheDocument()
  })

  it('renders notification entries', async () => {
    workspaceService.getNotifications.mockResolvedValue([
      { id: 'AUD-2', action: 'workspace.review_comment_created', entity_type: 'review_comment', entity_id: 'RVC-1', actor_user_id: 'USR-2', details: {}, created_at: '2026-01-01T00:00:00Z' },
    ])
    withToast(<NotificationsTab workspaceId="WS-1" />)
    expect(await screen.findByText('review comment created')).toBeInTheDocument()
  })
})

describe('AIAnalysisTab', () => {
  it('shows a message when no repository is linked', () => {
    withToast(<AIAnalysisTab workspaceId="WS-1" hasRepository={false} />)
    expect(screen.getByText('No repository linked')).toBeInTheDocument()
  })

  it('runs health analysis (a kind needing no extra input) and shows the result', async () => {
    workspaceService.requestAIAnalysis.mockResolvedValue({ kind: 'health', repository_id: 'REPO-1', result: { quality_score: 90 } })
    withToast(<AIAnalysisTab workspaceId="WS-1" hasRepository={true} />)

    fireEvent.click(screen.getByRole('button', { name: /Run analysis/i }))
    await waitFor(() => expect(workspaceService.requestAIAnalysis).toHaveBeenCalledWith('WS-1', { kind: 'health' }))
    expect(await screen.findByText(/Result — health/)).toBeInTheDocument()
  })

  it('requires a question before running assistant analysis', async () => {
    withToast(<AIAnalysisTab workspaceId="WS-1" hasRepository={true} />)
    fireEvent.click(screen.getByRole('button', { name: /Repository Assistant/i }))
    expect(screen.getByRole('button', { name: /Run analysis/i })).toBeDisabled()
  })
})
