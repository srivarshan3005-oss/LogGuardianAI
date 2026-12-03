// LIVE integration test: uses the real frontend service layer (real axios, real multipart encoding) against a running backend with
// the plugin runtime enabled. Skipped unless LIVE_API_URL is set. Required env: LIVE_API_URL, LIVE_PKG_DIR, LIVE_ADMIN_TOKEN,
// LIVE_ADMIN2_TOKEN, LIVE_MEMBER_TOKEN, LIVE_PHASE ("main" | "revoked"). Packages are produced with the documented `python -m app.plugins.cli` workflow.
import fs from 'node:fs'
import path from 'node:path'
import { describe, it, expect } from 'vitest'
import apiClient from '../api/apiClient'
import * as mp from './marketplaceService'

const E = process.env
const live = !!E.LIVE_API_URL
const pkg = (name) => new File([fs.readFileSync(path.join(E.LIVE_PKG_DIR, name))], name)
const as = (token) => localStorage.setItem('logguardian_token', token)
const admin = () => as(E.LIVE_ADMIN_TOKEN)
const admin2 = () => as(E.LIVE_ADMIN2_TOKEN)
const member = () => as(E.LIVE_MEMBER_TOKEN)
async function rejected(promise) {
  try { await promise } catch (e) { return e }
  throw new Error('expected the server to refuse this request')
}
const approvalRequired = (token) => { as(token); return apiClient.post('/v1/plugin-runtime/hello-exec/tools/echo_tool/execute', { input: { text: 'hi' } }).then((r) => r.data) }

describe.skipIf(!live || E.LIVE_PHASE !== 'main')('live marketplace lifecycle (real backend, real sandbox)', () => {
  it('member: overview, metadata-only catalogue, no admin rights', async () => {
    member()
    const ov = await mp.getOverview()
    expect(ov.viewer).toEqual({ role: 'member', can_administer: false })
    expect(ov.isolation_gate.isolation_verified).toBe(true)
    const cat = await mp.getCatalogue()
    expect(cat.plugins.length).toBeGreaterThan(0)
    expect(cat.plugins.every((p) => p.executable === false && p.entry_type === 'metadata-only')).toBe(true)
    expect((await rejected(mp.getAudit())).status).toBe(403)
    expect((await rejected(mp.getFailures())).status).toBe(403)
  })

  it('inspection: signed metadata-only package is verified but not installable; unsigned package fails; executable package is eligible', async () => {
    member()
    const meta = await mp.inspectPackage(pkg('meta-0.1.0.signed.lgpkg'))
    expect(meta.verification.status).toBe('verified')
    expect(meta.eligible).toBe(false)
    expect(meta.blockers.map((b) => b.code)).toContain('not_executable')
    const unsigned = await mp.inspectPackage(pkg('exec-1.0.0.lgpkg'))
    expect(unsigned.eligible).toBe(false)
    expect(unsigned.verification.status).not.toBe('verified')
    const ok = await mp.inspectPackage(pkg('exec-1.0.0.signed.lgpkg'))
    expect(ok.eligible).toBe(true)
    expect(ok.verification.checks.map((c) => c.status)).toEqual(Array(6).fill('pass'))
    expect(ok.manifest.tools[0]).toMatchObject({ name: 'echo_tool', requires_approval: true })
    expect((await rejected(mp.installPackage(pkg('exec-1.0.0.signed.lgpkg')))).status).toBe(403)   // member may not install directly
    expect((await mp.getOverview()).installed).toEqual([])                                          // inspection/refusals installed nothing
  })

  it('request/approval workflow: one pending request per plugin; non-admin cannot decide; denial; admin cannot approve own request; a second admin approves', async () => {
    member()
    const r1 = await mp.requestInstall(pkg('exec-1.0.0.signed.lgpkg'), { permissions: ['logs:read'] })
    expect(r1.status).toBe('pending')
    expect(String((await rejected(mp.requestInstall(pkg('exec-1.0.0.signed.lgpkg'), { permissions: [] }))).message)).toMatch(/already pending/)
    expect((await rejected(mp.approveRequest(r1.id, { granted_permissions: ['logs:read'] }))).status).toBe(403)
    expect((await rejected(mp.denyRequest(r1.id, 'nope'))).status).toBe(403)
    admin()
    expect((await mp.denyRequest(r1.id, 'not needed yet')).status).toBe('denied')
    expect((await rejected(mp.approveRequest(r1.id, { granted_permissions: ['logs:read'] }))).status).toBeGreaterThanOrEqual(409)   // decided requests are final
    const r2 = await mp.requestInstall(pkg('exec-1.0.0.signed.lgpkg'), { permissions: ['logs:read'] })
    const self = await rejected(mp.approveRequest(r2.id, { granted_permissions: ['logs:read'] }))
    expect(self.status).toBe(403)
    expect(String(self.message).toLowerCase()).toMatch(/own|self/)
    expect((await mp.listRequests('pending')).requests.map((r) => r.id)).toEqual([r2.id])
    admin2()
    const approved = await mp.approveRequest(r2.id, { granted_permissions: ['logs:read'] })
    expect(approved.request.status).toBe('approved')
    expect(approved.plugin.status).toBe('disabled')                                                 // approval installs; it never enables
    member()
    expect((await mp.listRequests()).requests.map((r) => r.id)).toEqual([r1.id])                    // members see only their own requests
  })

  it('installed plugin: verified, disabled, config validation, enable through the real isolation gate', async () => {
    admin()
    const d = await mp.getInstalledDetail('hello-exec')
    expect(d.status).toBe('disabled')
    expect(d.verification.status).toBe('verified')
    expect(d.granted.permissions).toEqual(['logs:read'])
    expect((await rejected(mp.saveConfig('hello-exec', { unknown: 1 }))).status).toBe(422)
    member()
    expect((await rejected(mp.enablePlugin('hello-exec'))).status).toBe(403)
    admin()
    expect((await mp.enablePlugin('hello-exec')).status).toBe('enabled')
    expect((await mp.getInstalledDetail('hello-exec')).execution).toEqual({ available: true, reasons: [] })
  })

  it('tool call needing approval does not run until an administrator approves that exact call; then really runs in the sandbox', async () => {
    member()
    const first = await approvalRequired(E.LIVE_MEMBER_TOKEN)
    expect(first.status).toBe('approval_required')
    admin()
    const pending = (await mp.listApprovals('pending')).approvals
    expect(pending.map((a) => a.id)).toContain(first.approval_id)
    expect(await mp.approveToolCall(first.approval_id)).toEqual({ approval_id: first.approval_id, status: 'approved' })
    member()
    const run = await apiClient.post('/v1/plugin-runtime/hello-exec/tools/echo_tool/execute', { input: { text: 'hi' }, approval_id: first.approval_id }).then((r) => r.data)
    expect(run.status).toBe('succeeded')
    expect(run.output).toEqual({ echoed: 'HI' })        // the demo plugin upper-cases its input: proves the plugin code really ran
    expect(run.isolation.verified).toBe(true)
    const reuse = await rejected(apiClient.post('/v1/plugin-runtime/hello-exec/tools/echo_tool/execute', { input: { text: 'hi' }, approval_id: first.approval_id }))
    expect(reuse.status).toBe(403)                                                                  // single-use
    admin()
    const logs = await mp.getLogs('hello-exec')
    expect(logs.executions[0]).toMatchObject({ tool: 'echo_tool', status: 'succeeded' })
    const second = await approvalRequired(E.LIVE_ADMIN_TOKEN)
    admin()
    expect((await mp.denyToolCall(second.approval_id)).status).toBe('denied')
  })

  it('update (disabled afterwards), version history, rollback (disabled afterwards), audit trail', async () => {
    admin()
    const upd = await mp.updatePackage('hello-exec', pkg('exec-1.1.0.signed.lgpkg'), { permissions: ['logs:read'] })
    expect(upd).toMatchObject({ active_version: '1.1.0', status: 'disabled' })
    expect((await rejected(mp.updatePackage('hello-exec', pkg('exec-1.0.0.signed.lgpkg'), { permissions: ['logs:read'] }))).status).toBe(409)   // not a higher version
    const d = await mp.getInstalledDetail('hello-exec')
    expect(d.can_rollback).toBe(true)
    expect((await mp.getVersions('hello-exec')).versions.map((v) => v.version).sort()).toEqual(['1.0.0', '1.1.0'])
    const rb = await mp.rollbackPlugin('hello-exec')
    expect(rb).toMatchObject({ active_version: '1.0.0', status: 'disabled' })
    const actions = (await mp.getAudit('hello-exec')).events.map((e) => e.action)
    for (const a of ['installed', 'enabled', 'executed', 'updated', 'rolled_back', 'approval_approved', 'approval_denied']) expect(actions).toContain(a)
    const ov = await mp.getOverview()
    expect(ov.audit_chain.intact).toBe(true)
  })
})

describe.skipIf(!live || E.LIVE_PHASE !== 'revoked')('live revocation (signing key revoked after install)', () => {
  it('installed plugin is flagged revoked, cannot be enabled; new packages from that key are blocked; admin can still uninstall', async () => {
    admin()
    const d = await mp.getInstalledDetail('hello-exec')
    expect(d.verification.revoked).toBe(true)
    expect(d.verification.status).not.toBe('verified')
    expect(d.execution.available).toBe(false)
    const en = await rejected(mp.enablePlugin('hello-exec'))
    expect([403, 409]).toContain(en.status)
    member()
    const insp = await mp.inspectPackage(pkg('exec-1.1.0.signed.lgpkg'))
    expect(insp.eligible).toBe(false)
    expect(insp.verification.revoked).toBe(true)
    expect((await rejected(mp.requestInstall(pkg('exec-1.1.0.signed.lgpkg'), { permissions: ['logs:read'] }))).status).toBeGreaterThanOrEqual(400)
    admin()
    await mp.uninstallPlugin('hello-exec')
    expect((await rejected(mp.getInstalledDetail('hello-exec'))).status).toBe(404)
    expect((await mp.getOverview()).installed).toEqual([])
  })
})
