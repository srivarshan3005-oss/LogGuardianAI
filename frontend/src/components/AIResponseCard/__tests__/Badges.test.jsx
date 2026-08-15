import { render, screen } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import { ProviderBadge, SourceIndicator, DifficultyIndicator, EstimatedFixTime } from '../Badges'

describe('ProviderBadge', () => {
  it('renders known provider label', () => {
    render(<ProviderBadge provider="claude" />)
    expect(screen.getByText('Claude')).toBeInTheDocument()
  })

  it('falls back to raw provider name for unknown providers', () => {
    render(<ProviderBadge provider="future-provider" />)
    expect(screen.getByText('future-provider')).toBeInTheDocument()
  })
})

describe('SourceIndicator', () => {
  it('shows AI-generated for ai source', () => {
    render(<SourceIndicator source="ai" />)
    expect(screen.getByText('AI-generated')).toBeInTheDocument()
  })

  it('shows Heuristic for heuristic source', () => {
    render(<SourceIndicator source="heuristic" />)
    expect(screen.getByText('Heuristic')).toBeInTheDocument()
  })
})

describe('DifficultyIndicator', () => {
  it('renders the difficulty label', () => {
    render(<DifficultyIndicator level="hard" />)
    expect(screen.getByText('hard')).toBeInTheDocument()
  })

  it('defaults to moderate when no level given', () => {
    render(<DifficultyIndicator />)
    expect(screen.getByText('moderate')).toBeInTheDocument()
  })
})

describe('EstimatedFixTime', () => {
  it('renders the given time', () => {
    render(<EstimatedFixTime time="15-30 min" />)
    expect(screen.getByText('15-30 min')).toBeInTheDocument()
  })

  it('renders nothing when time is falsy', () => {
    const { container } = render(<EstimatedFixTime time="" />)
    expect(container).toBeEmptyDOMElement()
  })
})
