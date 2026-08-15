import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import MultiAgentPanel from '../MultiAgentPanel'
import * as repositoryService from '../../../services/repositoryService'

vi.mock('../../../services/repositoryService')

function renderPanel(props = {}) {
  const utils = render(
    <ToastProvider>
      <MultiAgentPanel repoId="REPO-1" {...props} />
    </ToastProvider>
  )
  return { ...utils }
}

const DASHBOARD = {
  repository_id: 'REPO-1',
  active_agents: ['repository', 'code_analysis', 'security', 'performance', 'incident'],
  total_runs: 2,
  task_status: [
    { agent_name: 'repository', completed: 2, failed: 0, average_confidence: 70 },
    { agent_name: 'security', completed: 1, failed: 0, average_confidence: 60 },
  ],
  execution_timeline: [
    {
      id: 'ARUN-1', request_text: 'is this repo secure?', status: 'completed',
      agents_used: ['security'], confidence: 60, created_at: '2026-01-01T00:00:00Z', completed_at: '2026-01-01T00:00:01Z',
    },
    {
      id: 'ARUN-2', request_text: 'what does this do?', status: 'completed',
      agents_used: ['repository'], confidence: 70, created_at: '2026-01-02T00:00:00Z', completed_at: '2026-01-02T00:00:01Z',
    },
  ],
  recent_runs: [],
}

beforeEach(() => {
  vi.resetAllMocks()
  repositoryService.listAgentSessions.mockResolvedValue([])
  repositoryService.getAgentDashboard.mockResolvedValue(DASHBOARD)
})

describe('MultiAgentPanel', () => {
  // --- Ask tab -----------------------------------------------------------------

  it('loads the session list on mount and shows the empty prompt', async () => {
    renderPanel()
    await waitFor(() => expect(repositoryService.listAgentSessions).toHaveBeenCalledWith('REPO-1'))
    expect(await screen.findByText(/No sessions yet/i)).toBeInTheDocument()
    expect(screen.getByText(/Planner Agent will route it/i)).toBeInTheDocument()
  })

  it('sends a message, auto-creates a session, and renders the merged coordinator reply', async () => {
    const session = { id: 'ASESS-1', repository_id: 'REPO-1', title: '', created_at: 't', updated_at: 't', message_count: 0 }
    repositoryService.createAgentSession.mockResolvedValue(session)
    repositoryService.postAgentSessionMessage.mockResolvedValue({
      ...session, title: 'is this repo secure?', message_count: 2,
      messages: [
        { id: 'AMSG-1', role: 'user', content: 'is this repo secure?', run_id: null, created_at: 't' },
        { id: 'AMSG-2', role: 'coordinator', content: '[Security] No findings.', run_id: 'ARUN-1', created_at: 't' },
      ],
    })

    renderPanel()
    await waitFor(() => expect(repositoryService.listAgentSessions).toHaveBeenCalled())

    const input = screen.getByPlaceholderText('Ask the multi-agent framework...')
    fireEvent.change(input, { target: { value: 'is this repo secure?' } })
    fireEvent.click(screen.getByRole('button', { name: /send/i }))

    await waitFor(() => expect(repositoryService.createAgentSession).toHaveBeenCalledWith('REPO-1'))
    expect(repositoryService.postAgentSessionMessage).toHaveBeenCalledWith(
      'REPO-1', 'ASESS-1', 'is this repo secure?', undefined, undefined,
    )

    expect(await screen.findByText('[Security] No findings.')).toBeInTheDocument()
    expect(screen.getByText('Show agent breakdown')).toBeInTheDocument()
  })

  it('force-routes a message to selected agents only', async () => {
    const session = { id: 'ASESS-1', repository_id: 'REPO-1', title: '', created_at: 't', updated_at: 't', message_count: 0 }
    repositoryService.createAgentSession.mockResolvedValue(session)
    repositoryService.postAgentSessionMessage.mockResolvedValue({
      ...session, message_count: 2,
      messages: [
        { id: 'AMSG-1', role: 'user', content: 'go', run_id: null, created_at: 't' },
        { id: 'AMSG-2', role: 'coordinator', content: 'incident answer', run_id: 'ARUN-1', created_at: 't' },
      ],
    })

    renderPanel()
    await waitFor(() => expect(repositoryService.listAgentSessions).toHaveBeenCalled())

    fireEvent.click(screen.getByText('Incident'))
    const input = screen.getByPlaceholderText('Ask the multi-agent framework...')
    fireEvent.change(input, { target: { value: 'go' } })
    fireEvent.click(screen.getByRole('button', { name: /send/i }))

    await waitFor(() =>
      expect(repositoryService.postAgentSessionMessage).toHaveBeenCalledWith(
        'REPO-1', 'ASESS-1', 'go', undefined, ['incident'],
      ),
    )
  })

  it('expands a coordinator reply into its per-agent breakdown', async () => {
    const session = { id: 'ASESS-1', repository_id: 'REPO-1', title: '', created_at: 't', updated_at: 't', message_count: 0 }
    repositoryService.createAgentSession.mockResolvedValue(session)
    repositoryService.postAgentSessionMessage.mockResolvedValue({
      ...session, message_count: 2,
      messages: [
        { id: 'AMSG-1', role: 'user', content: 'q', run_id: null, created_at: 't' },
        { id: 'AMSG-2', role: 'coordinator', content: 'merged answer', run_id: 'ARUN-1', created_at: 't' },
      ],
    })
    repositoryService.getAgentRun.mockResolvedValue({
      id: 'ARUN-1', repository_id: 'REPO-1', session_id: 'ASESS-1', request_text: 'q',
      plan: [], agents_used: ['security'], status: 'completed', answer: 'merged answer', confidence: 60,
      created_at: 't', completed_at: 't',
      tasks: [
        {
          id: 'ATASK-1', agent_name: 'security', subtask: 'Analyze security', sequence: 0, status: 'completed',
          reasoning_summary: 'Derived from security_findings.', output: {}, error: null, started_at: 't', completed_at: 't',
        },
      ],
    })

    renderPanel()
    await waitFor(() => expect(repositoryService.listAgentSessions).toHaveBeenCalled())

    const input = screen.getByPlaceholderText('Ask the multi-agent framework...')
    fireEvent.change(input, { target: { value: 'q' } })
    fireEvent.click(screen.getByRole('button', { name: /send/i }))
    await screen.findByText('merged answer')

    fireEvent.click(screen.getByText('Show agent breakdown'))
    await waitFor(() => expect(repositoryService.getAgentRun).toHaveBeenCalledWith('REPO-1', 'ARUN-1'))
    expect(await screen.findByText('Derived from security_findings.')).toBeInTheDocument()
  })

  it('deletes a session without opening it', async () => {
    repositoryService.listAgentSessions.mockResolvedValueOnce([
      { id: 'ASESS-1', repository_id: 'REPO-1', title: 'to delete', created_at: 't', updated_at: 't', message_count: 1 },
    ]).mockResolvedValueOnce([])
    repositoryService.deleteAgentSession.mockResolvedValue()

    renderPanel()
    const deleteIcon = (await screen.findByText('to delete')).parentElement.querySelector('svg')
    fireEvent.click(deleteIcon)

    await waitFor(() => expect(repositoryService.deleteAgentSession).toHaveBeenCalledWith('REPO-1', 'ASESS-1'))
    expect(repositoryService.getAgentSession).not.toHaveBeenCalled()
  })

  // --- Dashboard tab -------------------------------------------------------------

  it('switches to the dashboard tab and renders active agents, task status, and timeline', async () => {
    renderPanel()
    fireEvent.click(screen.getByText('Dashboard'))

    await waitFor(() => expect(repositoryService.getAgentDashboard).toHaveBeenCalledWith('REPO-1'))
    expect(await screen.findByText(/2 total runs/)).toBeInTheDocument()
    expect(screen.getByText('is this repo secure?')).toBeInTheDocument()
    expect(screen.getByText('what does this do?')).toBeInTheDocument()
    expect(screen.getByText(/2 completed/)).toBeInTheDocument()
  })

  it('shows an empty state when no agent runs exist yet', async () => {
    repositoryService.getAgentDashboard.mockResolvedValue({ ...DASHBOARD, total_runs: 0, execution_timeline: [] })
    renderPanel()
    fireEvent.click(screen.getByText('Dashboard'))
    expect(await screen.findByText(/No agent runs yet/i)).toBeInTheDocument()
  })
})
