import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import ProviderStatusDialog from '../ProviderStatusDialog'
import * as chat from '../../../services/chatService'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))
vi.mock('../../../services/chatService')

const catalog = {
  providers: [
    { name: 'ollama', label: 'Ollama (local)', kind: 'local', available: true, default_model: 'llama3.2', uses_personal_key: false },
    { name: 'claude', label: 'Anthropic Claude', kind: 'external', available: false, reason: 'Not configured on this server.', default_model: 'c1' },
    { name: 'openai', label: 'OpenAI', kind: 'external', available: true, default_model: 'g1', uses_personal_key: true },
    { name: 'gemini', label: 'Google Gemini', kind: 'external', available: false, reason: 'Not configured on this server.', default_model: 'gm' },
  ],
}

describe('ProviderStatusDialog', () => {
  beforeEach(() => vi.resetAllMocks())

  it('renders nothing when closed and an accessible dialog when open', () => {
    const { rerender, container } = render(<ProviderStatusDialog open={false} catalog={catalog} onClose={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
    rerender(<ProviderStatusDialog open catalog={catalog} onClose={vi.fn()} />)
    expect(screen.getByRole('dialog', { name: 'AI providers' })).toHaveAttribute('aria-modal', 'true')
    expect(screen.getByRole('button', { name: 'Close provider status' })).toHaveFocus()
  })

  it('states cost/requirements honestly and shows availability and personal-key use', () => {
    render(<ProviderStatusDialog open catalog={catalog} onClose={vi.fn()} />)
    expect(screen.getByText(/Free & open source/)).toBeInTheDocument()
    expect(screen.getByText(/free tier exists but has quotas/i)).toBeInTheDocument()
    expect(screen.getAllByText(/Unavailable: Not configured on this server/)).toHaveLength(2)
    expect(screen.getByText(/using your personal key/)).toBeInTheDocument()
  })

  it('disables testing for unavailable providers', () => {
    render(<ProviderStatusDialog open catalog={catalog} onClose={vi.fn()} />)
    expect(screen.getByRole('button', { name: 'Test Anthropic Claude' })).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Test OpenAI' })).toBeEnabled()
  })

  it('checks health and shows per-provider reachability', async () => {
    chat.getProviderHealth.mockResolvedValue({ providers: [
      { name: 'ollama', reachable: true, detail: 'Reachable; 2 model(s) listed.' },
      { name: 'openai', reachable: false, detail: 'OpenAI rejected the API key (HTTP 401).' },
      { name: 'claude', reachable: null, detail: 'Not configured' },
    ] })
    render(<ProviderStatusDialog open catalog={catalog} onClose={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: /Check all providers/ }))
    expect(await screen.findByText('Reachable; 2 model(s) listed.')).toBeInTheDocument()
    expect(screen.getByText(/rejected the API key/)).toBeInTheDocument()
    expect(screen.queryByText('Not configured')).toBeNull() // unchecked providers show no health line
  })

  it('shows a health-check failure', async () => {
    chat.getProviderHealth.mockRejectedValue({ message: 'Too many requests.' })
    render(<ProviderStatusDialog open catalog={catalog} onClose={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: /Check all providers/ }))
    expect(await screen.findByRole('alert')).toHaveTextContent('Too many requests.')
  })

  it('sends a test message and reports success with latency, and failures with the reason', async () => {
    chat.testProvider.mockResolvedValueOnce({ ok: true, reply_preview: 'ok', latency_ms: 321, model: 'llama3.2' })
    chat.testProvider.mockResolvedValueOnce({ ok: false, error: 'OpenAI rejected the API key (HTTP 401).' })
    render(<ProviderStatusDialog open catalog={catalog} onClose={vi.fn()} />)
    fireEvent.click(screen.getByRole('button', { name: 'Test Ollama (local)' }))
    expect(await screen.findByText(/Replied “ok” in 321 ms \(model llama3\.2\)/)).toBeInTheDocument()
    expect(chat.testProvider).toHaveBeenCalledWith('ollama')
    fireEvent.click(screen.getByRole('button', { name: 'Test OpenAI' }))
    await waitFor(() => expect(screen.getByText(/rejected the API key/)).toBeInTheDocument())
  })

  it('closes with Escape and the close button', () => {
    const onClose = vi.fn()
    render(<ProviderStatusDialog open catalog={catalog} onClose={onClose} />)
    fireEvent.keyDown(screen.getByRole('dialog'), { key: 'Escape' })
    fireEvent.click(screen.getByRole('button', { name: 'Close provider status' }))
    expect(onClose).toHaveBeenCalledTimes(2)
  })
})
