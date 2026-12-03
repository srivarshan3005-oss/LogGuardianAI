import { render, screen, fireEvent } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import WebsiteBuilderPage from '../WebsiteBuilderPage'
import api from '../../api/api'

vi.mock('../../api/api', () => ({ default: { post: vi.fn(), get: vi.fn() } }))

const files = [{ path: 'index.html', bytes: 10, content: '<html><head><link rel="stylesheet" href="styles.css"></head><body>Hi</body></html>' },
  { path: 'styles.css', bytes: 5, content: 'body{}' }]

async function fill() {
  fireEvent.change(screen.getByLabelText('Site title'), { target: { value: 'Acme' } })
  fireEvent.change(screen.getByLabelText('Page 1 section 1 heading'), { target: { value: 'Welcome' } })
}

describe('WebsiteBuilderPage', () => {
  beforeEach(() => { vi.clearAllMocks(); api.get.mockResolvedValue({ data: { vite_react_build: { available: true, vite: '8.4.0', react: '19.3.1', node: 'v22', network_isolation: true } } }) })

  it('sends the exact spec and shows validation plus a sandboxed preview', async () => {
    api.post.mockResolvedValue({ data: { files, validation: { valid: true, problems: [], checks: ['html tag balance'] } } })
    render(<WebsiteBuilderPage />)
    await fill()
    fireEvent.click(screen.getByRole('button', { name: 'Generate and validate' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Validated')
    const [url, body] = api.post.mock.calls[0]
    expect(url).toBe('/v1/website-builder/generate')
    expect(body.site_title).toBe('Acme')
    expect(body.pages[0].sections[0].heading).toBe('Welcome')
    const frame = screen.getByTitle('Site preview')
    expect(frame.getAttribute('sandbox')).toBe('')
    expect(screen.getByRole('button', { name: 'Download site.zip' })).toBeEnabled()
  })

  it('does not offer download when validation fails', async () => {
    api.post.mockResolvedValue({ data: { files, validation: { valid: false, problems: ['index.html: broken internal link (x)'], checks: [] } } })
    render(<WebsiteBuilderPage />)
    await fill()
    fireEvent.click(screen.getByRole('button', { name: 'Generate and validate' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Validation failed')
    expect(screen.getByRole('button', { name: 'Download site.zip' })).toBeDisabled()
  })

  it('surfaces API validation errors', async () => {
    api.post.mockRejectedValue({ response: { data: { detail: [{ msg: 'theme must be one of' }] } } })
    render(<WebsiteBuilderPage />)
    await fill()
    fireEvent.click(screen.getByRole('button', { name: 'Generate and validate' }))
    expect(await screen.findByText('theme must be one of')).toBeInTheDocument()
  })

  it('adds and removes pages within limits', async () => {
    render(<WebsiteBuilderPage />)
    fireEvent.click(screen.getByRole('button', { name: 'Add page' }))
    expect(screen.getByLabelText('Page 2 title')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Remove page 2' }))
    expect(screen.queryByLabelText('Page 2 title')).not.toBeInTheDocument()
  })

  it('AI draft fills the form only when the model output passed validation', async () => {
    api.post.mockResolvedValue({ data: { available: true, valid: true, provider: 'ollama', model: 'm', note: 'AI-drafted content.',
      spec: { site_title: 'Bakery', tagline: '', theme: 'dark', pages: [{ slug: 'home', title: 'Home', sections: [{ heading: 'Welcome', body: 'Fresh bread.', bullets: [] }] }] } } })
    render(<WebsiteBuilderPage />)
    fireEvent.change(screen.getByLabelText(/Describe the site/), { target: { value: 'a bakery' } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(await screen.findByText(/Draft loaded into the form/)).toBeInTheDocument()
    expect(screen.getByLabelText('Site title')).toHaveValue('Bakery')
    expect(screen.getByLabelText('Page 1 section 1 heading')).toHaveValue('Welcome')
    expect(api.post.mock.calls[0]).toEqual(['/v1/website-builder/draft', { prompt: 'a bakery' }])
  })

  it('a rejected AI draft fills nothing and shows why', async () => {
    api.post.mockResolvedValue({ data: { available: true, valid: false, errors: ['theme: must be one of'] } })
    render(<WebsiteBuilderPage />)
    fireEvent.change(screen.getByLabelText(/Describe the site/), { target: { value: 'a bakery' } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(await screen.findByText(/rejected by validation/)).toHaveTextContent('theme: must be one of')
    expect(screen.getByLabelText('Site title')).toHaveValue('')
  })

  it('unavailable AI says so without touching the form', async () => {
    api.post.mockResolvedValue({ data: { available: false, reason: 'No AI provider is available.' } })
    render(<WebsiteBuilderPage />)
    fireEvent.change(screen.getByLabelText(/Describe the site/), { target: { value: 'a bakery' } })
    fireEvent.click(screen.getByRole('button', { name: 'Draft with AI' }))
    expect(await screen.findByText(/AI draft unavailable: No AI provider is available/)).toBeInTheDocument()
  })

  it('runs the real build and reports validation and files; build is disabled when the toolchain is missing', async () => {
    api.post.mockResolvedValue({ data: { files: [{ path: 'index.html', bytes: 900 }, { path: 'assets/main.js', bytes: 2000 }],
      validation: { valid: true, problems: [] }, build: { bytes: 2900, duration_ms: 310 }, method: 'Vite + React production build.' } })
    render(<WebsiteBuilderPage />)
    await fill()
    expect(await screen.findByText(/Vite build ready \(Vite 8\.4\.0, React 19\.3\.1/)).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: 'Build with Vite + React' }))
    expect(await screen.findByRole('status')).toHaveTextContent('Built and validated')
    expect(api.post.mock.calls[0][0]).toBe('/v1/website-builder/build')
    expect(screen.getByLabelText('Built files')).toHaveTextContent('assets/main.js')
  })

  it('disables the Vite build and explains why when the toolchain is not installed', async () => {
    api.get.mockResolvedValue({ data: { vite_react_build: { available: false, reason: 'Build toolchain not installed.' } } })
    render(<WebsiteBuilderPage />)
    await fill()
    expect(await screen.findByText(/Vite build unavailable: Build toolchain not installed/)).toBeInTheDocument()
    expect(screen.getByRole('button', { name: 'Build with Vite + React' })).toBeDisabled()
  })
})
