import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import AssistantPanel from '../AssistantPanel'
import * as repositoryService from '../../../services/repositoryService'

vi.mock('../../../services/repositoryService')

function renderPanel(props = {}) {
  const onOpenFile = vi.fn()
  const utils = render(
    <ToastProvider>
      <AssistantPanel repoId="REPO-1" onOpenFile={onOpenFile} {...props} />
    </ToastProvider>
  )
  return { ...utils, onOpenFile }
}

const ARCHITECTURE = {
  repository_id: 'REPO-1',
  modules: [
    {
      name: 'app', file_count: 2, total_lines: 20, languages: { Python: 2 },
      depends_on: [], depended_on_by: ['lib'], entrypoint: true,
    },
    {
      name: 'lib', file_count: 1, total_lines: 5, languages: { Python: 1 },
      depends_on: ['app'], depended_on_by: [], entrypoint: false,
    },
  ],
  entrypoints: [{ path: 'app/main.py', language: 'Python' }],
  flow: [{ entrypoint: 'app/main.py', sequence: ['app/main.py', 'app/service.py'] }],
  summary: '2 top-level module(s) detected across 3 indexed file(s).',
}

const SUGGESTIONS = {
  repository_id: 'REPO-1',
  path: null,
  suggestions: [
    {
      category: 'security', severity: 'high', title: 'Security: app/config.py',
      description: 'a hardcoded secret-looking literal', related_paths: ['app/config.py'],
    },
    {
      category: 'missing_tests', severity: 'medium', title: 'Missing tests: app/service.py',
      description: 'No test file found matching `service`.', related_paths: ['app/service.py'],
    },
  ],
}

beforeEach(() => {
  vi.resetAllMocks()
  repositoryService.listAssistantConversations.mockResolvedValue([])
  repositoryService.getAssistantArchitecture.mockResolvedValue(ARCHITECTURE)
  repositoryService.getAssistantSuggestions.mockResolvedValue(SUGGESTIONS)
})

describe('AssistantPanel', () => {
  // --- Chat / Q&A ------------------------------------------------------------------

  it('loads the conversation list on mount and shows the empty prompt', async () => {
    renderPanel()
    await waitFor(() => expect(repositoryService.listAssistantConversations).toHaveBeenCalledWith('REPO-1'))
    expect(await screen.findByText(/No conversations yet/i)).toBeInTheDocument()
    expect(screen.getByText(/Ask anything about this repository/i)).toBeInTheDocument()
  })

  it('sends a message, auto-creates a conversation, and renders the reply with citations', async () => {
    const conv = { id: 'CONV-1', repository_id: 'REPO-1', title: '', created_at: 't', updated_at: 't', message_count: 0 }
    repositoryService.createAssistantConversation.mockResolvedValue(conv)
    repositoryService.postAssistantMessage.mockResolvedValue({
      ...conv, title: 'how is the password validated', message_count: 2,
      messages: [
        { id: 'MSG-1', role: 'user', content: 'how is the password validated', citations: [], provider: 'heuristic', confidence: 0, created_at: 't' },
        {
          id: 'MSG-2', role: 'assistant', content: 'The service validates passwords in run().',
          citations: [{ type: 'file', path: 'app/service.py', file_id: 'F-1' }],
          provider: 'heuristic', confidence: 65, created_at: 't',
        },
      ],
    })

    const { onOpenFile } = renderPanel()
    await waitFor(() => expect(repositoryService.listAssistantConversations).toHaveBeenCalled())

    const input = screen.getByPlaceholderText('Ask a question about this repository...')
    fireEvent.change(input, { target: { value: 'how is the password validated' } })
    fireEvent.click(screen.getByRole('button', { name: /send/i }))

    await waitFor(() => expect(repositoryService.createAssistantConversation).toHaveBeenCalledWith('REPO-1'))
    expect(repositoryService.postAssistantMessage).toHaveBeenCalledWith('REPO-1', 'CONV-1', 'how is the password validated', undefined)

    expect(await screen.findByText('The service validates passwords in run().')).toBeInTheDocument()
    expect(screen.getByText('app/service.py')).toBeInTheDocument()

    fireEvent.click(screen.getByText('app/service.py'))
    expect(onOpenFile).toHaveBeenCalledWith('REPO-1', 'app/service.py', null, '')
  })

  it('selects an existing conversation from the list and loads its messages', async () => {
    repositoryService.listAssistantConversations.mockResolvedValue([
      { id: 'CONV-1', repository_id: 'REPO-1', title: 'earlier question', created_at: 't', updated_at: 't', message_count: 2 },
    ])
    repositoryService.getAssistantConversation.mockResolvedValue({
      id: 'CONV-1', repository_id: 'REPO-1', title: 'earlier question', created_at: 't', updated_at: 't', message_count: 2,
      messages: [
        { id: 'MSG-1', role: 'user', content: 'earlier question', citations: [], provider: 'heuristic', confidence: 0, created_at: 't' },
        { id: 'MSG-2', role: 'assistant', content: 'earlier answer', citations: [], provider: 'heuristic', confidence: 50, created_at: 't' },
      ],
    })

    renderPanel()
    fireEvent.click(await screen.findByText('earlier question'))

    await waitFor(() => expect(repositoryService.getAssistantConversation).toHaveBeenCalledWith('REPO-1', 'CONV-1'))
    expect(await screen.findByText('earlier answer')).toBeInTheDocument()
  })

  it('deletes a conversation without opening it', async () => {
    repositoryService.listAssistantConversations.mockResolvedValueOnce([
      { id: 'CONV-1', repository_id: 'REPO-1', title: 'to delete', created_at: 't', updated_at: 't', message_count: 1 },
    ]).mockResolvedValueOnce([])
    repositoryService.deleteAssistantConversation.mockResolvedValue()

    renderPanel()
    const deleteIcon = (await screen.findByText('to delete')).parentElement.querySelector('svg:last-child')
    fireEvent.click(deleteIcon)

    await waitFor(() => expect(repositoryService.deleteAssistantConversation).toHaveBeenCalledWith('REPO-1', 'CONV-1'))
    expect(repositoryService.getAssistantConversation).not.toHaveBeenCalled()
  })

  // --- Architecture ------------------------------------------------------------------

  it('shows the architecture explanation with modules, entrypoints, and flow', async () => {
    const { onOpenFile } = renderPanel()
    fireEvent.click(screen.getByRole('button', { name: /architecture/i }))

    await waitFor(() => expect(repositoryService.getAssistantArchitecture).toHaveBeenCalledWith('REPO-1'))
    expect(await screen.findByText(ARCHITECTURE.summary)).toBeInTheDocument()
    expect(screen.getByText('app/')).toBeInTheDocument()
    expect(screen.getByText('lib/')).toBeInTheDocument()
    expect(screen.getByText('entrypoint')).toBeInTheDocument()

    fireEvent.click(screen.getAllByText('app/main.py')[0])
    expect(onOpenFile).toHaveBeenCalledWith('REPO-1', 'app/main.py', null, '')
  })

  it('shows an empty state when the repository has no indexed files', async () => {
    repositoryService.getAssistantArchitecture.mockResolvedValue({
      repository_id: 'REPO-1', modules: [], entrypoints: [], flow: [], summary: 'No indexed files yet — sync this repository first.',
    })
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: /architecture/i }))
    expect(await screen.findByText('No indexed files yet')).toBeInTheDocument()
  })

  // --- Suggestions ---------------------------------------------------------------------

  it('loads suggestions on tab open and groups them by category/severity', async () => {
    const { onOpenFile } = renderPanel()
    fireEvent.click(screen.getByRole('button', { name: /suggestions/i }))

    await waitFor(() => expect(repositoryService.getAssistantSuggestions).toHaveBeenCalledWith('REPO-1', undefined))
    expect(await screen.findByText('Security: app/config.py')).toBeInTheDocument()
    expect(screen.getByText('Missing tests: app/service.py')).toBeInTheDocument()
    expect(screen.getByText('high')).toBeInTheDocument()
    expect(screen.getByText('medium')).toBeInTheDocument()

    fireEvent.click(screen.getByText('app/config.py'))
    expect(onOpenFile).toHaveBeenCalledWith('REPO-1', 'app/config.py', null, '')
  })

  it('re-runs suggestions scoped to a path when the analyze button is used', async () => {
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: /suggestions/i }))
    await waitFor(() => expect(repositoryService.getAssistantSuggestions).toHaveBeenCalledWith('REPO-1', undefined))

    const input = screen.getByPlaceholderText(/Optional: focus on one file path/i)
    fireEvent.change(input, { target: { value: 'app/service.py' } })
    fireEvent.click(screen.getByRole('button', { name: /analyze/i }))

    await waitFor(() => expect(repositoryService.getAssistantSuggestions).toHaveBeenCalledWith('REPO-1', 'app/service.py'))
  })

  it('shows an empty state when there are no suggestions', async () => {
    repositoryService.getAssistantSuggestions.mockResolvedValue({ repository_id: 'REPO-1', path: null, suggestions: [] })
    renderPanel()
    fireEvent.click(screen.getByRole('button', { name: /suggestions/i }))
    expect(await screen.findByText('No suggestions')).toBeInTheDocument()
  })
})
