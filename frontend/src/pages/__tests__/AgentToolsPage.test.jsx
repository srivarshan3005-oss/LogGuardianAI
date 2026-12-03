import { render, screen, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import AgentToolsPage from '../AgentToolsPage'
import api from '../../api/api'

vi.mock('../../api/api', () => ({ default: { get: vi.fn(), post: vi.fn() } }))

describe('AgentToolsPage', () => {
  beforeEach(() => {
    vi.clearAllMocks()
    api.get.mockImplementation((url) => Promise.resolve({ data:
      url.includes('/registrations') ? { tools: [] } :
      url.includes('/approvals') ? { approvals: [{ id: 'aap-1', plugin_id: 'demo-plugin', tool_name: 'inspect', canonical_input: '{"issue":"INC-1"}', input_sha256: 'a'.repeat(64), expires_at: '2026-12-01T00:00:00Z' }] } :
      url.includes('/principals') ? { principals: [] } : { events: [] } }))
  })
  it('shows the exact canonical approval input for human review', async () => {
    render(<AgentToolsPage />)
    expect(await screen.findByText('demo-plugin')).toBeInTheDocument()
    await waitFor(() => expect(screen.getByText('{"issue":"INC-1"}')).toBeInTheDocument())
    expect(screen.getByRole('button', { name: 'Approve' })).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Reject' })).toBeInTheDocument()
  })
})
