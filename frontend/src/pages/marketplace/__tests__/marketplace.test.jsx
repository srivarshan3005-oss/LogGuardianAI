import { render, screen, fireEvent, waitFor, within } from '@testing-library/react'
import { describe, it, expect, vi, beforeEach } from 'vitest'
import { MemoryRouter, Routes, Route } from 'react-router-dom'
import { ThemeProvider } from '../../../context/ThemeContext'
import { ToastProvider } from '../../../context/ToastContext'
import MarketplacePage from '../../MarketplacePage'
import * as svc from '../../../services/marketplaceService'

vi.mock('../../../services/marketplaceService', async (orig) => ({ ...(await orig()), ...Object.fromEntries(
  ['getCatalogue', 'getOverview', 'inspectPackage', 'requestInstall', 'installPackage', 'updatePackage', 'listRequests', 'approveRequest', 'denyRequest',
    'cancelRequest', 'listApprovals', 'approveToolCall', 'denyToolCall', 'getInstalledDetail', 'saveConfig', 'enablePlugin', 'disablePlugin', 'rollbackPlugin', 'uninstallPlugin', 'getVersions', 'getLogs',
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
const upload = (label, name = 'p.lgpkg') => fireEvent.change(screen.getByLabelText(label), { target: { files: [new File(['x'], name)] } })

beforeEach(() => {
  vi.resetAllMocks()
  svc.getCatalogue.mockResolvedValue(catalogue)
  svc.getOverview.mockResolvedValue(overview(true))
})

describe('Browse', () => {
  it('lists catalogue entries as metadata-only with no install or enable control', async () => {
    renderAt('/marketplace')
    const list = await screen.findByRole('list', { name: 'Catalogue entries' })
    expect(within(list).getAllByText('metadata only')).toHaveLength(2)
    expect(within(list).queryByRole('button')).toBeNull()
    expect(screen.getByText(/nothing here is signed, verified, installable or executable/i)).toBeInTheDocument()
  })

  it('searches and filters through the server, and shows an empty state', async () => {
    renderAt('/marketplace')
    await screen.findByRole('list', { name: 'Catalogue entries' })
    svc.getCatalogue.mockResolvedValue({ ...catalogue, plugins: [] })
    fireEvent.change(screen.getByLabelText('Search catalogue'), { target: { value: 'zzz' } })
    expect(await screen.findByText('No catalogue entries match')).toBeInTheDocument()
    expect(svc.getCatalogue).toHaveBeenLastCalledWith({ query: 'zzz', category: '' })
    fireEvent.change(screen.getByLabelText('Filter by category'), { target: { value: 'Automation' } })
    await waitFor(() => expect(svc.getCatalogue).toHaveBeenLastCalledWith({ query: 'zzz', category: 'Automation' }))
  })

  it('shows an error with retry when the catalogue fails to load', async () => {
    svc.getCatalogue.mockRejectedValueOnce({ message: 'catalogue down', status: 500 })
    renderAt('/marketplace')
    expect(await screen.findByText('catalogue down')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('button', { name: /retry/i }))
    expect(await screen.findByRole('list', { name: 'Catalogue entries' })).toBeInTheDocument()
  })

  it('shows BLOCKED when the runtime is disabled (503) and disables inspection', async () => {
    svc.getOverview.mockRejectedValue({ message: 'plugin runtime is disabled', status: 503 })
    renderAt('/marketplace/install')
    expect(await screen.findByText(/Plugin runtime BLOCKED/)).toBeInTheDocument()
    upload('Signed plugin package (.lgpkg)')
    expect(screen.getByRole('button', { name: 'Inspect package' })).toBeDisabled()
  })

  it('reports execution BLOCKED when isolation is not verified', async () => {
    svc.getOverview.mockResolvedValue(overview(true, { isolation_gate: gateBad }))
    renderAt('/marketplace')
    expect(await screen.findByText(/Execution BLOCKED/)).toBeInTheDocument()
  })

  it('shows the Security & audit tab to administrators only', async () => {
    renderAt('/marketplace')
    expect(await screen.findByRole('link', { name: /Security & audit/ })).toBeInTheDocument()
  })
  it('hides the Security & audit tab from members and refuses the page', async () => {
    svc.getOverview.mockResolvedValue(overview(false))
    renderAt('/marketplace/security')
    expect(await screen.findByText(/Only administrators can view/)).toBeInTheDocument()
    expect(screen.queryByRole('link', { name: /Security & audit/ })).toBeNull()
    expect(svc.getAudit).not.toHaveBeenCalled()
  })
})

describe('Install flow', () => {
  it('member: inspects, grants chosen permissions, and reports success only after the server confirms', async () => {
    svc.getOverview.mockResolvedValue(overview(false))
    svc.inspectPackage.mockResolvedValue(inspectOk)
    let resolve
    svc.requestInstall.mockReturnValue(new Promise((r) => { resolve = r }))
    renderAt('/marketplace/install')
    await screen.findByText(/Plugin marketplace/)
    upload('Signed plugin package (.lgpkg)')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect package' }))
    expect(await screen.findByText('Check signature')).toBeInTheDocument()
    expect(screen.getByText('Acme Tool')).toBeInTheDocument()
    fireEvent.click(screen.getByLabelText('logs:read'))
    fireEvent.click(screen.getByRole('button', { name: 'Submit install request' }))
    expect(screen.queryByText(/was recorded as/)).toBeNull()      // nothing claimed while the request is in flight
    resolve({ id: 'req_1', status: 'pending' })
    expect(await screen.findByText(/Request req_1 was recorded as "pending"/)).toBeInTheDocument()
    expect(svc.requestInstall).toHaveBeenCalledWith(expect.any(File), { permissions: ['logs:read'], hosts: null, config: {} })
  })

  it('administrator installs directly and the server-reported status is shown', async () => {
    svc.inspectPackage.mockResolvedValue(inspectOk)
    svc.installPackage.mockResolvedValue({ plugin_id: 'acme-tool', status: 'disabled' })
    renderAt('/marketplace/install')
    await screen.findByText(/Plugin marketplace/)
    upload('Signed plugin package (.lgpkg)')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect package' }))
    await screen.findByText('Acme Tool')
    fireEvent.click(screen.getByRole('button', { name: 'Install plugin' }))
    expect(await screen.findByText(/Reported status: disabled/)).toBeInTheDocument()
    expect(svc.requestInstall).not.toHaveBeenCalled()
  })

  it('requires a host when network:egress is selected', async () => {
    svc.inspectPackage.mockResolvedValue(inspectOk)
    renderAt('/marketplace/install')
    await screen.findByText(/Plugin marketplace/)
    upload('Signed plugin package (.lgpkg)')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect package' }))
    await screen.findByText('Acme Tool')
    fireEvent.click(screen.getByLabelText('network:egress'))
    fireEvent.click(screen.getByRole('button', { name: 'Install plugin' }))
    expect(await screen.findByText(/Select at least one hostname/)).toBeInTheDocument()
    expect(svc.installPackage).not.toHaveBeenCalled()
  })

  it('shows the server error and no success when the install is refused', async () => {
    svc.inspectPackage.mockResolvedValue(inspectOk)
    svc.installPackage.mockRejectedValue({ message: 'package has been revoked', status: 403 })
    renderAt('/marketplace/install')
    await screen.findByText(/Plugin marketplace/)
    upload('Signed plugin package (.lgpkg)')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect package' }))
    await screen.findByText('Acme Tool')
    fireEvent.click(screen.getByRole('button', { name: 'Install plugin' }))
    expect(await screen.findByText('package has been revoked')).toBeInTheDocument()
    expect(screen.queryByText(/server confirmed/i)).toBeNull()
  })

  it('offers no install action for a package that failed verification', async () => {
    svc.inspectPackage.mockResolvedValue({ eligible: false, package_sha256: 'c'.repeat(64), manifest: null, installed: null, isolation_gate: gateOk,
      verification: { status: 'failed', code: 'revoked', message: 'signing key revoked', revoked: true, warnings: [], checks: checks('not_evaluated').map((c) => (c.id === 'revocation' ? { ...c, status: 'fail' } : c)) },
      blockers: [{ code: 'revoked', message: 'signing key revoked' }] })
    renderAt('/marketplace/install')
    await screen.findByText(/Plugin marketplace/)
    upload('Signed plugin package (.lgpkg)')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect package' }))
    expect((await screen.findAllByText('signing key revoked')).length).toBeGreaterThan(0)
    expect(screen.getByText('revoked', { selector: 'span' })).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Install plugin|Submit install request|Update plugin/ })).toBeNull()
  })

  it('offers no install action for a metadata-only package', async () => {
    svc.inspectPackage.mockResolvedValue({ ...inspectOk, eligible: false, manifest: { ...manifest, execution: { mode: 'declarative' } },
      blockers: [{ code: 'not_executable', message: "Metadata-only package (execution.mode is 'declarative')" }] })
    renderAt('/marketplace/install')
    await screen.findByText(/Plugin marketplace/)
    upload('Signed plugin package (.lgpkg)')
    fireEvent.click(screen.getByRole('button', { name: 'Inspect package' }))
    expect(await screen.findByText(/metadata only \(declarative\)/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Install plugin|Submit install request/ })).toBeNull()
  })
})

const rq = (o = {}) => ({ id: 'req_1', plugin_id: 'acme-tool', version: '1.2.0', status: 'pending', requested_by: 'u-other', requested_at: 1700000000, expires_at: 1700600000,
  package_sha256: 'd'.repeat(64), requested: { permissions: ['logs:read', 'network:egress'], hosts: ['api.acme.test'], config: {} }, ...o })

describe('Requests', () => {
  it('admin approves with a reduced permission set', async () => {
    svc.listRequests.mockResolvedValue({ requests: [rq()] })
    svc.approveRequest.mockResolvedValue({ request: rq({ status: 'approved' }), plugin: {} })
    renderAt('/marketplace/requests')
    fireEvent.click(await screen.findByRole('button', { name: /Review & decide/ }))
    fireEvent.click(screen.getByLabelText('network:egress'))
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(svc.approveRequest).toHaveBeenCalledWith('req_1', { granted_permissions: ['logs:read'] }))
  })

  it('does not offer approval of the admin’s own request', async () => {
    svc.listRequests.mockResolvedValue({ requests: [rq({ requested_by: 'u-me' })] })
    renderAt('/marketplace/requests')
    expect(await screen.findByText(/cannot approve your own request/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /Review & decide/ })).toBeNull()
  })

  it('shows the server refusal when approval fails', async () => {
    svc.listRequests.mockResolvedValue({ requests: [rq()] })
    svc.approveRequest.mockRejectedValue({ message: 'integrity check failed', status: 409 })
    renderAt('/marketplace/requests')
    fireEvent.click(await screen.findByRole('button', { name: /Review & decide/ }))
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(await screen.findByText('integrity check failed')).toBeInTheDocument()
  })

  it('member sees no approve or deny controls', async () => {
    svc.getOverview.mockResolvedValue(overview(false))
    svc.listRequests.mockResolvedValue({ requests: [rq({ requested_by: 'u-me' })] })
    renderAt('/marketplace/requests')
    await screen.findByText('acme-tool')
    expect(screen.queryByRole('button', { name: /Review & decide|Approve|Deny/ })).toBeNull()
    expect(screen.getByRole('button', { name: 'Cancel request' })).toBeInTheDocument()
  })

  it('shows an empty state', async () => {
    svc.listRequests.mockResolvedValue({ requests: [] })
    renderAt('/marketplace/requests')
    expect(await screen.findByText('No install requests')).toBeInTheDocument()
  })
})

const detail = (o = {}) => ({ plugin_id: 'acme-tool', name: 'Acme Tool', active_version: '1.2.0', previous_version: '1.1.0', status: 'disabled', status_reason: 'installed disabled', granted: { permissions: ['logs:read'], hosts: [] },
  publisher_id: 'acme', key_id: 'key-1', package_sha256: 'e'.repeat(64), config: {}, manifest, verification: verified, ungranted_permissions: ['network:egress'], can_rollback: true,
  execution: { available: false, reasons: [{ code: 'disabled', message: 'Plugin is disabled: installed disabled' }, { code: 'isolation_gate', message: 'Isolation gate not verified on this host: no user namespaces' }] },
  isolation_gate: gateBad, versions: [{ version: '1.2.0', sha256: 'e'.repeat(64), active: true, previous: false }, { version: '1.1.0', sha256: 'f'.repeat(64), active: false, previous: true }], updated_at: 1700000000, updated_by: 'u-me', ...o })

describe('Installed plugin management', () => {
  it('shows why execution is blocked and verification stages', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail())
    renderAt('/marketplace/installed/acme-tool')
    expect(await screen.findByText(/Isolation gate not verified on this host/)).toBeInTheDocument()
    expect(screen.getAllByText('execution blocked').length).toBeGreaterThan(0)
    expect(screen.getByText('Check trust')).toBeInTheDocument()
  })

  it('enable reports the status the server returns, and the refused case shows the error only', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail())
    svc.enablePlugin.mockRejectedValueOnce({ message: 'isolation not verified; cannot enable', status: 409 })
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('button', { name: 'Enable' }))
    expect(await screen.findByText('isolation not verified; cannot enable')).toBeInTheDocument()
    expect(screen.queryByText(/Server reports status/)).toBeNull()
    svc.enablePlugin.mockResolvedValueOnce({ status: 'enabled' })
    svc.getInstalledDetail.mockResolvedValue(detail({ status: 'enabled' }))
    fireEvent.click(screen.getByRole('button', { name: 'Enable' }))
    expect(await screen.findByText('Server reports status: enabled.')).toBeInTheDocument()
    expect(await screen.findByRole('button', { name: 'Disable' })).toBeInTheDocument()
  })

  it('uninstall needs confirmation and only calls the server after it', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail())
    svc.uninstallPlugin.mockResolvedValue({})
    svc.getOverview.mockResolvedValue(overview(true))
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('button', { name: 'Uninstall' }))
    expect(svc.uninstallPlugin).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Cancel' }))
    expect(svc.uninstallPlugin).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole('button', { name: 'Uninstall' }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Uninstall' }))
    await waitFor(() => expect(svc.uninstallPlugin).toHaveBeenCalledWith('acme-tool'))
  })

  it('rollback needs confirmation and is disabled without a previous version', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail())
    svc.rollbackPlugin.mockResolvedValue({ active_version: '1.1.0' })
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('button', { name: /Roll back to v1.1.0/ }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Roll back' }))
    await waitFor(() => expect(svc.rollbackPlugin).toHaveBeenCalledWith('acme-tool'))
  })
  it('disables rollback when there is no previous version', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail({ previous_version: null, can_rollback: false }))
    renderAt('/marketplace/installed/acme-tool')
    expect(await screen.findByRole('button', { name: /Roll back/ })).toBeDisabled()
  })

  it('member gets a read-only view with no management controls or admin-only tabs', async () => {
    svc.getOverview.mockResolvedValue(overview(false))
    svc.getInstalledDetail.mockResolvedValue(detail())
    renderAt('/marketplace/installed/acme-tool')
    await screen.findByText(/View only/)
    for (const name of ['Enable', 'Disable', 'Uninstall']) expect(screen.queryByRole('button', { name })).toBeNull()
    expect(screen.queryByRole('tab', { name: 'Execution logs' })).toBeNull()
    expect(screen.queryByRole('tab', { name: 'Audit' })).toBeNull()
  })

  it('administrator can view version history, logs and audit tabs from the server', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail())
    svc.getVersions.mockResolvedValue({ versions: [{ version: '1.2.0', sha256: 'e'.repeat(64), publisher_id: 'acme', key_id: 'key-1', installed_at: 1700000000 }] })
    svc.getLogs.mockResolvedValue({ executions: [] })
    svc.getAudit.mockResolvedValue({ events: [{ seq: 1, ts: 1700000000, actor: 'u-me', actor_kind: 'user', action: 'install_request_decision_refused', plugin_id: 'acme-tool', detail: { reason: 'self_approval' } }] })
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('tab', { name: 'Versions' }))
    expect(await screen.findByRole('table', { name: 'Version history' })).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Execution logs' }))
    expect(await screen.findByText('No executions yet')).toBeInTheDocument()
    fireEvent.click(screen.getByRole('tab', { name: 'Audit' }))
    expect(await screen.findByText('install_request_decision_refused')).toBeInTheDocument()
  })

  it('plugin tabs follow the ARIA tab pattern: roving tabindex and arrow-key navigation', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail())
    renderAt('/marketplace/installed/acme-tool')
    const overviewTab = await screen.findByRole('tab', { name: 'Overview & security' })
    expect(overviewTab).toHaveAttribute('aria-selected', 'true')
    expect(overviewTab).toHaveAttribute('tabindex', '0')
    expect(screen.getByRole('tab', { name: 'Configure' })).toHaveAttribute('tabindex', '-1')
    fireEvent.keyDown(overviewTab, { key: 'ArrowRight' })
    expect(screen.getByRole('tab', { name: 'Configure' })).toHaveAttribute('aria-selected', 'true')
    expect(screen.getByRole('tabpanel')).toHaveAttribute('aria-labelledby', 'tab-configure')
    fireEvent.keyDown(screen.getByRole('tab', { name: 'Configure' }), { key: 'ArrowLeft' })
    expect(screen.getByRole('tab', { name: 'Overview & security' })).toHaveAttribute('aria-selected', 'true')
  })

  it('shows a not-installed message for a 404', async () => {
    svc.getInstalledDetail.mockRejectedValue({ message: 'plugin not installed', status: 404 })
    renderAt('/marketplace/installed/ghost')
    expect(await screen.findByText(/"ghost" is not installed/)).toBeInTheDocument()
  })
})

describe('Update with host selection and honest post-action status', () => {
  const netManifest = { ...manifest, version: '1.3.0' }
  async function startUpdate(detailOverrides = {}) {
    svc.getInstalledDetail.mockResolvedValue(detail({ granted: { permissions: ['logs:read', 'network:egress'], hosts: ['api.acme.test'] }, ...detailOverrides }))
    svc.inspectPackage.mockResolvedValue({ ...inspectOk, manifest: netManifest, installed: { can_update: true, reason: '' } })
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('tab', { name: 'Configure' }))
    fireEvent.change(await screen.findByLabelText(/New signed package/), { target: { files: [new File(['x'], 'u.lgpkg')] } })
    fireEvent.click(screen.getByRole('button', { name: 'Inspect update' }))
    return screen.findByRole('button', { name: 'Update to v1.3.0' })
  }

  it('preselects previously granted permissions and hosts, confirms, and says the plugin is disabled afterwards', async () => {
    svc.updatePackage.mockResolvedValue({ active_version: '1.3.0', status: 'disabled' })
    fireEvent.click(await startUpdate())
    expect(svc.updatePackage).not.toHaveBeenCalled()                        // confirmation first
    expect(screen.getByRole('alertdialog')).toHaveTextContent(/DISABLED afterwards/)
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Update' }))
    await waitFor(() => expect(svc.updatePackage).toHaveBeenCalledWith('acme-tool', expect.any(File),
      { permissions: ['logs:read', 'network:egress'], hosts: ['api.acme.test'], config: {} }))
    expect(await screen.findByText(/Status: disabled\. Re-enable the plugin to run it\./)).toBeInTheDocument()
  })

  it('requires a hostname when network:egress stays selected', async () => {
    fireEvent.click(await startUpdate())
    fireEvent.click(screen.getByLabelText('api.acme.test'))                 // deselect the only host
    fireEvent.click(screen.getByRole('button', { name: 'Update to v1.3.0' }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Update' }))
    expect(await screen.findByText(/Select at least one hostname/)).toBeInTheDocument()
    expect(svc.updatePackage).not.toHaveBeenCalled()
  })

  it('shows the server refusal and no success when the update is rejected', async () => {
    svc.updatePackage.mockRejectedValue({ message: 'publisher differs from the installed version', status: 403 })
    fireEvent.click(await startUpdate())
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Update' }))
    expect(await screen.findByText('publisher differs from the installed version')).toBeInTheDocument()
    expect(screen.queryByText(/Server confirmed the update/)).toBeNull()
  })

  it('refuses to offer an update when the server says it cannot be applied', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail())
    svc.inspectPackage.mockResolvedValue({ ...inspectOk, installed: { can_update: false, reason: 'not a higher version' } })
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('tab', { name: 'Configure' }))
    fireEvent.change(await screen.findByLabelText(/New signed package/), { target: { files: [new File(['x'], 'u.lgpkg')] } })
    fireEvent.click(screen.getByRole('button', { name: 'Inspect update' }))
    expect(await screen.findByText(/Cannot update: not a higher version/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: /^Update to/ })).toBeNull()
  })

  it('rollback success message states the resulting (disabled) status', async () => {
    svc.getInstalledDetail.mockResolvedValue(detail({ status: 'enabled' }))
    svc.rollbackPlugin.mockResolvedValue({ active_version: '1.1.0', status: 'disabled' })
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('button', { name: /Roll back to v1.1.0/ }))
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Roll back' }))
    expect(await screen.findByText(/active version is v1.1.0\. Status: disabled\. Re-enable/)).toBeInTheDocument()
  })

  it('member cannot reach the update panel', async () => {
    svc.getOverview.mockResolvedValue(overview(false))
    svc.getInstalledDetail.mockResolvedValue(detail())
    renderAt('/marketplace/installed/acme-tool')
    fireEvent.click(await screen.findByRole('tab', { name: 'Configure' }))
    expect(screen.queryByLabelText(/New signed package/)).toBeNull()
  })
})

describe('Tool-call approvals (Security & audit)', () => {
  const ap = (o = {}) => ({ id: 'apr_1', plugin_id: 'acme-tool', version: '1.2.0', package_sha256: 'e'.repeat(64), tool: 'scan', input_sha256: '9'.repeat(64),
    requested_by: 'u-other', requested_kind: 'user', requested_at: 1700000000, expires_at: 1700000900, status: 'pending', decided_by: null, decided_at: null, ...o })
  beforeEach(() => {
    svc.getAudit.mockResolvedValue({ events: [] })
    svc.getFailures.mockResolvedValue({ failed_executions: [], refusals: [] })
  })

  it('lists pending approvals from the server and approves only after confirmation', async () => {
    svc.listApprovals.mockResolvedValue({ approvals: [ap()] })
    svc.approveToolCall.mockResolvedValue({ approval_id: 'apr_1', status: 'approved' })
    renderAt('/marketplace/security')
    expect(await screen.findByText('acme-tool/scan')).toBeInTheDocument()
    expect(svc.listApprovals).toHaveBeenCalledWith('pending')
    fireEvent.click(screen.getByRole('button', { name: 'Approve' }))
    expect(svc.approveToolCall).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole('alertdialog')).getByRole('button', { name: 'Approve' }))
    await waitFor(() => expect(svc.approveToolCall).toHaveBeenCalledWith('apr_1'))
    expect(await screen.findByText(/approved \(single use\)/i)).toBeInTheDocument()
  })

  it('denies without claiming approval, and shows server errors', async () => {
    svc.listApprovals.mockResolvedValue({ approvals: [ap()] })
    svc.denyToolCall.mockRejectedValue({ message: 'approval is not pending (already decided, consumed or expired)', status: 409 })
    renderAt('/marketplace/security')
    fireEvent.click(await screen.findByRole('button', { name: 'Deny' }))
    expect(await screen.findByText(/approval is not pending/)).toBeInTheDocument()
    expect(screen.queryByText(/Tool call denied/)).toBeNull()
  })

  it('decided approvals show who decided and offer no actions; empty state otherwise', async () => {
    svc.listApprovals.mockResolvedValue({ approvals: [ap({ status: 'consumed', decided_by: 'u-admin', decided_at: 1700000100 })] })
    renderAt('/marketplace/security')
    expect(await screen.findByText(/Decided by u-admin/)).toBeInTheDocument()
    expect(screen.queryByRole('button', { name: 'Deny' })).toBeNull()
    svc.listApprovals.mockResolvedValue({ approvals: [] })
    fireEvent.change(screen.getByLabelText('Filter approvals by status'), { target: { value: 'denied' } })
    expect(await screen.findByText('No approvals')).toBeInTheDocument()
  })
})
