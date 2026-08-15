import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import PredictionDashboard from '../PredictionDashboard'

function buildPrediction(overrides = {}) {
  return {
    repository_id: 'REPO-1',
    repository_risk: {
      score: 42.5, severity: 'medium',
      factors: [{ factor: 'inverse_quality_score', detail: 'repository quality score is 70 (B)', points: 10 }],
      note: null, disclaimer: 'Heuristic estimate derived from commit churn, code complexity, and dependency signals.',
    },
    file_risks: [
      { file_id: 'f1', path: 'app/risky.py', language: 'Python', risk_score: 70, failure_probability: 82.5,
        severity: 'critical', confidence: 85, complexity_score: 25, commit_count: 5, dependents: 2,
        bugfix_commit_ratio: 0.6, churn_trend: 'accelerating', factors: [] },
    ],
    module_risks: [
      { module: 'app', file_count: 1, average_risk_score: 82.5, severity: 'critical', total_commits: 5,
        highest_risk_file: 'app/risky.py', highest_risk_score: 82.5 },
    ],
    predicted_incidents: [
      { file_id: 'f1', path: 'app/risky.py', language: 'Python', risk_score: 70, failure_probability: 82.5,
        severity: 'critical', confidence: 85, predicted_window: 'elevated near-term risk (recent commit activity is accelerating)',
        root_cause_factors: [{ factor: 'bugfix_commit_ratio', detail: '60% of its commits look like fixes', points: 12 }],
        recommended_actions: ['Prioritize regression tests — a large share of this file\'s history is fix-shaped commits.'] },
    ],
    hotspot_predictions: {
      hotspots: [{ file_id: 'f1', path: 'app/risky.py', language: 'Python', complexity_score: 25, commit_count: 5,
        dependents: 2, risk_score: 70, trend: 'accelerating', recent_commit_count: 5, prior_commit_count: 1 }],
      commit_data_available: true,
    },
    dependency_risks: [
      { file_id: 'f1', path: 'app/risky.py', dependents: 2, risk_score: 82.5, dependency_risk_score: 99.0 },
    ],
    trends: {
      commit_activity: [
        { period_start: '2026-07-06T00:00:00', commit_count: 1, bugfix_commit_count: 0 },
        { period_start: '2026-07-13T00:00:00', commit_count: 4, bugfix_commit_count: 3 },
      ],
      commit_data_available: true,
      contributor_trend: [],
      accelerating_files: [{ file_id: 'f1', path: 'app/risky.py', risk_score: 70, trend: 'accelerating' }],
    },
    security_findings: [
      { file_id: 'f1', path: 'app/risky.py', pattern: 'hardcoded_secret', description: 'String literal assigned to a variable named like a credential', line_number: 2 },
    ],
    recommendations: [
      { category: 'security', severity: 'high', title: '1 potential security-risk pattern(s) detected',
        description: 'Verify each manually.', related_paths: ['app/risky.py'] },
    ],
    disclaimer: 'Heuristic estimate derived from commit churn, code complexity, and dependency signals.',
    ...overrides,
  }
}

function renderDashboard(props = {}) {
  const onOpenFile = vi.fn()
  const onRefresh = vi.fn()
  const utils = render(
    <PredictionDashboard
      prediction={buildPrediction()} loading={false} repoId="REPO-1"
      onOpenFile={onOpenFile} onRefresh={onRefresh} refreshing={false}
      {...props}
    />
  )
  return { ...utils, onOpenFile, onRefresh }
}

describe('PredictionDashboard', () => {
  it('shows a loading state while predictions are being computed', () => {
    render(<PredictionDashboard prediction={null} loading repoId="REPO-1" onOpenFile={vi.fn()} />)
    expect(screen.getByText(/predicting incident risk/i)).toBeInTheDocument()
  })

  it('renders nothing when there is no prediction and not loading', () => {
    const { container } = render(<PredictionDashboard prediction={null} loading={false} repoId="REPO-1" onOpenFile={vi.fn()} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows an empty state when the repository has no indexed files', () => {
    renderDashboard({
      prediction: buildPrediction({
        repository_risk: { score: 0, severity: 'low', factors: [], note: 'No indexed files yet — sync the repository first.', disclaimer: 'x' },
      }),
    })
    expect(screen.getAllByText(/no indexed files yet/i).length).toBeGreaterThan(0)
  })

  it('renders the repository risk score and severity', () => {
    renderDashboard()
    expect(screen.getByText('42.5')).toBeInTheDocument()
    expect(screen.getByText('medium')).toBeInTheDocument()
  })

  it('renders predicted incidents with recommended actions', () => {
    renderDashboard()
    expect(screen.getAllByText('app/risky.py').length).toBeGreaterThan(0)
    expect(screen.getByText(/prioritize regression tests/i)).toBeInTheDocument()
  })

  it('opens a file when a risky file entry is clicked', () => {
    const { onOpenFile } = renderDashboard()
    fireEvent.click(screen.getAllByText('app/risky.py')[0])
    expect(onOpenFile).toHaveBeenCalledWith('REPO-1', 'app/risky.py', null, '')
  })

  it('renders security findings with a manual-verification note', () => {
    renderDashboard()
    expect(screen.getByText(/string literal assigned to a variable named like a credential/i)).toBeInTheDocument()
    expect(screen.getByText(/not a confirmed vulnerability/i)).toBeInTheDocument()
  })

  it('renders recommendations grouped by category', () => {
    renderDashboard()
    expect(screen.getByText(/potential security-risk pattern/i)).toBeInTheDocument()
    expect(screen.getByText('security')).toBeInTheDocument()
  })

  it('shows a message instead of a trend chart when no commit history is cached', () => {
    renderDashboard({
      prediction: buildPrediction({ trends: { commit_activity: [], commit_data_available: false, contributor_trend: [], accelerating_files: [] } }),
    })
    expect(screen.getByText(/no commit history cached yet/i)).toBeInTheDocument()
  })

  it('calls onRefresh when the refresh button is clicked', () => {
    const { onRefresh } = renderDashboard()
    fireEvent.click(screen.getByRole('button', { name: /refresh/i }))
    expect(onRefresh).toHaveBeenCalled()
  })
})
