import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import AIResponseCard from '../index'

const fullResponse = {
  root_cause: 'Unbounded in-memory cache growth',
  severity: 'FATAL',
  business_impact: 'Checkout unavailable for ~12 minutes',
  technical_impact: 'order-service pods OOM-killed and restarted',
  affected_services: ['order-service'],
  fix: 'Add a bounded LRU eviction policy to the cache',
  code_suggestion: 'cache = LRUCache(max_size=10_000)',
  prevention: 'Add cache size alerting before it reaches capacity',
  recovery_steps: [],
  eta: '20-30 min',
  estimated_fix_time: '20-30 min',
  confidence: 87,
  source: 'ai',
  provider: 'claude',
  difficulty_level: 'moderate',
  what_happened: 'order-service crashed with OutOfMemoryError repeatedly.',
  why_it_happened: 'The response cache grew without bound under sustained load.',
  reasoning_summary: 'Correlated repeated OOM events with cache size growth in the same window.',
  assumptions: ['No manual cache clearing occurred during the incident window.'],
  limitations: ['Heap dump was not available for direct verification.'],
  alternative_fixes: ['Increase pod memory limits as a stopgap'],
  related_incidents: ['INC-abc123'],
  related_documentation: ['runbooks/cache-tuning.md'],
  evidence: [{ kind: 'log', reference: 'log-1', excerpt: 'OutOfMemoryError: heap space exceeded' }],
}

describe('AIResponseCard', () => {
  it('renders nothing when response is missing', () => {
    const { container } = render(<AIResponseCard response={null} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders the core fields by default', () => {
    render(<AIResponseCard response={fullResponse} />)
    expect(screen.getByText('Unbounded in-memory cache growth')).toBeInTheDocument()
    expect(screen.getByText('Add a bounded LRU eviction policy to the cache')).toBeInTheDocument()
    expect(screen.getByText('Checkout unavailable for ~12 minutes')).toBeInTheDocument()
    expect(screen.getByText('AI-generated')).toBeInTheDocument()
    expect(screen.getByText('Claude')).toBeInTheDocument()
  })

  it('hides reasoning/evidence/assumptions until expanded', () => {
    render(<AIResponseCard response={fullResponse} />)
    expect(screen.queryByText('OutOfMemoryError: heap space exceeded')).not.toBeInTheDocument()

    fireEvent.click(screen.getByText('Show reasoning, evidence & limitations'))

    expect(screen.getByText('OutOfMemoryError: heap space exceeded')).toBeInTheDocument()
    expect(screen.getByText('No manual cache clearing occurred during the incident window.')).toBeInTheDocument()
    expect(screen.getByText('Heap dump was not available for direct verification.')).toBeInTheDocument()
  })

  it('renders related incidents and documentation', () => {
    render(<AIResponseCard response={fullResponse} />)
    expect(screen.getByText('INC-abc123')).toBeInTheDocument()
    expect(screen.getByText('runbooks/cache-tuning.md')).toBeInTheDocument()
  })

  it('does not render the reasoning toggle when there is nothing to show', () => {
    const minimal = { ...fullResponse, what_happened: '', why_it_happened: '', reasoning_summary: '', evidence: [], assumptions: [], limitations: [] }
    render(<AIResponseCard response={minimal} />)
    expect(screen.queryByText('Show reasoning, evidence & limitations')).not.toBeInTheDocument()
  })
})
