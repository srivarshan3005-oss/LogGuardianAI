import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../context/ToastContext'
import AuditLogPage from '../AuditLogPage'
import * as auditService from '../../services/auditService'

vi.mock('../../services/auditService')

function renderPage() {
  return render(
    <ToastProvider>
      <AuditLogPage />
    </ToastProvider>
  )
}

const loginEntry = {
  id: 'AUD-1',
  action: 'auth.login_success',
  entity_type: 'user',
  entity_id: 'USR-1',
  actor_user_id: 'USR-1',
  details: { username: 'alice' },
  created_at: '2026-08-01T12:00:00',
}

const failedLoginEntry = {
  id: 'AUD-2',
  action: 'auth.login_failed',
  entity_type: 'user',
  entity_id: null,
  actor_user_id: null,
  details: { username: 'bob', reason: 'invalid_credentials' },
  created_at: '2026-08-02T09:30:00',
}

const secretLeakEntry = {
  id: 'AUD-3',
  action: 'ai.request',
  entity_type: 'ai_response',
  entity_id: 'RESP-1',
  actor_user_id: 'USR-2',
  details: { api_key: 'sk-ant-api03-thisexactstringmustneverrender', provider_used: 'claude' },
  created_at: '2026-08-03T08:00:00',
}

beforeEach(() => {
  vi.resetAllMocks()
  auditService.getAuditLogActions.mockResolvedValue(['auth.login_success', 'auth.login_failed', 'ai.request'])
})

describe('AuditLogPage — loading and rendering', () => {
  it('shows a loading state while fetching entries', async () => {
    let resolveFn
    auditService.getAuditLog.mockReturnValue(new Promise((resolve) => { resolveFn = resolve }))
    renderPage()
    expect(screen.getByText('Loading audit log...')).toBeInTheDocument()
    resolveFn([])
    await waitFor(() => expect(screen.queryByText('Loading audit log...')).not.toBeInTheDocument())
  })

  it('renders audit entries with timestamp, action, actor, and resource', async () => {
    auditService.getAuditLog.mockResolvedValue([loginEntry])
    renderPage()

    await waitFor(() => expect(screen.getByText('1 events loaded')).toBeInTheDocument())
    const badges = await screen.findAllByText('auth.login_success')
    expect(badges.length).toBeGreaterThan(0)
    expect(screen.getByText('alice')).toBeInTheDocument()
    expect(screen.getByText('user · USR-1')).toBeInTheDocument()
  })

  it('falls back to actor_user_id, then "System / unknown", when no username is present', async () => {
    const noUsernameEntry = { ...loginEntry, id: 'AUD-4', details: {}, actor_user_id: 'USR-9' }
    const systemEntry = { ...loginEntry, id: 'AUD-5', details: {}, actor_user_id: null }
    auditService.getAuditLog.mockResolvedValue([noUsernameEntry, systemEntry])
    renderPage()

    expect(await screen.findByText('USR-9')).toBeInTheDocument()
    expect(screen.getByText('System / unknown')).toBeInTheDocument()
  })
})

describe('AuditLogPage — empty and error states', () => {
  it('shows an empty state when there are no entries', async () => {
    auditService.getAuditLog.mockResolvedValue([])
    renderPage()
    expect(await screen.findByText('No audit events found')).toBeInTheDocument()
  })

  it('shows an error state when the API call fails, with a working retry', async () => {
    auditService.getAuditLog.mockRejectedValueOnce({ message: 'network down' })
    renderPage()
    expect(await screen.findByText('network down')).toBeInTheDocument()

    auditService.getAuditLog.mockResolvedValueOnce([loginEntry])
    fireEvent.click(screen.getByText('Retry'))
    expect(await screen.findByText('auth.login_success')).toBeInTheDocument()
  })
})

describe('AuditLogPage — filtering', () => {
  it('loads available actions into the filter dropdown', async () => {
    auditService.getAuditLog.mockResolvedValue([loginEntry])
    renderPage()
    await waitFor(() => expect(screen.getByText('1 events loaded')).toBeInTheDocument())

    await waitFor(() => expect(auditService.getAuditLogActions).toHaveBeenCalled())
    expect(screen.getByRole('option', { name: 'auth.login_failed' })).toBeInTheDocument()
    expect(screen.getByRole('option', { name: 'ai.request' })).toBeInTheDocument()
  })

  it('re-queries the API with the selected action filter', async () => {
    auditService.getAuditLog.mockResolvedValue([loginEntry])
    renderPage()
    await waitFor(() => expect(screen.getByText('1 events loaded')).toBeInTheDocument())

    auditService.getAuditLog.mockResolvedValueOnce([failedLoginEntry])
    fireEvent.change(screen.getByLabelText('Filter by action'), { target: { value: 'auth.login_failed' } })

    await waitFor(() =>
      expect(auditService.getAuditLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ action: 'auth.login_failed' })
      )
    )
    await waitFor(() => expect(screen.getAllByText('auth.login_failed').length).toBeGreaterThan(0))
  })

  it('re-queries the API when the date range changes', async () => {
    auditService.getAuditLog.mockResolvedValue([loginEntry])
    renderPage()
    await waitFor(() => expect(screen.getByText('1 events loaded')).toBeInTheDocument())

    fireEvent.change(screen.getByLabelText('From date'), { target: { value: '2026-08-01' } })

    await waitFor(() =>
      expect(auditService.getAuditLog).toHaveBeenLastCalledWith(
        expect.objectContaining({ startDate: '2026-08-01' })
      )
    )
  })
})

describe('AuditLogPage — secret redaction', () => {
  it('never renders a raw secret-looking value from event details', async () => {
    auditService.getAuditLog.mockResolvedValue([secretLeakEntry])
    renderPage()
    await waitFor(() => expect(screen.getByText('1 events loaded')).toBeInTheDocument())

    const rawSecret = 'sk-ant-api03-thisexactstringmustneverrender'
    expect(screen.queryByText(rawSecret)).not.toBeInTheDocument()
    expect(document.body.textContent).not.toContain(rawSecret)
    // The non-secret field in the same details blob still renders.
    expect(document.body.textContent).toContain('provider_used')
  })
})
