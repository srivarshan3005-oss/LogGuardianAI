import { render, screen, fireEvent } from '@testing-library/react'
import axe from 'axe-core'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { ThemeProvider } from '../../../context/ThemeContext'
import { ToastProvider } from '../../../context/ToastContext'
import MarketplacePage from '../../MarketplacePage'
import * as svc from '../../../services/marketplaceService'

vi.mock('../../../services/marketplaceService', async (orig) => ({ ...(await orig()), ...Object.fromEntries(
  ['getCatalogue', 'getOverview', 'inspectPackage', 'requestInstall', 'installPackage', 'updatePackage', 'listRequests', 'approveRequest', 'denyRequest',
    'cancelRequest', 'getInstalledDetail', 'saveConfig', 'enablePlugin', 'disablePlugin', 'rollbackPlugin', 'uninstallPlugin', 'getVersions', 'getLogs',
    'getAudit', 'getFailures'].map((n) => [n, vi.fn()])) }))
vi.mock('../../../hooks/useAuth', () => ({ useAuth: () => ({ user: { id: 'u-me', username: 'me' }, role: 'admin' }) }))

const gateOk = { available: true, isolation_verified: true, mode: 'namespaces', backend: 'linux-namespaces', reason: '', failed_checks: [] }
const gateBad = { ...gateOk, isolation_verified: false, available: false, backend: 'none', reason: 'no user namespaces' }
const overview = (admin, extra = {}) => ({ viewer: { role: admin ? 'admin' : 'member', can_administer: admin }, isolation_gate: gateOk, installed: [], pending_requests: 0,
  execution_policy: 'Plugins run only inside a verified isolation boundary; otherwise execution is BLOCKED.', ...(admin ? { pending_approvals: 0, audit_chain: { intact: true, detail: 'ok' } } : {}), ...extra })
const catalogue = { execution_policy: 'Third-party code execution is disabled; catalogue entries are metadata only.', plugins: [
  { id: 'github-metadata', name: 'GitHub Metadata Connector', version: '1.0.0', publisher: 'LogGuardianAI Curated', category: 'Developer Tools', description: 'Repo metadata listing.', capabilities: ['read_repository_metadata'], permissions: ['repository metadata (read-only)'] },
  { id: 'webhook-events', name: 'Webhook Event Adapter', version: '1.0.0', publisher: 'LogGuardianAI Curated', category: 'Automation', description: 'Event adapter.', capabilities: [], permissions: [] }] }
const checks = (s) => ['archive', 'manifest', 'integrity', 'signature', 'trust', 'revocation'].map((id) => ({ id, label: `Check ${id}`, status: s }))
const verified = { status: 'verified', code: '', message: '', revoked: false, warnings: [], checks: checks('pass'), package_sha256: 'a'.repeat(64), key_id: 'key-1', publisher_id: 'acme', publisher_name: 'Acme', file_count: 3, revocation_checked: true }
const manifest = { id: 'acme-tool', name: 'Acme Tool', version: '1.2.0', description: 'Does things.', category: 'Tools', publisher: { id: 'acme', name: 'Acme' }, capabilities: [],
  permissions: [{ name: 'logs:read', reason: 'read logs', hosts: null, sensitive: false }, { name: 'network:egress', reason: 'call api', hosts: ['api.acme.test'], sensitive: true }],
  tools: [{ name: 'scan', description: 'Scan logs', permissions: ['logs:read'], requires_approval: true }], dependencies: [], config_schema: null,
  compatibility: { min_platform_version: '1.0.0', platform_version: '1.0.0', compatible: true }, execution: { mode: 'sandboxed', runtime: 'python', limits: null } }
const inspectOk = { eligible: true, package_sha256: 'b'.repeat(64), verification: verified, manifest, blockers: [], installed: null, isolation_gate: gateOk, note: 'Inspection never installs or runs the package.' }

function renderAt(path) {
  return render(<ThemeProvider><ToastProvider><MemoryRouter initialEntries={[path]}><Routes><Route path="/marketplace/*" element={<MarketplacePage />} /></Routes></MemoryRouter></ToastProvider></ThemeProvider>)
}

beforeEach(() => {
  vi.resetAllMocks()
  svc.getCatalogue.mockResolvedValue(catalogue)
  svc.getOverview.mockResolvedValue(overview(true))
})


// jsdom has no layout engine, so colour-contrast cannot be computed here and is excluded (NOT VERIFIED by this test).
// Everything else axe checks in markup (names, roles, labels, ARIA validity, table structure, landmarks) runs.
async function audit(container) {
  const results = await axe.run(container, { rules: { 'color-contrast': { enabled: false }, region: { enabled: false } } })
  return results.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(' ')).join(' | ')})`)
}

const rq = (o = {}) => ({ id: 'req_1', plugin_id: 'acme-tool', version: '1.2.0', status: 'pending', requested_by: 'u-other', requested_at: 1700000000, expires_at: 1700600000,
  package_sha256: 'd'.repeat(64), requested: { permissions: ['logs:read', 'network:egress'], hosts: ['api.acme.test'], config: {} }, ...o })
const detail = () => ({ plugin_id: 'acme-tool', name: 'Acme Tool', active_version: '1.2.0', previous_version: '1.1.0', status: 'disabled', status_reason: 'installed disabled', granted: { permissions: ['logs:read'], hosts: [] },
  publisher_id: 'acme', key_id: 'key-1', package_sha256: 'e'.repeat(64), config: {}, manifest, verification: verified, ungranted_permissions: ['network:egress'], can_rollback: true,
  execution: { available: false, reasons: [{ code: 'disabled', message: 'Plugin is disabled' }] }, isolation_gate: gateBad,
  versions: [{ version: '1.2.0', sha256: 'e'.repeat(64), active: true, previous: false }], updated_at: 1700000000, updated_by: 'u-me' })

beforeEach(() => {
  vi.resetAllMocks()
  svc.getCatalogue.mockResolvedValue(catalogue)
  svc.getOverview.mockResolvedValue(overview(true, { installed: [{ plugin_id: 'acme-tool', name: 'Acme Tool', active_version: '1.2.0', status: 'disabled', publisher_id: 'acme',
    verification: { status: 'verified', code: '', message: '', checks: checks('pass'), revoked: false }, execution: { available: false, reasons: [{ code: 'disabled', message: 'Plugin is disabled' }] } }] }))
  svc.listRequests.mockResolvedValue({ requests: [rq()] })
  svc.getInstalledDetail.mockResolvedValue(detail())
  svc.getVersions.mockResolvedValue({ versions: [{ version: '1.2.0', sha256: 'e'.repeat(64), publisher_id: 'acme', key_id: 'key-1', installed_at: 1700000000 }] })
  svc.getLogs.mockResolvedValue({ executions: [] })
  svc.getAudit.mockResolvedValue({ events: [{ seq: 1, ts: 1700000000, actor: 'u-me', actor_kind: 'user', action: 'installed', plugin_id: 'acme-tool', detail: {} }] })
  svc.getFailures.mockResolvedValue({ failed_executions: [], refusals: [] })
  svc.inspectPackage.mockResolvedValue(inspectOk)
})

describe('marketplace accessibility (axe, markup-level)', () => {
  it.each([
    ['browse', '/marketplace', 'Catalogue entries'],
    ['catalogue detail', '/marketplace/catalogue/github-metadata', 'Security status'],
    ['requests', '/marketplace/requests', 'acme-tool'],
    ['installed', '/marketplace/installed', 'Installed plugins'],
    ['plugin overview', '/marketplace/installed/acme-tool', 'Package verification (re-checked now)'],
    ['security & audit', '/marketplace/security', 'Organization audit trail'],
  ])('%s has no axe violations', async (_n, path, ready) => {
    const { container } = renderAt(path)
    await screen.findAllByText(new RegExp(ready.replace(/[()]/g, '\\$&'), 'i'))
    await screen.findByText(/Plugin marketplace/)
    await new Promise((r) => setTimeout(r, 50))
    expect(await audit(container)).toEqual([])
  })

  it('install page after inspection has no axe violations', async () => {
    const { container } = renderAt('/marketplace/install')
    await screen.findByText(/Plugin marketplace/)
    fireEvent.change(screen.getByLabelText('Signed plugin package (.lgpkg)'), { target: { files: [new File(['x'], 'p.lgpkg')] } })
    fireEvent.click(screen.getByRole('button', { name: 'Inspect package' }))
    await screen.findByText('Acme Tool')
    expect(await audit(container)).toEqual([])
  })

  it.each(['configure', 'versions', 'logs', 'audit'])('plugin %s tab has no axe violations', async (tab) => {
    const { container } = renderAt('/marketplace/installed/acme-tool')
    const names = { configure: 'Configure', versions: 'Versions', logs: 'Execution logs', audit: 'Audit' }
    fireEvent.click(await screen.findByRole('tab', { name: names[tab] }))
    await new Promise((r) => setTimeout(r, 80))
    expect(await audit(container)).toEqual([])
  })
})
