import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi } from 'vitest'
import ModelSelector from '../ModelSelector'

vi.mock('../../../hooks/useTheme', () => ({ useTheme: () => ({ theme: 'dark' }) }))

const catalog = {
  auto_order: ['ollama', 'claude', 'openai'],
  providers: [
    { name: 'ollama', label: 'Ollama (local)', kind: 'local', available: true, default_model: 'llama3.2', models: [{ id: 'llama3.2', label: 'llama3.2' }, { id: 'qwen2.5:7b', label: 'qwen2.5:7b' }] },
    { name: 'claude', label: 'Anthropic Claude', kind: 'external', available: false, reason: 'Not configured', default_model: 'c1', models: [] },
    { name: 'openai', label: 'OpenAI', kind: 'external', available: true, default_model: 'g1', models: [{ id: 'g1', label: 'g1' }] },
  ],
}
const auto = { provider: 'auto', model: '', fallback: false }

describe('ModelSelector', () => {
  it('defaults to Auto and shows the order of providers that are actually available', () => {
    render(<ModelSelector catalog={catalog} value={auto} onChange={vi.fn()} />)
    expect(screen.getByLabelText('Provider')).toHaveValue('auto')
    expect(screen.getByText(/ollama → openai/)).toBeInTheDocument()
    expect(screen.queryByLabelText('Model')).toBeNull()
  })

  it('disables unavailable providers and labels local ones', () => {
    render(<ModelSelector catalog={catalog} value={auto} onChange={vi.fn()} />)
    expect(screen.getByRole('option', { name: /Anthropic Claude.*unavailable/ })).toBeDisabled()
    expect(screen.getByRole('option', { name: /Ollama \(local\) \(local\)/ })).toBeEnabled()
  })

  it('choosing a provider resets model/fallback and reports it', () => {
    const onChange = vi.fn()
    render(<ModelSelector catalog={catalog} value={{ provider: 'openai', model: 'g1', fallback: true }} onChange={onChange} />)
    fireEvent.change(screen.getByLabelText('Provider'), { target: { value: 'ollama' } })
    expect(onChange).toHaveBeenCalledWith({ provider: 'ollama', model: '', fallback: false })
  })

  it('shows the model field with suggestions, default placeholder and the fallback toggle', () => {
    const onChange = vi.fn()
    const { container } = render(<ModelSelector catalog={catalog} value={{ provider: 'ollama', model: '', fallback: false }} onChange={onChange} />)
    const model = screen.getByLabelText('Model')
    expect(model).toHaveAttribute('placeholder', 'llama3.2')
    expect([...container.querySelectorAll('datalist option')].map((o) => o.value)).toEqual(['llama3.2', 'qwen2.5:7b'])
    fireEvent.change(model, { target: { value: ' qwen2.5:7b ' } })
    expect(onChange).toHaveBeenLastCalledWith({ provider: 'ollama', model: 'qwen2.5:7b', fallback: false })
    fireEvent.click(screen.getByLabelText('Fall back if it fails'))
    expect(onChange).toHaveBeenLastCalledWith({ provider: 'ollama', model: '', fallback: true })
  })

  it('renders safely before the catalog has loaded', () => {
    render(<ModelSelector catalog={null} value={auto} onChange={vi.fn()} />)
    expect(screen.getByLabelText('Provider')).toBeInTheDocument()
  })
})
