import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { ToastProvider } from '../../context/ToastContext'
import SettingsPage from '../SettingsPage'
import * as userAiSettingsService from '../../services/userAiSettingsService'

vi.mock('../../services/userAiSettingsService')

vi.mock('../../hooks/useAuth', () => ({
  useAuth: () => ({ user: { id: 'USR-1', username: 'alice', email: 'alice@example.com', role: 'member' } }),
}))

vi.mock('../../hooks/useTheme', () => ({
  useTheme: () => ({ theme: 'dark', setTheme: vi.fn() }),
}))

vi.mock('../../hooks/usePreferences', () => ({
  usePreferences: () => ({
    notificationsEnabled: true, setNotificationsEnabled: vi.fn(),
    aiModel: 'claude-sonnet-5 (recommended)', setAiModel: vi.fn(),
    language: 'English', setLanguage: vi.fn(),
  }),
}))

function renderPage() {
  return render(
    <MemoryRouter>
      <ToastProvider>
        <SettingsPage />
      </ToastProvider>
    </MemoryRouter>
  )
}

const UNCONFIGURED = { configured: false, provider: null, masked_key: null }
const CONFIGURED = { configured: true, provider: 'claude', masked_key: 'sk-ant****abcd' }

beforeEach(() => {
  vi.resetAllMocks()
  userAiSettingsService.getAiSettings.mockResolvedValue(UNCONFIGURED)
})

describe('SettingsPage — existing functionality', () => {
  it('renders the profile, appearance, and notifications sections', async () => {
    renderPage()
    expect(screen.getByText('Profile')).toBeInTheDocument()
    expect(screen.getByText('Appearance')).toBeInTheDocument()
    expect(screen.getByText('Notifications')).toBeInTheDocument()
    expect(screen.getByText('alice')).toBeInTheDocument()
    await waitFor(() => expect(userAiSettingsService.getAiSettings).toHaveBeenCalled())
  })
})

describe('SettingsPage — personal AI API key (Bring Your Own AI API Key)', () => {
  it('shows a loading state while fetching AI key settings', async () => {
    let resolveFn
    userAiSettingsService.getAiSettings.mockReturnValue(new Promise((resolve) => { resolveFn = resolve }))
    renderPage()
    expect(screen.getByText('Loading...')).toBeInTheDocument()
    resolveFn(UNCONFIGURED)
    await waitFor(() => expect(screen.queryByText('Loading...')).not.toBeInTheDocument())
  })

  it('shows "no personal API key configured" when unconfigured', async () => {
    userAiSettingsService.getAiSettings.mockResolvedValue(UNCONFIGURED)
    renderPage()
    expect(await screen.findByText('No personal API key configured')).toBeInTheDocument()
    expect(screen.queryByText('Remove key')).not.toBeInTheDocument()
  })

  it('shows the masked key and provider when already configured', async () => {
    userAiSettingsService.getAiSettings.mockResolvedValue(CONFIGURED)
    renderPage()
    expect(await screen.findByText(/API key configured \(claude\)/)).toBeInTheDocument()
    expect(screen.getByText('sk-ant****abcd')).toBeInTheDocument()
    expect(screen.getByText('Update key')).toBeInTheDocument()
    expect(screen.getByText(/Remove key/)).toBeInTheDocument()
  })

  it('shows a load error state', async () => {
    userAiSettingsService.getAiSettings.mockRejectedValue({ message: 'network down' })
    renderPage()
    expect(await screen.findByText('network down')).toBeInTheDocument()
  })

  it('saves a new API key and shows a success toast, clearing the input', async () => {
    userAiSettingsService.getAiSettings.mockResolvedValue(UNCONFIGURED)
    userAiSettingsService.saveAiSettings.mockResolvedValue(CONFIGURED)
    renderPage()
    await screen.findByText('No personal API key configured')

    const input = screen.getByPlaceholderText('sk-ant-...')
    fireEvent.change(input, { target: { value: 'sk-ant-api03-realsecretvalue000000' } })
    fireEvent.click(screen.getByText('Save key'))

    await waitFor(() => expect(userAiSettingsService.saveAiSettings).toHaveBeenCalledWith('claude', 'sk-ant-api03-realsecretvalue000000'))
    expect(await screen.findByText('Personal API key saved.')).toBeInTheDocument()
    expect(input.value).toBe('') // input cleared after successful save
    expect(await screen.findByText('sk-ant****abcd')).toBeInTheDocument()
  })

  it('shows an error message when saving fails, without clearing the input', async () => {
    userAiSettingsService.getAiSettings.mockResolvedValue(UNCONFIGURED)
    userAiSettingsService.saveAiSettings.mockRejectedValue({ message: 'Invalid API key format.' })
    renderPage()
    await screen.findByText('No personal API key configured')

    const input = screen.getByPlaceholderText('sk-ant-...')
    fireEvent.change(input, { target: { value: 'bad-key' } })
    fireEvent.click(screen.getByText('Save key'))

    expect(await screen.findByText('Invalid API key format.')).toBeInTheDocument()
    expect(input.value).toBe('bad-key') // preserved so the user can correct it
  })

  it('disables the save button while a key is empty', async () => {
    renderPage()
    await screen.findByText('No personal API key configured')
    expect(screen.getByText('Save key')).toBeDisabled()
  })

  it('deletes the configured key', async () => {
    userAiSettingsService.getAiSettings.mockResolvedValue(CONFIGURED)
    userAiSettingsService.deleteAiSettings.mockResolvedValue(undefined)
    renderPage()
    await screen.findByText('sk-ant****abcd')

    fireEvent.click(screen.getByText(/Remove key/))
    await waitFor(() => expect(userAiSettingsService.deleteAiSettings).toHaveBeenCalled())
    expect(await screen.findByText('Personal API key removed.')).toBeInTheDocument()
    expect(await screen.findByText('No personal API key configured')).toBeInTheDocument()
  })

  it('lets the user pick a different provider before saving', async () => {
    userAiSettingsService.getAiSettings.mockResolvedValue(UNCONFIGURED)
    userAiSettingsService.saveAiSettings.mockResolvedValue({ configured: true, provider: 'openai', masked_key: 'sk-op****wxyz' })
    renderPage()
    await screen.findByText('No personal API key configured')

    fireEvent.change(screen.getByDisplayValue('Claude (Anthropic)'), { target: { value: 'openai' } })
    fireEvent.change(screen.getByPlaceholderText('sk-ant-...'), { target: { value: 'sk-openai-realsecretvalue000000' } })
    fireEvent.click(screen.getByText('Save key'))

    await waitFor(() => expect(userAiSettingsService.saveAiSettings).toHaveBeenCalledWith('openai', 'sk-openai-realsecretvalue000000'))
  })

  it('never renders the full raw API key anywhere after save', async () => {
    userAiSettingsService.getAiSettings.mockResolvedValue(UNCONFIGURED)
    const realKey = 'sk-ant-api03-thisexactstringmustneverrender'
    userAiSettingsService.saveAiSettings.mockResolvedValue(CONFIGURED)
    renderPage()
    await screen.findByText('No personal API key configured')

    fireEvent.change(screen.getByPlaceholderText('sk-ant-...'), { target: { value: realKey } })
    fireEvent.click(screen.getByText('Save key'))

    await waitFor(() => expect(userAiSettingsService.saveAiSettings).toHaveBeenCalled())
    await screen.findByText('sk-ant****abcd')
    expect(screen.queryByText(realKey)).not.toBeInTheDocument()
    expect(document.body.textContent).not.toContain(realKey)
  })

  it('the API key input is type=password so it is masked on screen', async () => {
    renderPage()
    await screen.findByText('No personal API key configured')
    const input = screen.getByPlaceholderText('sk-ant-...')
    expect(input).toHaveAttribute('type', 'password')
  })
})
