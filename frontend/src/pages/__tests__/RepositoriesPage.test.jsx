import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../context/ToastContext'
import RepositoriesPage from '../RepositoriesPage'
import * as repositoryService from '../../services/repositoryService'

vi.mock('../../services/repositoryService')

function renderPage() {
  return render(
    <ToastProvider>
      <RepositoriesPage />
    </ToastProvider>
  )
}

const sampleRepo = {
  id: 'REPO-1', provider: 'github', owner: 'octocat', name: 'Hello-World',
  default_branch: 'main', description: 'test repo', language: 'Python',
  connected_at: '2026-01-01T00:00:00', last_synced_at: null,
  last_sync_status: 'never_synced', last_sync_error: '', file_count: 0,
}

beforeEach(() => {
  vi.resetAllMocks()
  repositoryService.listRepositories.mockResolvedValue([])
})

describe('RepositoriesPage', () => {
  it('shows empty state when no repositories are connected', async () => {
    renderPage()
    await waitFor(() => expect(screen.getByText('No repositories connected')).toBeInTheDocument())
  })

  it('lists connected repositories', async () => {
    repositoryService.listRepositories.mockResolvedValue([sampleRepo])
    renderPage()
    await waitFor(() => expect(screen.getByText('octocat/Hello-World')).toBeInTheDocument())
    expect(screen.getByText('never synced')).toBeInTheDocument()
  })

  it('connects a repository via the form', async () => {
    repositoryService.listRepositories.mockResolvedValueOnce([]).mockResolvedValueOnce([sampleRepo])
    repositoryService.connectRepository.mockResolvedValue(sampleRepo)
    renderPage()
    await waitFor(() => expect(screen.getByText('No repositories connected')).toBeInTheDocument())

    fireEvent.change(screen.getByPlaceholderText('octocat'), { target: { value: 'octocat' } })
    fireEvent.change(screen.getByPlaceholderText('Hello-World'), { target: { value: 'Hello-World' } })
    fireEvent.click(screen.getByText('Connect'))

    await waitFor(() => expect(repositoryService.connectRepository).toHaveBeenCalledWith('octocat', 'Hello-World'))
  })

  it('shows an error state and retry when loading fails', async () => {
    repositoryService.listRepositories.mockRejectedValue(new Error('network down'))
    renderPage()
    await waitFor(() => expect(screen.getByText('network down')).toBeInTheDocument())
  })

  it('searches code across repositories and renders results', async () => {
    repositoryService.listRepositories.mockResolvedValue([sampleRepo])
    repositoryService.searchCode.mockResolvedValue([
      { file_id: 'CF-1', repository_id: 'REPO-1', path: 'app/main.py', language: 'Python',
        line_number: 5, line_text: 'def charge_card():', match_context: [] },
    ])
    renderPage()
    await waitFor(() => expect(screen.getByText('octocat/Hello-World')).toBeInTheDocument())

    const searchInput = screen.getByPlaceholderText('e.g. charge_card')
    fireEvent.change(searchInput, { target: { value: 'charge_card' } })
    fireEvent.click(screen.getByText('Search'))

    await waitFor(() => expect(screen.getByText('1 result')).toBeInTheDocument())
    expect(screen.getByText('app/main.py:5')).toBeInTheDocument()
  })

  it('rejects search queries shorter than 2 characters', async () => {
    repositoryService.listRepositories.mockResolvedValue([sampleRepo])
    renderPage()
    await waitFor(() => expect(screen.getByText('octocat/Hello-World')).toBeInTheDocument())

    fireEvent.change(screen.getByPlaceholderText('e.g. charge_card'), { target: { value: 'a' } })
    fireEvent.click(screen.getByText('Search'))

    expect(repositoryService.searchCode).not.toHaveBeenCalled()
  })

  it('switches to symbol search mode', async () => {
    repositoryService.listRepositories.mockResolvedValue([sampleRepo])
    repositoryService.searchSymbols.mockResolvedValue([
      { id: 'SYM-1', file_id: 'CF-1', repository_id: 'REPO-1', name: 'PaymentService',
        kind: 'class', line_number: 1, signature: 'class PaymentService:', file_path: 'app/service.py' },
    ])
    renderPage()
    await waitFor(() => expect(screen.getByText('octocat/Hello-World')).toBeInTheDocument())

    fireEvent.click(screen.getByText('Symbols'))
    fireEvent.change(screen.getByPlaceholderText('e.g. PaymentService'), { target: { value: 'Payment' } })
    fireEvent.click(screen.getByText('Search'))

    await waitFor(() => expect(screen.getByText('PaymentService')).toBeInTheDocument())
    expect(repositoryService.searchSymbols).toHaveBeenCalledWith('Payment', null)
  })

  it('disconnects a repository', async () => {
    repositoryService.listRepositories.mockResolvedValue([sampleRepo])
    repositoryService.disconnectRepository.mockResolvedValue(undefined)
    renderPage()
    await waitFor(() => expect(screen.getByText('octocat/Hello-World')).toBeInTheDocument())

    fireEvent.click(screen.getByTitle('Disconnect'))
    await waitFor(() => expect(repositoryService.disconnectRepository).toHaveBeenCalledWith('REPO-1'))
  })
})
