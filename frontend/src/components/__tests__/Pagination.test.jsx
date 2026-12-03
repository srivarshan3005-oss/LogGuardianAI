import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import Pagination from '../Pagination'

describe('Pagination', () => {
  it('renders nothing when everything fits on one page', () => {
    const { container } = render(<Pagination page={0} pageSize={40} total={10} onPageChange={() => {}} />)
    expect(container).toBeEmptyDOMElement()
  })

  it('shows the correct range and page count', () => {
    render(<Pagination page={0} pageSize={40} total={95} onPageChange={() => {}} />)
    expect(screen.getByText('1-40 of 95')).toBeInTheDocument()
    expect(screen.getByText('1 / 3')).toBeInTheDocument()
  })

  it('shows the correct range on a later page', () => {
    render(<Pagination page={1} pageSize={40} total={95} onPageChange={() => {}} />)
    expect(screen.getByText('41-80 of 95')).toBeInTheDocument()
  })

  it('disables previous on the first page', () => {
    render(<Pagination page={0} pageSize={40} total={95} onPageChange={() => {}} />)
    const buttons = screen.getAllByRole('button')
    expect(buttons[0]).toBeDisabled()
    expect(buttons[1]).not.toBeDisabled()
  })

  it('disables next on the last page', () => {
    render(<Pagination page={2} pageSize={40} total={95} onPageChange={() => {}} />)
    const buttons = screen.getAllByRole('button')
    expect(buttons[0]).not.toBeDisabled()
    expect(buttons[1]).toBeDisabled()
  })

  it('calls onPageChange with the next page number', () => {
    const onPageChange = vi.fn()
    render(<Pagination page={0} pageSize={40} total={95} onPageChange={onPageChange} />)
    fireEvent.click(screen.getAllByRole('button')[1])
    expect(onPageChange).toHaveBeenCalledWith(1)
  })

  it('calls onPageChange with the previous page number', () => {
    const onPageChange = vi.fn()
    render(<Pagination page={1} pageSize={40} total={95} onPageChange={onPageChange} />)
    fireEvent.click(screen.getAllByRole('button')[0])
    expect(onPageChange).toHaveBeenCalledWith(0)
  })
})
