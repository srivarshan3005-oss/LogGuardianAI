import { render, screen } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import EvidenceList from '../EvidenceList'

describe('EvidenceList', () => {
  it('renders nothing when evidence is empty', () => {
    const { container } = render(<EvidenceList evidence={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders nothing when evidence is undefined', () => {
    const { container } = render(<EvidenceList />)
    expect(container).toBeEmptyDOMElement()
  })

  it('renders each evidence item with kind and excerpt', () => {
    render(
      <EvidenceList
        evidence={[
          { kind: 'log', reference: 'log-123', excerpt: 'OutOfMemoryError: heap exceeded' },
          { kind: 'incident', reference: 'INC-456', excerpt: '' },
        ]}
      />
    )
    expect(screen.getByText('Evidence')).toBeInTheDocument()
    expect(screen.getByText('OutOfMemoryError: heap exceeded')).toBeInTheDocument()
    expect(screen.getByText(/log-123/)).toBeInTheDocument()
    expect(screen.getByText(/INC-456/)).toBeInTheDocument()
  })
})
