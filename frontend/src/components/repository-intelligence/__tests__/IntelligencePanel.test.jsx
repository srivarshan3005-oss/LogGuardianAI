import { render, screen, fireEvent, waitFor } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import IntelligencePanel from '../IntelligencePanel'
import * as repositoryService from '../../../services/repositoryService'

vi.mock('../../../services/repositoryService')

function renderPanel(props = {}) {
  const onOpenFile = vi.fn()
  const utils = render(
    <ToastProvider>
      <IntelligencePanel repoId="REPO-1" activeFilePath="app/main.py" onOpenFile={onOpenFile} {...props} />
    </ToastProvider>
  )
  return { ...utils, onOpenFile }
}

beforeEach(() => {
  vi.resetAllMocks()
})

describe('IntelligencePanel', () => {
  it('renders all tabs', () => {
    renderPanel()
    ;['References', 'Dependencies', 'Call graph', 'Context graph', 'History', 'Hotspots', 'Contributors',
      'Semantic search', 'AI insights', 'Navigate', 'Health', 'Diff'].forEach((label) => {
      expect(screen.getByText(label)).toBeInTheDocument()
    })
  })

  it('finds cross-references and opens a result', async () => {
    repositoryService.findReferences.mockResolvedValue([
      { file_id: 'CF-1', repository_id: 'REPO-1', path: 'app/main.py', language: 'Python',
        line_number: 5, line_text: 'helper()', is_declaration: false },
    ])
    const { onOpenFile } = renderPanel()

    fireEvent.change(screen.getByPlaceholderText('Symbol name, e.g. process_payment'), { target: { value: 'helper' } })
    fireEvent.click(screen.getByText('Find'))

    await waitFor(() => expect(screen.getByText('helper()')).toBeInTheDocument())
    fireEvent.click(screen.getByText('helper()'))
    expect(onOpenFile).toHaveBeenCalledWith('REPO-1', 'app/main.py', 5, 'helper')
  })

  it('loads the dependency graph when its tab is selected', async () => {
    repositoryService.getDependencyGraph.mockResolvedValue({
      repository_id: 'REPO-1',
      nodes: [{ id: 'CF-1', path: 'app/main.py', language: 'Python' }, { id: 'CF-2', path: 'app/utils.py', language: 'Python' }],
      edges: [{ source: 'CF-1', target: 'CF-2', resolved: true, import_raw: 'app.utils' }],
      unresolved_count: 0,
    })
    renderPanel()
    fireEvent.click(screen.getByText('Dependencies'))
    await waitFor(() => expect(repositoryService.getDependencyGraph).toHaveBeenCalledWith('REPO-1'))
    await waitFor(() => expect(screen.getByText('app/utils.py')).toBeInTheDocument())
  })

  it('loads the call graph when its tab is selected', async () => {
    repositoryService.getCallGraph.mockResolvedValue({
      repository_id: 'REPO-1',
      nodes: [{ id: 'SYM-1', name: 'main', kind: 'function', file_path: 'app/main.py' },
              { id: 'SYM-2', name: 'helper', kind: 'function', file_path: 'app/utils.py' }],
      edges: [{ source: 'SYM-1', target: 'SYM-2', callee_name: 'helper', line_number: 3 }],
    })
    renderPanel()
    fireEvent.click(screen.getByText('Call graph'))
    await waitFor(() => expect(screen.getByText('helper')).toBeInTheDocument())
  })

  it('loads file history', async () => {
    repositoryService.getFileHistory.mockResolvedValue([
      { sha: 'abc1234', author_name: 'Ada', author_email: 'a@x.com', message: 'Fix bug', committed_at: '2026-01-01T00:00:00Z' },
    ])
    renderPanel()
    fireEvent.click(screen.getByText('History'))
    fireEvent.click(screen.getByText('Load'))
    await waitFor(() => expect(screen.getByText('Fix bug')).toBeInTheDocument())
  })

  it('shows hotspots and can trigger a commit history sync', async () => {
    repositoryService.getCommitAnalysis.mockResolvedValue({
      repository_id: 'REPO-1', hotspots: [], recent_changes: [], contributors: [],
    })
    repositoryService.syncCommitHistory.mockResolvedValue({ repository_id: 'REPO-1', files_synced: 4 })
    renderPanel()
    fireEvent.click(screen.getByText('Hotspots'))
    await waitFor(() => expect(screen.getByText('No commit history cached')).toBeInTheDocument())

    fireEvent.click(screen.getByText('Sync commit history'))
    await waitFor(() => expect(repositoryService.syncCommitHistory).toHaveBeenCalledWith('REPO-1'))
  })

  it('runs semantic search', async () => {
    repositoryService.semanticSearch.mockResolvedValue([
      { file_id: 'CF-1', repository_id: 'REPO-1', path: 'auth/password.py', language: 'Python',
        score: 0.82, snippet: 'def validate_password(pw):' },
    ])
    renderPanel()
    fireEvent.click(screen.getByText('Semantic search'))
    fireEvent.change(screen.getByPlaceholderText("Describe what you're looking for, e.g. 'password validation logic'"),
      { target: { value: 'password validation' } })
    fireEvent.click(screen.getByText('Search'))
    await waitFor(() => expect(screen.getByText('auth/password.py')).toBeInTheDocument())
  })

  it('rejects semantic search queries shorter than 2 characters', async () => {
    renderPanel()
    fireEvent.click(screen.getByText('Semantic search'))
    fireEvent.change(screen.getByPlaceholderText("Describe what you're looking for, e.g. 'password validation logic'"),
      { target: { value: 'a' } })
    fireEvent.click(screen.getByText('Search'))
    expect(repositoryService.semanticSearch).not.toHaveBeenCalled()
  })

  it('loads AI insights for a file', async () => {
    repositoryService.getFileSummary.mockResolvedValue({
      file_id: 'CF-1', path: 'app/main.py', language: 'Python', lines_of_code: 10, symbol_count: 2,
      symbol_breakdown: { function: 2 }, import_count: 1, incoming_dependents: 0, outgoing_dependencies: 1,
      documentation: '', summary: 'app/main.py summary text.',
    })
    repositoryService.getRelatedFiles.mockResolvedValue([
      { file_id: 'CF-2', path: 'app/utils.py', language: 'Python', relationship: 'imports' },
    ])
    repositoryService.getImpactedFiles.mockResolvedValue([])
    renderPanel()
    fireEvent.click(screen.getByText('AI insights'))
    fireEvent.click(screen.getByText('Analyze'))
    await waitFor(() => expect(screen.getByText('app/main.py summary text.')).toBeInTheDocument())
    expect(screen.getByText('app/utils.py')).toBeInTheDocument()
  })

  it('runs a navigation query', async () => {
    repositoryService.navigateRepository.mockResolvedValue({
      intent: 'find_definition', target: 'helper',
      results: [{ name: 'helper', kind: 'function', file_path: 'app/utils.py', line_number: 1 }],
    })
    renderPanel()
    fireEvent.click(screen.getByText('Navigate'))
    fireEvent.change(screen.getByPlaceholderText("e.g. 'where is process_payment defined' or 'what calls helper'"),
      { target: { value: 'where is helper defined' } })
    fireEvent.click(screen.getByText('Ask'))
    await waitFor(() => expect(screen.getByText('helper')).toBeInTheDocument())
  })

  it('loads the context graph and drills into node neighbors', async () => {
    repositoryService.getGraphOverview.mockResolvedValue({
      repository_id: 'REPO-1',
      nodes: [
        { id: 'file:CF-1', type: 'file', label: 'app/main.py', language: 'Python', commit_count: 2 },
        { id: 'file:CF-2', type: 'file', label: 'app/utils.py', language: 'Python', commit_count: 1 },
      ],
      edges: [{ source: 'file:CF-1', target: 'file:CF-2', type: 'depends_on' }],
      file_count: 2, symbol_count: 0, truncated: false,
    })
    repositoryService.getGraphNeighbors.mockResolvedValue({
      node: { id: 'file:CF-1', type: 'file', label: 'app/main.py' },
      neighbors: [{ id: 'file:CF-2', type: 'file', label: 'app/utils.py', hops: 1 }],
    })
    renderPanel()
    fireEvent.click(screen.getByText('Context graph'))
    await waitFor(() => expect(repositoryService.getGraphOverview).toHaveBeenCalledWith('REPO-1'))
    await waitFor(() => expect(screen.getAllByText(/app\/main\.py/)[0]).toBeInTheDocument())

    fireEvent.click(screen.getAllByText(/app\/main\.py/)[0])
    await waitFor(() => expect(repositoryService.getGraphNeighbors).toHaveBeenCalledWith('REPO-1', 'file:CF-1', 1))
    await waitFor(() => expect(screen.getAllByText(/app\/utils\.py/).length).toBeGreaterThan(0))
    expect(screen.getByText('(file)')).toBeInTheDocument()
  })

  it('finds the shortest path between two selected context graph nodes', async () => {
    repositoryService.getGraphOverview.mockResolvedValue({
      repository_id: 'REPO-1',
      nodes: [
        { id: 'file:CF-1', type: 'file', label: 'app/main.py', language: 'Python', commit_count: 2 },
        { id: 'file:CF-2', type: 'file', label: 'app/utils.py', language: 'Python', commit_count: 1 },
      ],
      edges: [{ source: 'file:CF-1', target: 'file:CF-2', type: 'depends_on' }],
      file_count: 2, symbol_count: 0, truncated: false,
    })
    repositoryService.getGraphNeighbors.mockResolvedValue({
      node: { id: 'file:CF-1', type: 'file', label: 'app/main.py' },
      neighbors: [{ id: 'file:CF-2', type: 'file', label: 'app/utils.py', hops: 1 }],
    })
    repositoryService.getGraphShortestPath.mockResolvedValue({
      found: true,
      path: [
        { id: 'file:CF-1', type: 'file', label: 'app/main.py' },
        { id: 'file:CF-2', type: 'file', label: 'app/utils.py' },
      ],
    })
    renderPanel()
    fireEvent.click(screen.getByText('Context graph'))
    await waitFor(() => expect(screen.getAllByText(/app\/main\.py/)[0]).toBeInTheDocument())

    fireEvent.click(screen.getAllByText(/app\/main\.py/)[0])
    await waitFor(() => expect(repositoryService.getGraphNeighbors).toHaveBeenCalled())

    const useSelectedButtons = screen.getAllByText('use selected')
    fireEvent.click(useSelectedButtons[0]) // sets "From" to app/main.py

    fireEvent.click(screen.getAllByText(/app\/utils\.py/)[0])
    await waitFor(() => expect(repositoryService.getGraphNeighbors).toHaveBeenCalledWith('REPO-1', 'file:CF-2', 1))
    fireEvent.click(screen.getAllByText('use selected')[1]) // sets "To" to app/utils.py

    fireEvent.click(screen.getByText('Find path'))
    await waitFor(() => expect(repositoryService.getGraphShortestPath)
      .toHaveBeenCalledWith('REPO-1', 'file:CF-1', 'file:CF-2'))
  })

  it('traces a forward dependency chain for a file path', async () => {
    repositoryService.getGraphOverview.mockResolvedValue({
      repository_id: 'REPO-1', nodes: [], edges: [], file_count: 0, symbol_count: 0, truncated: false,
    })
    repositoryService.getDependencyChain.mockResolvedValue({
      file_id: 'CF-1',
      chain: [{ file_id: 'CF-1', path: 'app/main.py', depth: 0 }, { file_id: 'CF-2', path: 'app/utils.py', depth: 1 }],
      max_depth_reached: false,
    })
    renderPanel()
    fireEvent.click(screen.getByText('Context graph'))
    await waitFor(() => expect(repositoryService.getGraphOverview).toHaveBeenCalled())

    fireEvent.change(screen.getAllByPlaceholderText('File path')[0], { target: { value: 'app/main.py' } })
    fireEvent.click(screen.getAllByText('Trace')[0])
    await waitFor(() => expect(repositoryService.getDependencyChain).toHaveBeenCalledWith('REPO-1', 'app/main.py'))
    await waitFor(() => expect(screen.getByText('app/utils.py')).toBeInTheDocument())
    expect(screen.getByText('depth 1')).toBeInTheDocument()
  })

  it('traces the reverse impact graph for a file path', async () => {
    repositoryService.getGraphOverview.mockResolvedValue({
      repository_id: 'REPO-1', nodes: [], edges: [], file_count: 0, symbol_count: 0, truncated: false,
    })
    repositoryService.getImpactGraph.mockResolvedValue({
      file_id: 'CF-2',
      nodes: [{ file_id: 'CF-2', path: 'app/utils.py', depth: 0 }, { file_id: 'CF-1', path: 'app/main.py', depth: 1 }],
      edges: [{ source: 'CF-1', target: 'CF-2' }],
      max_depth_reached: false,
    })
    renderPanel()
    fireEvent.click(screen.getByText('Context graph'))
    await waitFor(() => expect(repositoryService.getGraphOverview).toHaveBeenCalled())

    fireEvent.change(screen.getAllByPlaceholderText('File path')[1], { target: { value: 'app/utils.py' } })
    fireEvent.click(screen.getAllByText('Trace')[1])
    await waitFor(() => expect(repositoryService.getImpactGraph).toHaveBeenCalledWith('REPO-1', 'app/utils.py'))
    await waitFor(() => expect(screen.getByText('app/main.py')).toBeInTheDocument())
    expect(screen.getByText('1 hop')).toBeInTheDocument()
  })

  const buildHealthPayload = (overrides = {}) => ({
    repository_id: 'REPO-1',
    metrics: {
      file_count: 2, total_lines: 40, total_size_bytes: 800, symbol_count: 3,
      language_breakdown: { Python: 2 }, average_file_size_bytes: 400.0,
      average_lines_per_file: 20.0, average_symbols_per_file: 1.5,
      large_file_count: 0, large_file_threshold: 500,
    },
    largest_files: [{ file_id: 'CF-1', path: 'app/main.py', language: 'Python', lines_of_code: 30, size_bytes: 600 }],
    most_complex_files: [{ file_id: 'CF-1', path: 'app/main.py', language: 'Python', lines_of_code: 30, complexity_score: 12 }],
    dependency_density: {
      file_count: 2, resolved_edge_count: 1, unresolved_edge_count: 0,
      average_dependencies_per_file: 0.5, density_ratio: 0.5,
      most_connected_files: [{ path: 'app/main.py', in_degree: 0, out_degree: 1, total_degree: 1 }],
    },
    circular_dependencies: [],
    duplicate_symbols: [],
    unused_symbols: [{ symbol_id: 'SYM-1', name: 'orphan', kind: 'function', file_path: 'app/utils.py', line_number: 4 }],
    dead_symbols: [{ symbol_id: 'SYM-1', name: 'orphan', kind: 'function', file_path: 'app/utils.py', line_number: 4 }],
    hotspots: { hotspots: [{ file_id: 'CF-1', path: 'app/main.py', language: 'Python', complexity_score: 12, commit_count: 0, dependents: 1, risk_score: 42.5 }], commit_data_available: false },
    quality_score: { score: 88.5, grade: 'B', factors: [{ factor: 'dead_code', detail: '1 function/method(s) appear unused', points: 5.0 }], note: null },
    recommendations: [{ severity: 'medium', title: '1 function/method(s) appear unused', description: 'Consider removing them.', related_paths: ['app/utils.py'] }],
    ...overrides,
  })

  it('loads and renders the health dashboard', async () => {
    repositoryService.getRepositoryHealth.mockResolvedValue(buildHealthPayload())
    const { onOpenFile } = renderPanel()

    fireEvent.click(screen.getByText('Health'))
    await waitFor(() => expect(repositoryService.getRepositoryHealth).toHaveBeenCalledWith('REPO-1'))

    await waitFor(() => expect(screen.getByText('B')).toBeInTheDocument())
    expect(screen.getByText('88.5/100')).toBeInTheDocument()
    expect(screen.getAllByText(/orphan/).length).toBeGreaterThan(0)
    expect(screen.getAllByText('1 function/method(s) appear unused').length).toBeGreaterThan(0)

    fireEvent.click(screen.getByText('app/utils.py'))
    expect(onOpenFile).toHaveBeenCalledWith('REPO-1', 'app/utils.py', null, '')
  })

  it('shows an empty state when the repository has no indexed files', async () => {
    repositoryService.getRepositoryHealth.mockResolvedValue(buildHealthPayload({
      metrics: {
        file_count: 0, total_lines: 0, total_size_bytes: 0, symbol_count: 0,
        language_breakdown: {}, average_file_size_bytes: 0, average_lines_per_file: 0,
        average_symbols_per_file: 0, large_file_count: 0, large_file_threshold: 500,
      },
    }))
    renderPanel()

    fireEvent.click(screen.getByText('Health'))
    await waitFor(() => expect(screen.getByText('No indexed files yet')).toBeInTheDocument())
  })

  it('refreshes the health dashboard on demand', async () => {
    repositoryService.getRepositoryHealth.mockResolvedValue(buildHealthPayload())
    renderPanel()

    fireEvent.click(screen.getByText('Health'))
    await waitFor(() => expect(repositoryService.getRepositoryHealth).toHaveBeenCalledTimes(1))

    fireEvent.click(screen.getByText('Refresh'))
    await waitFor(() => expect(repositoryService.getRepositoryHealth).toHaveBeenCalledTimes(2))
  })

  it('switches to the Diff tab and loads branch selectors', async () => {
    repositoryService.getDiffBranches.mockResolvedValue([
      { name: 'main', sha: 'sha-main' }, { name: 'feature', sha: 'sha-feature' },
    ])
    repositoryService.getDiffCommits.mockResolvedValue([])
    renderPanel()

    fireEvent.click(screen.getByText('Diff'))
    await waitFor(() => expect(repositoryService.getDiffBranches).toHaveBeenCalledWith('REPO-1'))
    expect(screen.getByText('Compare')).toBeInTheDocument()
  })
})
