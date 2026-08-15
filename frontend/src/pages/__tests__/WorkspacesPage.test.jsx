import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../context/ToastContext'
import WorkspacesPage from '../WorkspacesPage'
import * as workspaceService from '../../services/workspaceService'
import * as repositoryService from '../../services/repositoryService'

vi.mock('../../services/workspaceService')
vi.mock('../../services/repositoryService')

const navigateMock = vi.fn()
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual('react-router-dom')
  return { ...actual, useNavigate: () => navigateMock }
})

function renderPage() {
  return render(
    <MemoryRouter>
      <ToastProvider>
        <WorkspacesPage />
      </ToastProvider>
    </MemoryRouter>,
  )
}

const OWNER_WS = {
  id: 'WS-1', name: 'Backend team', description: 'Shared analysis workspace', repository_id: 'REPO-1',
  owner_user_id: 'USR-1', my_role: 'owner', member_count: 3, created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-02T00:00:00Z',
}
const VIEWER_WS = {
  id: 'WS-2', name: 'Read-only space', description: '', repository_id: null,
  owner_user_id: 'USR-9', my_role: 'viewer', member_count: 1, created_at: '2026-01-01T00:00:00Z',
  updated_at: '2026-01-01T00:00:00Z',
}

beforeEach(() => {
  vi.resetAllMocks()
  navigateMock.mockClear()
  repositoryService.listRepositories.mockResolvedValue([{ id: 'REPO-1', owner: 'octocat', name: 'Hello-World' }])
})

describe('WorkspacesPage', () => {
  it('shows a loading state, then an empty state when there are no workspaces', async () => {
    workspaceService.listWorkspaces.mockResolvedValue([])
    renderPage()
    expect(screen.getByText(/Loading workspaces/i)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('No workspaces yet')).toBeInTheDocument())
  })

  it('shows an error state with retry on load failure', async () => {
    workspaceService.listWorkspaces.mockRejectedValueOnce({ message: 'Network error' })
    renderPage()
    await waitFor(() => expect(screen.getByText('Network error')).toBeInTheDocument())

    workspaceService.listWorkspaces.mockResolvedValue([OWNER_WS])
    fireEvent.click(screen.getByText(/Retry/i))
    await waitFor(() => expect(screen.getByText('Backend team')).toBeInTheDocument())
  })

  it('lists workspaces with role badges and member counts', async () => {
    workspaceService.listWorkspaces.mockResolvedValue([OWNER_WS, VIEWER_WS])
    renderPage()
    await waitFor(() => expect(screen.getByText('Backend team')).toBeInTheDocument())
    expect(screen.getByText('owner')).toBeInTheDocument()
    expect(screen.getByText('viewer')).toBeInTheDocument()
    expect(screen.getByText('3 members')).toBeInTheDocument()
  })

  it('creates a workspace and adds it to the list', async () => {
    workspaceService.listWorkspaces.mockResolvedValue([])
    workspaceService.createWorkspace.mockResolvedValue({ ...OWNER_WS, id: 'WS-3', name: 'New space' })
    renderPage()
    await waitFor(() => expect(screen.getByText('No workspaces yet')).toBeInTheDocument())

    fireEvent.change(screen.getByLabelText('Workspace name'), { target: { value: 'New space' } })
    fireEvent.click(screen.getByRole('button', { name: /Create workspace/i }))

    await waitFor(() => expect(workspaceService.createWorkspace).toHaveBeenCalledWith(
      expect.objectContaining({ name: 'New space' }),
    ))
    expect(await screen.findByText('New space')).toBeInTheDocument()
  })

  it('only shows rename/delete controls to owners and admins, not viewers', async () => {
    workspaceService.listWorkspaces.mockResolvedValue([OWNER_WS, VIEWER_WS])
    renderPage()
    await waitFor(() => expect(screen.getByText('Backend team')).toBeInTheDocument())

    expect(screen.getByLabelText('Rename workspace Backend team')).toBeInTheDocument()
    expect(screen.getByLabelText('Delete workspace Backend team')).toBeInTheDocument()
    expect(screen.queryByLabelText('Rename workspace Read-only space')).not.toBeInTheDocument()
    expect(screen.queryByLabelText('Delete workspace Read-only space')).not.toBeInTheDocument()
  })

  it('renames a workspace inline', async () => {
    workspaceService.listWorkspaces.mockResolvedValue([OWNER_WS])
    workspaceService.updateWorkspace.mockResolvedValue({ ...OWNER_WS, name: 'Renamed team' })
    renderPage()
    await waitFor(() => expect(screen.getByText('Backend team')).toBeInTheDocument())

    fireEvent.click(screen.getByLabelText('Rename workspace Backend team'))
    const input = screen.getByLabelText('Rename Backend team')
    fireEvent.change(input, { target: { value: 'Renamed team' } })
    fireEvent.keyDown(input, { key: 'Enter' })

    await waitFor(() => expect(workspaceService.updateWorkspace).toHaveBeenCalledWith('WS-1', { name: 'Renamed team' }))
    expect(await screen.findByText('Renamed team')).toBeInTheDocument()
  })

  it('deletes a workspace after confirmation', async () => {
    vi.spyOn(window, 'confirm').mockReturnValue(true)
    workspaceService.listWorkspaces.mockResolvedValue([OWNER_WS])
    workspaceService.deleteWorkspace.mockResolvedValue(undefined)
    renderPage()
    await waitFor(() => expect(screen.getByText('Backend team')).toBeInTheDocument())

    fireEvent.click(screen.getByLabelText('Delete workspace Backend team'))
    await waitFor(() => expect(workspaceService.deleteWorkspace).toHaveBeenCalledWith('WS-1'))
    await waitFor(() => expect(screen.queryByText('Backend team')).not.toBeInTheDocument())
  })

  it('navigates to the workspace detail page when "Open" is clicked', async () => {
    workspaceService.listWorkspaces.mockResolvedValue([OWNER_WS])
    renderPage()
    await waitFor(() => expect(screen.getByText('Backend team')).toBeInTheDocument())
    fireEvent.click(screen.getByText('Open'))
    expect(navigateMock).toHaveBeenCalledWith('/workspaces/WS-1')
  })
})
