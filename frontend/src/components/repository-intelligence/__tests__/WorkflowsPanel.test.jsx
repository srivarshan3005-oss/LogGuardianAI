import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import WorkflowsPanel from '../WorkflowsPanel'
import * as repositoryService from '../../../services/repositoryService'

vi.mock('../../../services/repositoryService')

function renderPanel(props = {}) {
  return render(
    <ToastProvider>
      <WorkflowsPanel repoId="REPO-1" {...props} />
    </ToastProvider>,
  )
}

const DASHBOARD = {
  total_workflows: 2, active_workflows: 1, inactive_workflows: 1, running_runs: 1, failed_runs_24h: 1,
  success_rate_pct: 66.7,
  recent_runs: [
    { id: 'WFRUN-1', workflow_id: 'WF-1', repository_id: 'REPO-1', trigger_type: 'manual', trigger_context: {}, status: 'completed', error: null, cancel_requested: false, started_at: 't', completed_at: 't', created_at: '2026-01-01T00:00:00Z' },
  ],
  failed_workflows: [
    { id: 'WFRUN-2', workflow_id: 'WF-1', repository_id: 'REPO-1', trigger_type: 'scheduled', trigger_context: {}, status: 'failed', error: 'source_search step requires config.query', cancel_requested: false, started_at: 't', completed_at: 't', created_at: '2026-01-02T00:00:00Z' },
  ],
  running_workflows: [
    { id: 'WFRUN-3', workflow_id: 'WF-2', repository_id: 'REPO-1', trigger_type: 'commit', trigger_context: {}, status: 'running', error: null, cancel_requested: false, started_at: 't', completed_at: null, created_at: '2026-01-03T00:00:00Z' },
  ],
}

const WORKFLOW = {
  id: 'WF-1', repository_id: 'REPO-1', name: 'Nightly health check', description: 'Checks health',
  is_active: true, trigger_type: 'manual', trigger_config: {},
  steps: [{ id: 'health', type: 'repository_health', name: '', config: {}, condition: null, on_failure: 'stop', max_attempts: 1, retry_delay_seconds: 0 }],
  schedule_enabled: false, schedule_next_run_at: null, schedule_last_run_at: null, schedule_last_run_status: null,
  last_triggered_at: null, created_at: '2026-01-01T00:00:00Z', updated_at: '2026-01-01T00:00:00Z',
}

const STEP_TYPES = { step_types: ['repository_health', 'source_search', 'notification'], trigger_types: ['manual', 'scheduled', 'repository_sync'] }

beforeEach(() => {
  vi.resetAllMocks()
  repositoryService.getWorkflowDashboard.mockResolvedValue(DASHBOARD)
  repositoryService.getWorkflowNotifications.mockResolvedValue([])
  repositoryService.listWorkflows.mockResolvedValue([WORKFLOW])
  repositoryService.listWorkflowStepTypes.mockResolvedValue(STEP_TYPES)
  repositoryService.listWorkflowRuns.mockResolvedValue([])
})

describe('WorkflowsPanel', () => {
  // --- Dashboard tab -----------------------------------------------------------

  it('loads the dashboard on mount and renders stats + timeline', async () => {
    renderPanel()
    await waitFor(() => expect(repositoryService.getWorkflowDashboard).toHaveBeenCalledWith('REPO-1'))
    expect(await screen.findByText('66.7%')).toBeInTheDocument()
    expect(screen.getByText('Currently running')).toBeInTheDocument()
    expect(screen.getByText('Failed in the last 24h')).toBeInTheDocument()
    expect(screen.getByText('source_search step requires config.query')).toBeInTheDocument()
  })

  it('shows an empty state when there are no workflows yet', async () => {
    repositoryService.getWorkflowDashboard.mockResolvedValue({ ...DASHBOARD, total_workflows: 0 })
    renderPanel()
    expect(await screen.findByText(/No workflows yet/i)).toBeInTheDocument()
  })

  // --- Workflows tab: list + actions --------------------------------------------

  it('lists workflows and shows trigger + step count', async () => {
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    expect(await screen.findByText('Nightly health check')).toBeInTheDocument()
    expect(screen.getByText(/Manual · 1 step/)).toBeInTheDocument()
    expect(screen.getByText('active')).toBeInTheDocument()
  })

  it('runs a workflow manually', async () => {
    repositoryService.runWorkflow.mockResolvedValue({ id: 'WFRUN-9', status: 'pending' })
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')

    fireEvent.click(screen.getByTitle('Run now'))
    await waitFor(() => expect(repositoryService.runWorkflow).toHaveBeenCalledWith('WF-1'))
  })

  it('disables and re-enables a workflow', async () => {
    repositoryService.disableWorkflow.mockResolvedValue({ ...WORKFLOW, is_active: false })
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')

    fireEvent.click(screen.getByTitle('Disable'))
    await waitFor(() => expect(repositoryService.disableWorkflow).toHaveBeenCalledWith('WF-1'))
    expect(await screen.findByText('inactive')).toBeInTheDocument()
  })

  it('duplicates a workflow', async () => {
    repositoryService.duplicateWorkflow.mockResolvedValue({ ...WORKFLOW, id: 'WF-2', name: 'Nightly health check (copy)', is_active: false })
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')

    fireEvent.click(screen.getByTitle('Duplicate'))
    await waitFor(() => expect(repositoryService.duplicateWorkflow).toHaveBeenCalledWith('WF-1'))
    await waitFor(() => expect(screen.getByText('Nightly health check (copy)')).toBeInTheDocument())
  })

  it('deletes a workflow', async () => {
    repositoryService.deleteWorkflow.mockResolvedValue()
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')

    fireEvent.click(screen.getByTitle('Delete'))
    await waitFor(() => expect(repositoryService.deleteWorkflow).toHaveBeenCalledWith('WF-1'))
    await waitFor(() => expect(screen.queryByText('Nightly health check')).not.toBeInTheDocument())
  })

  it('expands a workflow row to show run history', async () => {
    repositoryService.listWorkflowRuns.mockResolvedValue([
      { id: 'WFRUN-1', workflow_id: 'WF-1', repository_id: 'REPO-1', trigger_type: 'manual', trigger_context: {}, status: 'completed', error: null, cancel_requested: false, started_at: 't', completed_at: 't', created_at: '2026-01-01T00:00:00Z' },
    ])
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')

    fireEvent.click(screen.getByText('Nightly health check'))
    await waitFor(() => expect(repositoryService.listWorkflowRuns).toHaveBeenCalledWith('WF-1'))
    expect(await screen.findByText('Manual')).toBeInTheDocument()
  })

  it('cancels a still-running run from the run history', async () => {
    repositoryService.listWorkflowRuns.mockResolvedValue([
      { id: 'WFRUN-9', workflow_id: 'WF-1', repository_id: 'REPO-1', trigger_type: 'manual', trigger_context: {}, status: 'running', error: null, cancel_requested: false, started_at: 't', completed_at: null, created_at: '2026-01-01T00:00:00Z' },
    ])
    repositoryService.getWorkflowRun.mockResolvedValue({
      id: 'WFRUN-9', workflow_id: 'WF-1', repository_id: 'REPO-1', trigger_type: 'manual', trigger_context: {},
      status: 'running', error: null, cancel_requested: false, started_at: 't', completed_at: null, created_at: 't',
      steps: [],
    })
    repositoryService.cancelWorkflowRun.mockResolvedValue({ id: 'WFRUN-9', status: 'running', cancel_requested: true })

    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')
    fireEvent.click(screen.getByText('Nightly health check'))
    await screen.findByText('Manual')
    fireEvent.click(screen.getByText('Manual'))
    await screen.findByText('Cancel run')

    fireEvent.click(screen.getByText('Cancel run'))
    await waitFor(() => expect(repositoryService.cancelWorkflowRun).toHaveBeenCalledWith('WF-1', 'WFRUN-9'))
  })

  // --- Editor --------------------------------------------------------------------

  it('creates a new workflow with a step through the editor', async () => {
    repositoryService.createWorkflow.mockResolvedValue({ ...WORKFLOW, id: 'WF-NEW', name: 'New flow' })
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')

    fireEvent.click(screen.getByText('New workflow'))
    fireEvent.change(screen.getByPlaceholderText('e.g. Nightly health check'), { target: { value: 'New flow' } })

    const typeSelect = screen.getByDisplayValue('Select step type...')
    fireEvent.change(typeSelect, { target: { value: 'repository_health' } })

    fireEvent.click(screen.getByText('Create workflow'))
    await waitFor(() => expect(repositoryService.createWorkflow).toHaveBeenCalled())
    const payload = repositoryService.createWorkflow.mock.calls[0][0]
    expect(payload.name).toBe('New flow')
    expect(payload.repository_id).toBe('REPO-1')
    expect(payload.steps[0].type).toBe('repository_health')
  })

  it('rejects saving a workflow with no name', async () => {
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')
    fireEvent.click(screen.getByText('New workflow'))

    fireEvent.click(screen.getByText('Create workflow'))
    expect(repositoryService.createWorkflow).not.toHaveBeenCalled()
  })

  it('edits an existing workflow', async () => {
    repositoryService.updateWorkflow.mockResolvedValue({ ...WORKFLOW, name: 'Renamed flow' })
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')

    fireEvent.click(screen.getByTitle('Edit'))
    const nameInput = await screen.findByDisplayValue('Nightly health check')
    fireEvent.change(nameInput, { target: { value: 'Renamed flow' } })
    fireEvent.click(screen.getByText('Save changes'))

    await waitFor(() => expect(repositoryService.updateWorkflow).toHaveBeenCalledWith('WF-1', expect.objectContaining({ name: 'Renamed flow' })))
    expect(await screen.findByText('Renamed flow')).toBeInTheDocument()
  })

  it('rejects invalid JSON in a step config', async () => {
    renderPanel()
    fireEvent.click(screen.getByText('Workflows'))
    await screen.findByText('Nightly health check')
    fireEvent.click(screen.getByText('New workflow'))

    fireEvent.change(screen.getByPlaceholderText('e.g. Nightly health check'), { target: { value: 'Bad flow' } })
    fireEvent.change(screen.getByDisplayValue('Select step type...'), { target: { value: 'source_search' } })
    fireEvent.change(screen.getByPlaceholderText('Step config JSON, e.g. {"query": "TODO"}'), { target: { value: '{not json' } })

    fireEvent.click(screen.getByText('Create workflow'))
    expect(repositoryService.createWorkflow).not.toHaveBeenCalled()
  })
})
