import { render, screen, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach, afterEach } from 'vitest'
import SystemHealthPage from '../SystemHealthPage'
import * as systemHealthService from '../../services/systemHealthService'

vi.mock('../../services/systemHealthService')

const healthyPayload = {
  cpu_pct: 12.3,
  memory_pct: 45.6,
  memory_used_mb: 2048,
  memory_total_mb: 8192,
  disk_pct: 30.1,
  disk_used_gb: 45,
  disk_total_gb: 150,
  uptime_seconds: 3725, // 1h 2m 5s
  api_latency_ms: 42.5,
  db_latency_ms: 3.2,
  db_status: 'healthy',
  services: [
    { name: 'database', status: 'healthy', latency_ms: 3.2, detail: null },
    { name: 'ai-provider-claude', status: 'healthy', latency_ms: null, detail: 'API key configured' },
    { name: 'ai-provider-openai', status: 'not_configured', latency_ms: null, detail: 'No API key configured' },
    { name: 'ai-provider-heuristic', status: 'healthy', latency_ms: null, detail: 'Always available (no API key required)' },
    { name: 'workflow-scheduler', status: 'healthy', latency_ms: null, detail: 'Running (interval: 60s)' },
    { name: 'rate-limiter', status: 'healthy', latency_ms: null, detail: 'Enabled' },
  ],
}

beforeEach(() => {
  vi.resetAllMocks()
})

afterEach(() => {
  vi.restoreAllMocks()
})

describe('SystemHealthPage — loading and rendering', () => {
  it('shows a loading state while fetching health data', async () => {
    let resolveFn
    systemHealthService.getSystemHealth.mockReturnValue(new Promise((resolve) => { resolveFn = resolve }))
    render(<SystemHealthPage />)
    expect(screen.getByText('Loading system health...')).toBeInTheDocument()
    resolveFn(healthyPayload)
    await waitFor(() => expect(screen.queryByText('Loading system health...')).not.toBeInTheDocument())
  })

  it('renders real CPU, memory, and disk metrics from the API response', async () => {
    systemHealthService.getSystemHealth.mockResolvedValue(healthyPayload)
    render(<SystemHealthPage />)

    expect(await screen.findByText('12%')).toBeInTheDocument()
    expect(screen.getByText('46%')).toBeInTheDocument()
    expect(screen.getByText('30%')).toBeInTheDocument()
  })

  it('renders real database latency and status, not a fabricated value', async () => {
    systemHealthService.getSystemHealth.mockResolvedValue(healthyPayload)
    render(<SystemHealthPage />)

    expect((await screen.findAllByText('3ms')).length).toBeGreaterThan(0)
    expect(screen.getAllByText('healthy').length).toBeGreaterThan(0)
  })

  it('renders real process uptime formatted as a duration', async () => {
    systemHealthService.getSystemHealth.mockResolvedValue(healthyPayload)
    render(<SystemHealthPage />)

    expect(await screen.findByText('1h 2m')).toBeInTheDocument()
    expect(screen.getByText('Process uptime')).toBeInTheDocument()
  })

  it('renders the real service list with per-service status, never the old fake services', async () => {
    systemHealthService.getSystemHealth.mockResolvedValue(healthyPayload)
    render(<SystemHealthPage />)

    expect(await screen.findByText('database')).toBeInTheDocument()
    expect(screen.getByText('ai-provider-claude')).toBeInTheDocument()
    expect(screen.getByText('ai-provider-openai')).toBeInTheDocument()
    expect(screen.getByText('workflow-scheduler')).toBeInTheDocument()
    expect(screen.getByText('rate-limiter')).toBeInTheDocument()
    expect(screen.getByText('not_configured')).toBeInTheDocument()

    expect(screen.queryByText('payment-gateway')).not.toBeInTheDocument()
    expect(screen.queryByText('order-service')).not.toBeInTheDocument()
    expect(screen.queryByText('inventory-service')).not.toBeInTheDocument()
  })

  it('handles a null api_latency_ms (no traffic yet) without crashing', async () => {
    systemHealthService.getSystemHealth.mockResolvedValue({ ...healthyPayload, api_latency_ms: null })
    render(<SystemHealthPage />)

    expect(await screen.findByText('Recent API latency')).toBeInTheDocument()
    expect(screen.getAllByText('—').length).toBeGreaterThan(0)
  })
})

describe('SystemHealthPage — error state', () => {
  it('shows an error state when the API call fails', async () => {
    systemHealthService.getSystemHealth.mockRejectedValue({ message: 'network down' })
    render(<SystemHealthPage />)
    expect(await screen.findByText('network down')).toBeInTheDocument()
  })

  it('renders a degraded/unhealthy database status distinctly from healthy', async () => {
    systemHealthService.getSystemHealth.mockResolvedValue({
      ...healthyPayload,
      db_status: 'unhealthy',
      db_latency_ms: null,
      services: [
        { name: 'database', status: 'unhealthy', latency_ms: null, detail: 'RuntimeError' },
        ...healthyPayload.services.slice(1),
      ],
    })
    render(<SystemHealthPage />)

    expect(await screen.findAllByText('unhealthy')).not.toHaveLength(0)
  })
})

// ---- axe audit of the POPULATED state (markup-level; colour contrast is not computable in jsdom) ----
async function axeViolations(container) {
  const axe = (await import('axe-core')).default
  const r = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(' | ')})`)
}

describe('SystemHealthPage - populated accessibility', () => {
  it('populated state has no axe violations', async () => {
    systemHealthService.getSystemHealth.mockResolvedValue(healthyPayload)
    const { container } = render(<SystemHealthPage />)
    await screen.findByText('12%')
    expect(await axeViolations(container)).toEqual([])
  })
})
