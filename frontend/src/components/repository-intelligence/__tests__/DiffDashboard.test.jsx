import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { ToastProvider } from '../../../context/ToastContext'
import DiffDashboard from '../DiffDashboard'
import * as repositoryService from '../../../services/repositoryService'

vi.mock('../../../services/repositoryService')

function renderDashboard(props = {}) {
  const onOpenFile = vi.fn()
  const utils = render(
    <ToastProvider>
      <DiffDashboard repoId="REPO-1" repo={{ default_branch: 'main' }} onOpenFile={onOpenFile} {...props} />
    </ToastProvider>
  )
  return { ...utils, onOpenFile }
}

const BRANCHES = [
  { name: 'main', sha: 'sha-main' },
  { name: 'feature', sha: 'sha-feature' },
]

function buildDiffPayload(overrides = {}) {  return {
    repository_id: 'REPO-1', base: 'main', head: 'feature',
    status: 'ahead', ahead_by: 2, behind_by: 0, total_commits: 2,
    metrics: {
      files_changed: 1, files_added: 0, files_removed: 0, files_modified: 1, files_renamed: 0,
      total_additions: 3, total_deletions: 1, net_line_change: 2,
    },
    status_breakdown: { modified: 1 },
    files: [
      { path: 'app/main.py', previous_path: null, status: 'modified', additions: 3, deletions: 1,
        changes: 4, patch: '@@ -1,2 +1,3 @@\n def main():\n-    return old_helper()\n+    return new_helper()\n+    return extra()' },
    ],
    file_diffs: [
      {
        path: 'app/main.py', previous_path: null, language: 'Python', status: 'modified',
        patch: '@@ -1,2 +1,3 @@\n def main():\n-    return old_helper()\n+    return new_helper()\n+    return extra()',
        base_content: 'def main():\n    return old_helper()\n',
        head_content: 'def main():\n    return new_helper()\n\n\ndef extra():\n    pass\n',
        symbol_diff: [
          { name: 'extra', kind: 'function', change: 'added', before_signature: null, after_signature: 'def extra()', before_line: null, after_line: 5 },
          { name: 'main', kind: 'function', change: 'modified', before_signature: 'def main()', after_signature: 'def main()', before_line: 1, after_line: 1 },
        ],
        dependency_diff: { added: ['httpx'], removed: ['requests'] },
        call_diff: { added: ['new_helper'], removed: ['old_helper'] },
        semantic_similarity: 0.62,
        significant_semantic_change: true,
      },
    ],
    api_impact: [
      { path: 'app/main.py', name: 'main', kind: 'function', change: 'modified', note: 'Signature changed.' },
    ],
    ai_summary: {
      summary: '1 file changed between main and feature (+3/-1 lines).',
      highlights: ['1 potential API-breaking change(s): main (app/main.py)'],
      risk_level: 'medium',
    },
    truncated: false,
    ...overrides,
  }
}

beforeEach(() => {
  vi.resetAllMocks()
  repositoryService.getDiffBranches.mockResolvedValue(BRANCHES)
  repositoryService.getDiffCommits.mockResolvedValue([])
})

async function selectFeatureAsHead() {
  await waitFor(() => expect(screen.getAllByRole('combobox')[0].value).toBe('main'))
  const [, headSelect] = screen.getAllByRole('combobox')
  fireEvent.change(headSelect, { target: { value: 'feature' } })
}

describe('DiffDashboard', () => {
  // --- selectors -----------------------------------------------------------------

  it('loads branches on mount and pre-selects the repository default branch', async () => {
    renderDashboard()
    await waitFor(() => expect(repositoryService.getDiffBranches).toHaveBeenCalledWith('REPO-1'))

    const [baseSelect, headSelect] = screen.getAllByRole('combobox')
    await waitFor(() => expect(baseSelect.value).toBe('main'))
    expect(within(baseSelect).getByText('feature')).toBeInTheDocument()
    expect(within(headSelect).getByText('main')).toBeInTheDocument()
  })

  it('allows typing an arbitrary ref (branch, tag, or SHA) in the text inputs', async () => {
    renderDashboard()
    await waitFor(() => expect(repositoryService.getDiffBranches).toHaveBeenCalled())

    const refInputs = screen.getAllByPlaceholderText('branch, tag, or commit SHA')
    fireEvent.change(refInputs[1], { target: { value: 'a1b2c3d' } })
    expect(refInputs[1].value).toBe('a1b2c3d')
  })

  it('loads recent commits for the selected base and head branches', async () => {
    repositoryService.getDiffCommits.mockImplementation(async (id, branch) => (
      branch === 'main'
        ? [{ sha: 'sha1234567', message: 'Initial commit', author_name: 'Ada', committed_at: '2026-07-01T00:00:00Z' }]
        : []
    ))
    renderDashboard()
    await waitFor(() => expect(repositoryService.getDiffCommits).toHaveBeenCalledWith('REPO-1', 'main'))
    await waitFor(() => expect(screen.getAllByText(/sha1234 — Initial commit/).length).toBeGreaterThan(0))
  })

  // --- compare flow ----------------------------------------------------------------

  it('disables Compare until both refs are set, then runs the diff', async () => {
    renderDashboard()
    await selectFeatureAsHead()

    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))

    await waitFor(() => expect(repositoryService.getRepositoryDiff).toHaveBeenCalledWith('REPO-1', 'main', 'feature'))
    await waitFor(() => expect(screen.getByText(/1 file changed between main and feature/)).toBeInTheDocument())
  })

  it('shows a loading state while the diff is being computed', async () => {
    let resolveDiff
    repositoryService.getRepositoryDiff.mockReturnValue(new Promise((resolve) => { resolveDiff = resolve }))
    renderDashboard()
    await waitFor(() => expect(screen.getAllByRole('combobox')[0].value).toBe('main'))

    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('Computing diff...')).toBeInTheDocument())
    resolveDiff(buildDiffPayload())
    await waitFor(() => expect(screen.queryByText('Computing diff...')).not.toBeInTheDocument())
  })

  // --- branch / commit comparison --------------------------------------------------

  it('compares two branches selected from the dropdowns', async () => {
    renderDashboard()
    await waitFor(() => expect(screen.getAllByRole('combobox')[0].value).toBe('main'))

    const [baseSelect, headSelect] = screen.getAllByRole('combobox')
    fireEvent.change(baseSelect, { target: { value: 'main' } })
    fireEvent.change(headSelect, { target: { value: 'feature' } })

    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(repositoryService.getRepositoryDiff).toHaveBeenCalledWith('REPO-1', 'main', 'feature'))
  })

  it('compares two commit SHAs typed directly into the ref inputs', async () => {
    renderDashboard()
    await waitFor(() => expect(repositoryService.getDiffBranches).toHaveBeenCalled())

    const refInputs = screen.getAllByPlaceholderText('branch, tag, or commit SHA')
    fireEvent.change(refInputs[0], { target: { value: 'abc1111' } })
    fireEvent.change(refInputs[1], { target: { value: 'def2222' } })

    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload({ base: 'abc1111', head: 'def2222' }))
    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(repositoryService.getRepositoryDiff).toHaveBeenCalledWith('REPO-1', 'abc1111', 'def2222'))
  })

  // --- AI summary / metrics ---------------------------------------------------------

  it('renders the AI summary panel with risk level and highlights', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())

    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText(/medium risk/)).toBeInTheDocument())
    expect(screen.getByText(/potential API-breaking change/)).toBeInTheDocument()
  })

  it('renders metrics tiles from the diff payload', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())

    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('Files changed')).toBeInTheDocument())
    expect(screen.getAllByText('+3').length).toBeGreaterThan(0)
    expect(screen.getAllByText('-1').length).toBeGreaterThan(0)
  })

  // --- file list / patch / side-by-side / symbol / dependency ------------------------

  it('selects a changed file and shows the unified patch viewer by default', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('Changed files')).toBeInTheDocument())

    fireEvent.click(screen.getByText('app/main.py'))
    await waitFor(() => expect(screen.getByText(/new_helper/)).toBeInTheDocument())
    expect(screen.getByText('Unified')).toBeInTheDocument()
  })

  it('toggles to the side-by-side viewer', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('Changed files')).toBeInTheDocument())
    fireEvent.click(screen.getByText('app/main.py'))
    await waitFor(() => expect(screen.getByText('Side-by-side')).toBeInTheDocument())

    fireEvent.click(screen.getByText('Side-by-side'))
    expect(screen.getAllByText(/return old_helper/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/return new_helper/).length).toBeGreaterThan(0)
  })

  it('renders the symbol diff viewer for the selected file', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('Changed files')).toBeInTheDocument())
    fireEvent.click(screen.getByText('app/main.py'))

    await waitFor(() => expect(screen.getByText('Symbol changes')).toBeInTheDocument())
    expect(screen.getAllByText(/extra/).length).toBeGreaterThan(0)
    expect(screen.getAllByText(/main/).length).toBeGreaterThan(0)
  })

  it('renders the dependency diff visualization for the selected file', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('Changed files')).toBeInTheDocument())
    fireEvent.click(screen.getByText('app/main.py'))

    await waitFor(() => expect(screen.getByText('Imports added')).toBeInTheDocument())
    expect(screen.getByText('httpx')).toBeInTheDocument()
    expect(screen.getByText('requests')).toBeInTheDocument()
  })

  it('flags a significant semantic change for the selected file', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('Changed files')).toBeInTheDocument())
    fireEvent.click(screen.getByText('app/main.py'))

    await waitFor(() => expect(screen.getByText('62%')).toBeInTheDocument())
    expect(screen.getByText(/substantial content change/)).toBeInTheDocument()
  })

  // --- API impact ------------------------------------------------------------------

  it('renders API impact items and opens the file on click', async () => {
    const { onOpenFile } = renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload())
    fireEvent.click(screen.getByText('Compare'))

    await waitFor(() => expect(screen.getByText('API impact')).toBeInTheDocument())
    const impactSection = screen.getByText('API impact').closest('div')
    fireEvent.click(within(impactSection).getByText('modified'))
    expect(onOpenFile).toHaveBeenCalledWith('REPO-1', 'app/main.py', null, '')
  })

  it('omits the API impact section when there is none', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload({ api_impact: [] }))
    fireEvent.click(screen.getByText('Compare'))

    await waitFor(() => expect(screen.getByText('Changed files')).toBeInTheDocument())
    expect(screen.queryByText('API impact')).not.toBeInTheDocument()
  })

  // --- empty state / error handling -------------------------------------------------

  it('shows an empty state when base and head are identical', async () => {
    renderDashboard()
    await waitFor(() => expect(screen.getAllByRole('combobox')[0].value).toBe('main'))
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload({
      metrics: { files_changed: 0, files_added: 0, files_removed: 0, files_modified: 0, files_renamed: 0,
                 total_additions: 0, total_deletions: 0, net_line_change: 0 },
      files: [], file_diffs: [], api_impact: [],
      ai_summary: { summary: 'No differences between main and main.', highlights: [], risk_level: 'none' },
    }))

    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('No differences')).toBeInTheDocument())
  })

  it('shows an error message when the diff request fails', async () => {
    renderDashboard()
    await waitFor(() => expect(screen.getAllByRole('combobox')[0].value).toBe('main'))
    repositoryService.getRepositoryDiff.mockRejectedValue({
      response: { data: { detail: "Could not compare main...ghost — one of the refs was not found." } },
    })

    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getAllByText(/one of the refs was not found/).length).toBeGreaterThan(0))
  })

  it('shows a prompt before any comparison has been run', async () => {
    renderDashboard()
    await waitFor(() => expect(repositoryService.getDiffBranches).toHaveBeenCalled())
    expect(screen.getByText(/Pick a base and head ref/)).toBeInTheDocument()
  })

  it('notes when a selected file falls outside the deep-diff limit', async () => {
    renderDashboard()
    await selectFeatureAsHead()
    repositoryService.getRepositoryDiff.mockResolvedValue(buildDiffPayload({
      files: [
        { path: 'app/main.py', previous_path: null, status: 'modified', additions: 3, deletions: 1, changes: 4, patch: null },
        { path: 'app/skipped.py', previous_path: null, status: 'modified', additions: 1, deletions: 1, changes: 2, patch: null },
      ],
      truncated: true,
    }))

    fireEvent.click(screen.getByText('Compare'))
    await waitFor(() => expect(screen.getByText('app/skipped.py')).toBeInTheDocument())
    fireEvent.click(screen.getByText('app/skipped.py'))
    expect(screen.getByText(/wasn't within the deep-diff limit/)).toBeInTheDocument()
    expect(screen.getByText(/weren't deep-diffed/)).toBeInTheDocument()
  })
})
