import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import ConfigForm from '../ConfigForm'

const schema = { type: 'object', required: ['region'], properties: {
  region: { type: 'string', title: 'Region' }, limit: { type: 'integer', title: 'Limit' }, verbose: { type: 'boolean', title: 'Verbose' },
  tags: { type: 'array', items: { type: 'string' }, title: 'Tags' }, token: { type: 'string', title: 'API token', secret: true } } }

describe('ConfigForm', () => {
  it('builds correctly typed values and never renders an input for secret properties', () => {
    const onSave = vi.fn()
    render(<ConfigForm schema={schema} config={{}} onSave={onSave} />)
    expect(screen.queryByLabelText('API token')).toBeNull()
    expect(screen.getByText(/Secret values are not supported/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText('Region *'), { target: { value: 'eu' } })
    fireEvent.change(screen.getByLabelText('Limit'), { target: { value: '5' } })
    fireEvent.change(screen.getByLabelText('Tags'), { target: { value: 'a, b' } })
    fireEvent.click(screen.getByLabelText('Verbose'))
    fireEvent.click(screen.getByRole('button', { name: 'Save configuration' }))
    expect(onSave).toHaveBeenCalledWith({ region: 'eu', limit: 5, verbose: true, tags: ['a', 'b'] })
  })
  it('blocks a missing required value locally', () => {
    const onSave = vi.fn()
    render(<ConfigForm schema={schema} config={{}} onSave={onSave} />)
    fireEvent.click(screen.getByRole('button', { name: 'Save configuration' }))
    expect(screen.getByRole('alert')).toHaveTextContent('Region is required.')
    expect(onSave).not.toHaveBeenCalled()
  })
  it('is read-only when disabled and says so for a plugin without a schema', () => {
    const { rerender } = render(<ConfigForm schema={schema} config={{ region: 'eu' }} disabled onSave={() => {}} />)
    expect(screen.getByLabelText('Region *')).toBeDisabled()
    expect(screen.getByRole('button', { name: 'Save configuration' })).toBeDisabled()
    rerender(<ConfigForm schema={null} config={{}} onSave={() => {}} />)
    expect(screen.getByText(/declares no configuration/)).toBeInTheDocument()
  })
})
