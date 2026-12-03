import { render, screen, waitFor } from '@testing-library/react'
import { MemoryRouter } from 'react-router-dom'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import DashboardPage from '../DashboardPage'
import * as dashboardService from '../../services/dashboardService'
import * as analyticsService from '../../services/analyticsService'
import * as logsService from '../../services/logsService'

vi.mock('../../services/dashboardService')
vi.mock('../../services/analyticsService')
vi.mock('../../services/logsService')

const BASE_STATS = {
  total_logs: 100, critical: 3, warnings: 5, errors: 8, incidents: 4, resolved: 2,
  pending: 2, ai_confidence: 91, system_health: 87, crash_probability: 12,
}

const EMPTY_INFRA = {
  overall_health: 'no_connections', total_connections: 0, connected_sources: 0,
  unavailable_sources: 0, active_incidents: 0, last_synchronized_at: null,
  recent_critical_events: [], recent_deployments: [],
}

function mockCommonServices({ infra = EMPTY_INFRA, stats = BASE_STATS } = {}) {
  dashboardService.getStats.mockResolvedValue(stats)
  dashboardService.getHourlyTrend.mockResolvedValue([])
  dashboardService.getWeeklyTrend.mockResolvedValue([])
  dashboardService.getMonthlyTrend.mockResolvedValue([])
  dashboardService.getInfrastructureSummary.mockResolvedValue(infra)
  analyticsService.getTopRootCauses.mockResolvedValue([])
  analyticsService.getMostFailingServices.mockResolvedValue([])
  analyticsService.getIncidentGrowth.mockResolvedValue([])
  analyticsService.getRecoveryTime.mockResolvedValue([])
  logsService.searchLogs.mockResolvedValue([])
}

function renderPage() {
  return render(
    <MemoryRouter>
      <DashboardPage />
    </MemoryRouter>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('DashboardPage — core stats', () => {
  it('shows a loading state, then the core stat cards from real backend data', async () => {
    mockCommonServices()
    renderPage()
    expect(screen.getByText(/Loading dashboard/i)).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('Total logs')).toBeInTheDocument())
    expect(screen.getByText('Critical errors')).toBeInTheDocument()
    expect(dashboardService.getStats).toHaveBeenCalledTimes(1)
  })

  it('shows an error state with retry when stats fail to load', async () => {
    dashboardService.getStats.mockRejectedValueOnce({ message: 'Network error' })
    mockCommonServices()
    renderPage()
    await waitFor(() => expect(screen.getByText('Network error')).toBeInTheDocument())
  })
})

describe('DashboardPage — Infrastructure section (Phase 6)', () => {
  it('fetches the infrastructure summary from the real dashboard endpoint', async () => {
    mockCommonServices()
    renderPage()
    await waitFor(() => expect(dashboardService.getInfrastructureSummary).toHaveBeenCalledTimes(1))
  })

  it('shows an empty state when no infrastructure connections are configured', async () => {
    mockCommonServices({ infra: EMPTY_INFRA })
    renderPage()
    await waitFor(() =>
      expect(screen.getByText('No infrastructure connections yet')).toBeInTheDocument(),
    )
  })

  it('renders an error state for the infrastructure section with retry, independent of the rest of the dashboard', async () => {
    mockCommonServices()
    dashboardService.getInfrastructureSummary.mockReset()
    dashboardService.getInfrastructureSummary.mockRejectedValueOnce({ message: 'Infra fetch failed' })
    renderPage()
    // The rest of the dashboard still renders even though infra failed.
    await waitFor(() => expect(screen.getByText('Total logs')).toBeInTheDocument())
    expect(screen.getByText('Infra fetch failed')).toBeInTheDocument()
  })

  it('renders a degraded health state with connected/unavailable counts and last sync time', async () => {
    mockCommonServices({
      infra: {
        overall_health: 'degraded', total_connections: 3, connected_sources: 2, unavailable_sources: 1,
        active_incidents: 1, last_synchronized_at: '2026-08-09T12:00:00Z',
        recent_critical_events: [], recent_deployments: [],
      },
    })
    renderPage()
    await waitFor(() => expect(screen.getByText('degraded')).toBeInTheDocument())
    expect(screen.getByText('Connected')).toBeInTheDocument()
    expect(screen.getByText('Unavailable')).toBeInTheDocument()
    expect(screen.queryByText(/never/i)).not.toBeInTheDocument()
  })

  it('shows "never" when the infrastructure has not synchronized yet', async () => {
    mockCommonServices({
      infra: {
        overall_health: 'healthy', total_connections: 1, connected_sources: 1, unavailable_sources: 0,
        active_incidents: 0, last_synchronized_at: null,
        recent_critical_events: [], recent_deployments: [],
      },
    })
    renderPage()
    await waitFor(() => expect(screen.getByText(/never/i)).toBeInTheDocument())
  })

  it('renders recent critical infrastructure events with source and severity, from real event data', async () => {
    mockCommonServices({
      infra: {
        overall_health: 'unavailable', total_connections: 1, connected_sources: 0, unavailable_sources: 1,
        active_incidents: 2, last_synchronized_at: '2026-08-09T10:00:00Z',
        recent_critical_events: [
          {
            id: 'IEV-1', source: 'docker', event_type: 'container_restart', severity: 'critical',
            resource: 'api-1', connection_id: 'CONN-1', message: 'api-1 has restarted 6 times.',
            occurred_at: '2026-08-09T09:55:00Z',
          },
        ],
        recent_deployments: [],
      },
    })
    renderPage()
    await waitFor(() => expect(screen.getByText('api-1 has restarted 6 times.')).toBeInTheDocument())
    expect(screen.getByText(/docker/)).toBeInTheDocument()
  })

  it('shows a message when there are connections but no recent critical events', async () => {
    mockCommonServices({
      infra: {
        overall_health: 'healthy', total_connections: 2, connected_sources: 2, unavailable_sources: 0,
        active_incidents: 0, last_synchronized_at: '2026-08-09T10:00:00Z',
        recent_critical_events: [], recent_deployments: [],
      },
    })
    renderPage()
    await waitFor(() =>
      expect(screen.getByText('No critical infrastructure events recorded.')).toBeInTheDocument(),
    )
  })

  it('links to the full Infrastructure page', async () => {
    mockCommonServices({
      infra: {
        overall_health: 'healthy', total_connections: 1, connected_sources: 1, unavailable_sources: 0,
        active_incidents: 0, last_synchronized_at: '2026-08-09T10:00:00Z',
        recent_critical_events: [], recent_deployments: [],
      },
    })
    renderPage()
    await waitFor(() => expect(screen.getByText(/View details/i)).toBeInTheDocument())
  })
})

// ---- axe audit of the POPULATED state (markup-level; colour contrast is not computable in jsdom) ----
async function axeViolations(container) {
  const axe = (await import('axe-core')).default
  const r = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(' | ')})`)
}

describe('DashboardPage - populated accessibility', () => {
  it('populated state has no axe violations', async () => {
    mockCommonServices()
    const { container } = renderPage()
    await waitFor(() => expect(screen.getByText('Total logs')).toBeInTheDocument())
    expect(await axeViolations(container)).toEqual([])
  })
})
