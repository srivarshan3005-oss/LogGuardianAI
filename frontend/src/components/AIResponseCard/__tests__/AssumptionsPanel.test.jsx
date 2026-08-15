import { render, screen } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import { AssumptionsPanel, LimitationsPanel } from '../AssumptionsPanel'

describe('AssumptionsPanel', () => {
  it('renders nothing when empty', () => {
    const { container } = render(<AssumptionsPanel assumptions={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('lists each assumption', () => {
    render(<AssumptionsPanel assumptions={['Assumption A', 'Assumption B']} />)
    expect(screen.getByText('Assumptions')).toBeInTheDocument()
    expect(screen.getByText('Assumption A')).toBeInTheDocument()
    expect(screen.getByText('Assumption B')).toBeInTheDocument()
  })
})

describe('LimitationsPanel', () => {
  it('renders nothing when empty', () => {
    const { container } = render(<LimitationsPanel limitations={[]} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('lists each limitation', () => {
    render(<LimitationsPanel limitations={['No stack trace available']} />)
    expect(screen.getByText('Limitations')).toBeInTheDocument()
    expect(screen.getByText('No stack trace available')).toBeInTheDocument()
  })
})
