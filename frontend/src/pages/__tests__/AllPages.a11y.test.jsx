/**
 * Accessibility audit (axe-core, jsdom) over every routable page.
 *
 * WHAT THIS PROVES: markup-level WCAG checks axe can do without a layout engine - accessible names, labels, roles,
 * ARIA validity, heading/landmark structure, table headers, duplicate ids - on the states a page renders with
 *   (a) its API calls failing (error state) and (b) its API calls returning empty data (empty state).
 * WHAT IT DOES NOT PROVE (NOT VERIFIED): colour contrast, focus order/visibility, keyboard traps, zoom/reflow,
 * screen-reader behaviour, and populated states of pages not covered by a dedicated test. jsdom has no layout engine.
 */
import { render, waitFor } from '@testing-library/react'
import axe from 'axe-core'
import { describe, it, expect, vi } from 'vitest'
import { MemoryRouter } from 'react-router-dom'
import { ThemeProvider } from '../../context/ThemeContext'
import { ToastProvider } from '../../context/ToastContext'

const mode = vi.hoisted(() => ({ value: 'error' }))
// These pages read an OBJECT from their endpoints; an empty array is not a realistic "empty" response for them.
const objectShaped = vi.hoisted(() => ({ current: false }))
const respond = vi.hoisted(() => () => (mode.value === 'error'
  ? Promise.reject({ response: { status: 500, data: { detail: 'Service unavailable' } }, message: 'Network Error' })
  : Promise.resolve({ data: objectShaped.current ? {} : [], status: 200 })))
const client = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), put: vi.fn(), patch: vi.fn(), delete: vi.fn(),
  interceptors: { request: { use: vi.fn() }, response: { use: vi.fn() } }, defaults: { headers: { common: {} } } }))
vi.mock('../../api/api', () => ({ default: client, API_URL: 'http://x' }))
vi.mock('../../api/apiClient', () => ({ default: client }))
vi.mock('../../hooks/useAuth', () => ({ useAuth: () => ({ user: { id: 'u1', username: 'tester', email: 't@example.com', role: 'admin', organization_id: 'o1' },
  role: 'admin', isAdmin: true, isAuthenticated: true, loading: false, login: vi.fn(), logout: vi.fn(), register: vi.fn(), refresh: vi.fn() }) }))
vi.mock('../../hooks/useNotificationContext', () => ({ useNotificationContext: () => ({ notifications: [], unreadCount: 0, markRead: vi.fn(), markAllRead: vi.fn(), refresh: vi.fn() }) }))
vi.mock('../../hooks/useNotifications', () => ({ useNotifications: () => ({ notifications: [], unreadCount: 0, markRead: vi.fn(), markAllRead: vi.fn(), refresh: vi.fn() }) }))
vi.mock('../../hooks/usePreferences', () => ({ usePreferences: () => ({ preferences: {}, updatePreference: vi.fn(), setPreference: vi.fn(), loading: false }) }))

const PAGES = ['Home', 'Dashboard', 'TaskCenter', 'Upload', 'AdvancedSearch', 'Analysis', 'Chat', 'Timeline', 'Heatmap', 'KnowledgeBase',
  'Repositories', 'CodingProjects', 'Workspaces', 'Reports', 'Comms', 'SystemHealth', 'Infrastructure', 'DataAnalysis', 'WebsiteBuilder',
  'AgentTools', 'AuditLog', 'Architecture', 'About', 'Team', 'Settings', 'NotFound', 'Login', 'Register', 'ForgotPassword',
  'ResetPassword', 'EditProfile', 'ChangePassword']

async function audit(container) {
  const r = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return r.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(' | ')})`)
}

class Boundary extends (await import('react')).Component {
  constructor(p) { super(p); this.state = { err: null } }
  static getDerivedStateFromError(err) { return { err } }
  render() { return this.state.err ? <p data-crash="1">{String(this.state.err.message)}</p> : this.props.children }
}

const pages = import.meta.glob('../*Page.jsx')
// These read several differently-shaped endpoints, so a generic empty response is not realistic for them. They are audited
// in the error state here and in their POPULATED state inside their own test files (see *.populated.a11y tests).
const OBJECT_PAGES = new Set(['Dashboard', 'SystemHealth', 'Infrastructure'])
Element.prototype.scrollIntoView = vi.fn() // not implemented by jsdom

for (const m of ['error', 'empty']) {
  describe(`axe audit, ${m} state`, () => {
    for (const name of PAGES) {
      const skip = m === 'empty' && OBJECT_PAGES.has(name)
      it.skipIf(skip)(`${name}Page has no axe violations`, async () => {
        mode.value = m
        objectShaped.current = OBJECT_PAGES.has(name)
        for (const k of ['get', 'post', 'put', 'patch', 'delete']) client[k].mockImplementation(respond)
        const mod = await pages[`../${name}Page.jsx`]()
        const Page = mod.default
        const { container } = render(
          <ThemeProvider><ToastProvider><MemoryRouter initialEntries={['/x/abc']}><Boundary><Page /></Boundary></MemoryRouter></ToastProvider></ThemeProvider>)
        await waitFor(() => expect(container.innerHTML.length).toBeGreaterThan(20), { timeout: 3000 })
        await new Promise((r) => setTimeout(r, 150))
        const crash = container.querySelector('[data-crash]')
        // A page that cannot render at all under a failed/empty API is a robustness bug in itself.
        expect(crash?.textContent ?? null, `${name}Page crashed while rendering`).toBeNull()
        expect(await audit(container)).toEqual([])
      }, 20000)
    }
  })
}
