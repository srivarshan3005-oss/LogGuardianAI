import { render, screen } from '@testing-library/react'
import { describe, it, expect } from 'vitest'
import ConfidenceMeter from '../ConfidenceMeter'

describe('ConfidenceMeter', () => {
  it('renders the numeric score', () => {
    render(<ConfidenceMeter score={82} />)
    expect(screen.getByText('82%')).toBeInTheDocument()
  })

  it('clamps scores above 100', () => {
    render(<ConfidenceMeter score={150} />)
    expect(screen.getByText('100%')).toBeInTheDocument()
  })

  it('clamps negative scores to 0', () => {
    render(<ConfidenceMeter score={-10} />)
    expect(screen.getByText('0%')).toBeInTheDocument()
  })

  it('defaults to 0 when score is undefined', () => {
    render(<ConfidenceMeter />)
    expect(screen.getByText('0%')).toBeInTheDocument()
  })
})
