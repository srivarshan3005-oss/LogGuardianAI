import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../context/ToastContext'
import InfrastructurePage from '../InfrastructurePage'
import * as infra from '../../services/infrastructureService'

vi.mock('../../services/infrastructureService')

let mockRole = 'admin'
vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => ({ role: mockRole, user: { id: 'USR-1', username: 'alice' } }),
}))

function renderPage() {
  return render(
    <MemoryRouter>
      <ToastProvider>
        <InfrastructurePage />
      </ToastProvider>
    </MemoryRouter>,
  )
}

const EMPTY_OVERVIEW = {
  connected_sources: 0, unavailable_sources: 0, total_connections: 0, active_incidents: 0,
  docker: { status: 'unavailable', connections: [] },
  kubernetes: { status: 'unavailable', connections: [] },
  cicd: { status: 'unavailable', connections: [] },
  recent_events: [], recent_failures: [], recent_deployments: [],
}

beforeEach(() => {
  vi.resetAllMocks()
  mockRole = 'admin'
})

describe('InfrastructurePage — Overview tab', () => {
  it('shows a loading state, then an empty state with no connections configured', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    renderPage()
    expect(screen.getByText(/Loading infrastructure overview/i)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('No infrastructure connections yet')).toBeInTheDocument())
  })

  it('shows an error state with retry on load failure', async () => {
    infra.getOverview.mockRejectedValueOnce({ message: 'Network error' })
    renderPage()
    await waitFor(() => expect(screen.getByText('Network error')).toBeInTheDocument())

    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    fireEvent.click(screen.getByText(/Retry/i))
    await waitFor(() => expect(screen.getByText('No infrastructure connections yet')).toBeInTheDocument())
  })

  it('renders connected/unavailable counts and recent failures', async () => {
    infra.getOverview.mockResolvedValue({
      ...EMPTY_OVERVIEW,
      connected_sources: 2, unavailable_sources: 1, total_connections: 3, active_incidents: 4,
      recent_failures: [{
        id: 'IEV-1', source: 'docker', event_type: 'container_restart', severity: 'critical',
        message: 'api-1 crashed', resource: 'api-1', occurred_at: '2026-01-01T00:00:00Z',
      }],
    })
    renderPage()
    await waitFor(() => expect(screen.getByText('2')).toBeInTheDocument())
    expect(screen.getByText('api-1 crashed')).toBeInTheDocument()
    expect(screen.getByText('critical')).toBeInTheDocument()
  })

  it('shows degraded/unavailable source summaries without fabricating data', async () => {
    infra.getOverview.mockResolvedValue({
      ...EMPTY_OVERVIEW,
      total_connections: 1,
      docker: { status: 'unavailable', connections: [{ status: 'unavailable', containers: [] }], risks: [] },
    })
    renderPage()
    await waitFor(() => expect(screen.getAllByText('unavailable').length).toBeGreaterThan(0))
  })
})

describe('InfrastructurePage — Docker tab', () => {
  it('shows an empty state when no docker connections exist', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getDockerHealth.mockResolvedValue({ status: 'unavailable', connections: [] })
    renderPage()
    await waitFor(() => screen.getByText('No infrastructure connections yet'))
    fireEvent.click(screen.getByRole('button', { name: 'Docker' }))
    await waitFor(() => expect(screen.getByText('No Docker connections')).toBeInTheDocument())
  })

  it('renders a healthy container table', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getDockerHealth.mockResolvedValue({
      status: 'connected',
      connections: [{ connection_id: 'INF-1', status: 'connected' }],
      containers: [{ id: 'abc123', name: 'web-1', status: 'running', health: 'healthy', restart_count: 1,
                     cpu_percent: 12.3, memory_percent: 40.1 }],
      risks: [],
    })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Docker' }))
    await waitFor(() => expect(screen.getByText('web-1')).toBeInTheDocument())
    expect(screen.getByText('12.3')).toBeInTheDocument()
  })

  it('shows risk detail when restart loops are detected', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getDockerHealth.mockResolvedValue({
      status: 'connected',
      connections: [{ connection_id: 'INF-1', status: 'connected' }],
      containers: [{ id: 'abc', name: 'flaky', status: 'restarting', health: null, restart_count: 9 }],
      risks: [{ type: 'restart_loop', severity: 'critical', resource: 'flaky', detail: 'flaky has restarted 9 times.' }],
    })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Docker' }))
    await waitFor(() => expect(screen.getByText('flaky has restarted 9 times.')).toBeInTheDocument())
  })
})

describe('InfrastructurePage — Kubernetes tab (unavailable-service handling)', () => {
  it('shows unavailable state gracefully rather than crashing the dashboard', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getKubernetesHealth.mockResolvedValue({ status: 'unavailable', connections: [], namespaces: [], pods: [] })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Kubernetes' }))
    await waitFor(() => expect(screen.getByText('No Kubernetes connections')).toBeInTheDocument())
  })

  it('renders pod table when connected', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getKubernetesHealth.mockResolvedValue({
      status: 'connected',
      connections: [{ connection_id: 'INF-2', status: 'connected' }],
      pods: [{ name: 'web-abc123', namespace: 'default', phase: 'Running', ready: true, restart_count: 0 }],
      risks: [],
    })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Kubernetes' }))
    await waitFor(() => expect(screen.getByText('web-abc123')).toBeInTheDocument())
  })
})

describe('InfrastructurePage — CI/CD tab', () => {
  it('shows an empty state with no CI/CD connections', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getCicdHealth.mockResolvedValue({ status: 'unavailable', connections: [], runs: [] })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'CI/CD' }))
    await waitFor(() => expect(screen.getByText('No CI/CD connections')).toBeInTheDocument())
  })

  it('renders pipeline runs when connected', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getCicdHealth.mockResolvedValue({
      status: 'connected',
      connections: [{ connection_id: 'INF-3', status: 'connected', connection_type: 'github_actions' }],
      runs: [{ id: 1, name: 'CI', status: 'completed', conclusion: 'failure', branch: 'main', commit_sha: 'abc123456789' }],
    })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'CI/CD' }))
    await waitFor(() => expect(screen.getByText('failure')).toBeInTheDocument())
  })
})

describe('InfrastructurePage — Events tab', () => {
  it('shows an empty state with no events', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.listEvents.mockResolvedValue({ items: [], total: 0 })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Events' }))
    await waitFor(() => expect(screen.getByText('No infrastructure events')).toBeInTheDocument())
  })

  it('lists events and supports severity filtering', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.listEvents.mockResolvedValue({
      items: [{ id: 'IEV-9', source: 'kubernetes', event_type: 'pod_restart', severity: 'warning',
                occurred_at: '2026-01-01T00:00:00Z', resource: 'web-abc' }],
      total: 1,
    })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Events' }))
    await waitFor(() => expect(screen.getByText('1 total event(s)')).toBeInTheDocument())

    infra.listEvents.mockResolvedValue({ items: [], total: 0 })
    fireEvent.change(screen.getByDisplayValue('All severities'), { target: { value: 'critical' } })
    await waitFor(() => expect(infra.listEvents).toHaveBeenLastCalledWith(expect.objectContaining({ severity: 'critical' })))
  })
})

describe('InfrastructurePage — Timeline tab', () => {
  it('shows an empty state with no deployments', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getDeploymentTimeline.mockResolvedValue([])
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Timeline' }))
    await waitFor(() => expect(screen.getByText('No deployments recorded')).toBeInTheDocument())
  })

  it('loads correlation evidence when a deployment is selected', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.getDeploymentTimeline.mockResolvedValue([
      { id: 'IEV-dep-1', source: 'github_actions', severity: 'info', message: 'deploy v1', occurred_at: '2026-01-01T00:00:00Z', correlated_events: [] },
    ])
    infra.getDeploymentCorrelation.mockResolvedValue({
      found: true, evidence: ['Deployment is linked to commit abc123456789.'], risky_modules: [],
    })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Timeline' }))
    await waitFor(() => expect(screen.getByText('deploy v1')).toBeInTheDocument())
    fireEvent.click(screen.getByText('deploy v1'))
    await waitFor(() => expect(screen.getByText('Deployment is linked to commit abc123456789.')).toBeInTheDocument())
  })
})

describe('InfrastructurePage — Connections tab & permission gating', () => {
  it('admin sees the create-connection form and can create a connection', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.listConnections.mockResolvedValue([])
    infra.createConnection.mockResolvedValue({
      id: 'INF-1', name: 'prod docker', connection_type: 'docker', status: 'unavailable',
      status_detail: 'Not yet tested.', enabled: true, secret_configured: false,
    })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Connections' }))
    await waitFor(() => expect(screen.getByText('Add connection')).toBeInTheDocument())

    fireEvent.change(screen.getByPlaceholderText('Connection name'), { target: { value: 'prod docker' } })
    fireEvent.click(screen.getByRole('button', { name: /Create connection/i }))
    await waitFor(() => expect(infra.createConnection).toHaveBeenCalled())
  })

  it('non-admin does not see the create form or mutating actions', async () => {
    mockRole = 'user'
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.listConnections.mockResolvedValue([
      { id: 'INF-1', name: 'prod docker', connection_type: 'docker', status: 'connected',
        status_detail: 'Connected.', enabled: true, secret_configured: true },
    ])
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Connections' }))
    await waitFor(() => expect(screen.getByText('prod docker')).toBeInTheDocument())
    expect(screen.queryByText('Add connection')).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Test/i })).not.toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Delete/i })).not.toBeInTheDocument()
  })

  it('never renders a plaintext secret, only secret_configured', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.listConnections.mockResolvedValue([
      { id: 'INF-1', name: 'k8s prod', connection_type: 'kubernetes', status: 'connected',
        status_detail: 'Connected.', enabled: true, secret_configured: true },
    ])
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Connections' }))
    await waitFor(() => expect(screen.getByText('k8s prod')).toBeInTheDocument())
    expect(screen.getByText('secret configured')).toBeInTheDocument()
  })

  it('admin can test a connection and see the unavailable result', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.listConnections.mockResolvedValue([
      { id: 'INF-1', name: 'unreachable docker', connection_type: 'docker', status: 'unavailable',
        status_detail: 'Not yet tested.', enabled: true, secret_configured: false },
    ])
    infra.testConnection.mockResolvedValue({ connection_id: 'INF-1', status: 'unavailable', detail: 'Could not reach Docker.' })
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Connections' }))
    await waitFor(() => expect(screen.getByText('unreachable docker')).toBeInTheDocument())
    fireEvent.click(screen.getByRole('button', { name: /^Test$/i }))
    await waitFor(() => expect(infra.testConnection).toHaveBeenCalledWith('INF-1'))
  })

  it('shows an empty state with no connections configured', async () => {
    infra.getOverview.mockResolvedValue(EMPTY_OVERVIEW)
    infra.listConnections.mockResolvedValue([])
    renderPage()
    fireEvent.click(screen.getByRole('button', { name: 'Connections' }))
    await waitFor(() => expect(screen.getByText('No connections yet')).toBeInTheDocument())
  })
})

// ---- axe audit of the POPULATED state (markup-level; colour contrast is not computable in jsdom) ----
async function axeViolations(container) {
  const axe = (await import('axe-core')).default
  const r = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(' | ')})`)
}

describe('InfrastructurePage - populated accessibility', () => {
  it('overview with counts and recent failures has no axe violations', async () => {
    infra.getOverview.mockResolvedValue({ ...EMPTY_OVERVIEW, connected_sources: 2, unavailable_sources: 1, total_connections: 3, active_incidents: 4,
      recent_failures: [{ id: 'f1', connection_name: 'prod-docker', severity: 'critical', message: 'OOM kill', occurred_at: '2026-01-01T00:00:00Z', source: 'docker' }] })
    const { container } = renderPage()
    await waitFor(() => expect(screen.queryByText(/Loading infrastructure overview/i)).not.toBeInTheDocument())
    expect(await axeViolations(container)).toEqual([])
  })
})
