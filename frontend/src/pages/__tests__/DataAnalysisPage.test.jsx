import { render, screen, waitFor, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import DataAnalysisPage from '../DataAnalysisPage'
import api from '../../api/api'

vi.mock('../../api/api', () => ({ default: { post: vi.fn() } }))

const RESULT = {
  filename: 't.csv', rows: 3, columns_count: 2, duplicate_rows: 0, warnings: ['Decoded as Latin-1.'],
  findings: [{ severity: 'warning', kind: 'high_missing', message: "'y' is 33% missing" }],
  columns: [{ name: 'x', type: 'numeric', missing: 0, missing_pct: 0, unique: 3, stats: { min: 1, max: 3, mean: 2, median: 2 } }],
  correlations: [{ x: 'x', y: 'y', pearson_r: 1, n: 3 }],
  charts: [{ type: 'histogram', column: 'x', bins: [{ start: 1, end: 2, count: 2 }, { start: 2, end: 3, count: 1 }] }],
}

describe('DataAnalysisPage', () => {
  beforeEach(() => vi.clearAllMocks())

  it('shows an empty state and disables Analyse until a file is chosen', () => {
    render(<DataAnalysisPage />)
    expect(screen.getByText('No data analysed yet')).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Analyse' })).toBeDisabled()
  })

  it('uploads the file and renders computed results from the API', async () => {
    api.post.mockResolvedValue({ data: RESULT })
    render(<DataAnalysisPage />)
    fireEvent.change(screen.getByLabelText(/CSV, TSV or XLSX/), { target: { files: [new File(['x\n1\n2\n3\n'], 't.csv', { type: 'text/csv' })] } })
    fireEvent.click(screen.getByRole('button', { name: 'Analyse' }))
    expect(await screen.findByText(/3 rows, 2 columns/)).toBeInTheDocument()
    expect(api.post.mock.calls[0][0]).toBe('/v1/data-analysis/analyze')
    expect(screen.getByText("'y' is 33% missing")).toBeInTheDocument()
    expect(screen.getByText('Decoded as Latin-1.')).toBeInTheDocument()
    expect(screen.getByText('x ↔ y: 1 (n=3)')).toBeInTheDocument()
    expect(screen.getByLabelText('Histogram of x')).toBeInTheDocument()
  })

  it('shows the server error instead of a false success', async () => {
    api.post.mockRejectedValue({ response: { data: { detail: 'Unsupported file type.' } } })
    render(<DataAnalysisPage />)
    fireEvent.change(screen.getByLabelText(/CSV, TSV or XLSX/), { target: { files: [new File(['x'], 't.csv')] } })
    fireEvent.click(screen.getByRole('button', { name: 'Analyse' }))
    expect(await screen.findByText('Unsupported file type.')).toBeInTheDocument()
    await waitFor(() => expect(screen.queryByText(/rows,/)).not.toBeInTheDocument())
  })

  async function analysed() {
    api.post.mockResolvedValueOnce({ data: RESULT })
    render(<DataAnalysisPage />)
    fireEvent.change(screen.getByLabelText(/CSV, TSV or XLSX/), { target: { files: [new File(['x\n1\n'], 't.csv', { type: 'text/csv' })] } })
    fireEvent.click(screen.getByRole('button', { name: 'Analyse' }))
    await screen.findByText(/3 rows, 2 columns/)
  }

  it('AI explanation is opt-in: nothing is sent to /interpret until the button is pressed', async () => {
    await analysed()
    expect(api.post.mock.calls.every((c) => c[0] !== '/v1/data-analysis/interpret')).toBe(true)
    expect(screen.getByText(/never your rows/)).toBeInTheDocument()
  })

  it('shows the explanation, provider, and a warning listing figures not in the computed results', async () => {
    await analysed()
    api.post.mockResolvedValueOnce({ data: { analysis: RESULT, interpretation: {
      available: true, text: 'The mean is 2 and sales rose 912%.', provider: 'ollama', model: 'llama3.2', external: false,
      sent_value_samples: false, disclaimer: 'AI-written explanation.', grounding: { figures_checked: 2, unverified_figures: ['912'], all_figures_traceable: false } } } })
    fireEvent.change(screen.getByLabelText('Question (optional)'), { target: { value: 'what now?' } })
    fireEvent.click(screen.getByRole('button', { name: 'Explain results' }))
    expect(await screen.findByRole('alert')).toHaveTextContent('912')
    expect(screen.getByText(/ollama · llama3.2 · local model · no row values sent/)).toBeInTheDocument()
    const call = api.post.mock.calls.find((c) => c[0] === '/v1/data-analysis/interpret')
    expect(call[1].get('question')).toBe('what now?')
    expect(call[1].get('include_value_samples')).toBe('false')
    expect(screen.getByText('AI-written explanation.')).toBeInTheDocument()
  })

  it('says so when no model is available and leaves the computed analysis in place', async () => {
    await analysed()
    api.post.mockResolvedValueOnce({ data: { analysis: RESULT, interpretation: { available: false, reason: 'No AI provider is available.' } } })
    fireEvent.click(screen.getByRole('button', { name: 'Explain results' }))
    expect(await screen.findByRole('status')).toHaveTextContent('No AI provider is available.')
    expect(screen.getByText(/3 rows, 2 columns/)).toBeInTheDocument()
  })

  it('sends example values only when the box is ticked', async () => {
    await analysed()
    api.post.mockResolvedValueOnce({ data: { analysis: RESULT, interpretation: { available: false, reason: 'x' } } })
    fireEvent.click(screen.getByLabelText('Also send example category values'))
    fireEvent.click(screen.getByRole('button', { name: 'Explain results' }))
    await waitFor(() => expect(api.post.mock.calls.some((c) => c[0] === '/v1/data-analysis/interpret')).toBe(true))
    expect(api.post.mock.calls.find((c) => c[0] === '/v1/data-analysis/interpret')[1].get('include_value_samples')).toBe('true')
  })
})
