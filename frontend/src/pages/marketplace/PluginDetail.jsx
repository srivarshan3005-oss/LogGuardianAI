import { useState } from 'react'
import { Link, useNavigate, useOutletContext, useParams } from 'react-router-dom'
import LoadingState from '../../components/LoadingState'
import ErrorState from '../../components/ErrorState'
import EmptyState from '../../components/EmptyState'
import ConfirmDialog from '../../components/assistant/ConfirmDialog'
import ConfigForm from '../../components/marketplace/ConfigForm'
import { useToast } from '../../hooks/useToast'
import { useAsyncResource, fmtTs } from '../../hooks/useAsyncResource'
import * as api from '../../services/marketplaceService'
import { Section, StatusPill, Pill, VerificationChecks, PermissionList, Busy, btn, btnPrimary, btnDanger } from '../../components/marketplace/shared'

const TABS = [['overview', 'Overview & security'], ['configure', 'Configure'], ['versions', 'Versions'], ['logs', 'Execution logs', true], ['audit', 'Audit', true]]

function Versions({ pluginId }) {
  const { data, error, loading, reload } = useAsyncResource(() => api.getVersions(pluginId), [pluginId])
  if (loading) return <LoadingState label="Loading versions..." />
  if (error) return <ErrorState message={api.errorText(error)} onRetry={reload} />
  if (!data.versions.length) return <EmptyState title="No versions recorded" />
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Version history</caption>
        <thead><tr className="text-xs text-slate-500"><th scope="col" className="py-2 pr-3">Version</th><th scope="col" className="pr-3">Installed</th><th scope="col" className="pr-3">Publisher</th><th scope="col">SHA-256</th></tr></thead>
        <tbody>{data.versions.map((v) => (
          <tr key={v.sha256} className="border-t border-white/10 text-slate-300">
            <td className="py-2 pr-3">{v.version}</td><td className="pr-3">{fmtTs(v.installed_at)}</td><td className="pr-3">{v.publisher_id}</td><td className="break-all font-mono text-xs">{v.sha256}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

function Logs({ pluginId }) {
  const { data, error, loading, reload } = useAsyncResource(() => api.getLogs(pluginId), [pluginId])
  if (loading) return <LoadingState label="Loading logs..." />
  if (error) return <ErrorState message={api.errorText(error)} onRetry={reload} />
  if (!data.executions.length) return <EmptyState title="No executions yet" description="Execution records appear after a tool has been run." />
  return (
    <ul className="space-y-2" aria-label="Execution logs">{data.executions.map((x) => (
      <li key={x.id} className="rounded-lg border border-white/10 p-3 text-sm">
        <div className="flex flex-wrap items-center justify-between gap-2"><span><code>{x.tool}</code> · {fmtTs(x.started_at)} · {x.duration_ms ?? '—'} ms</span><StatusPill status={x.status} /></div>
        <p className="mt-1 text-xs text-slate-500">by {x.requested_by} ({x.requested_kind}) · backend {x.backend || '—'} · exit {x.exit_reason || '—'} · cleanup {x.cleanup_ok === null || x.cleanup_ok === undefined ? '—' : String(!!x.cleanup_ok)}</p>
        {x.error && <p className="mt-1 text-xs text-red-300">{x.error}</p>}
        {x.log_text && <pre className="mt-2 max-h-48 overflow-auto whitespace-pre-wrap rounded bg-black/30 p-2 text-xs text-slate-300">{x.log_text}</pre>}
      </li>))}
    </ul>
  )
}

function AuditTab({ pluginId }) {
  const { data, error, loading, reload } = useAsyncResource(() => api.getAudit(pluginId), [pluginId])
  if (loading) return <LoadingState label="Loading audit events..." />
  if (error) return <ErrorState message={api.errorText(error)} onRetry={reload} />
  if (!data.events.length) return <EmptyState title="No audit events" />
  return <AuditTable events={data.events} />
}

export function AuditTable({ events }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full text-left text-sm">
        <caption className="sr-only">Audit events</caption>
        <thead><tr className="text-xs text-slate-500"><th scope="col" className="py-2 pr-3">When</th><th scope="col" className="pr-3">Actor</th><th scope="col" className="pr-3">Action</th><th scope="col" className="pr-3">Plugin</th><th scope="col">Details</th></tr></thead>
        <tbody>{events.map((e) => (
          <tr key={e.seq} className="border-t border-white/10 align-top text-slate-300">
            <td className="py-2 pr-3 whitespace-nowrap">{fmtTs(e.ts)}</td><td className="pr-3">{e.actor} <span className="text-xs text-slate-500">({e.actor_kind})</span></td>
            <td className="pr-3"><code className={/refused|rejected|blocked|failed|denied/.test(e.action) ? 'text-red-300' : ''}>{e.action}</code></td>
            <td className="pr-3">{e.plugin_id || '—'}</td>
            <td className="break-all font-mono text-xs text-slate-400">{JSON.stringify(e.detail)}</td>
          </tr>))}</tbody>
      </table>
    </div>
  )
}

function UpdatePanel({ detail, onDone }) {
  const toast = useToast()
  const [file, setFile] = useState(null)
  const [report, setReport] = useState(null)
  const [perms, setPerms] = useState([])
  const [hosts, setHosts] = useState([])
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [confirm, setConfirm] = useState(false)

  async function inspect() {
    setBusy(true); setErr(''); setReport(null)
    try {
      const r = await api.inspectPackage(file)
      setReport(r)
      const declared = new Set((r.manifest?.permissions || []).map((p) => p.name))
      setPerms(detail.granted.permissions.filter((p) => declared.has(p)))
      const declaredHosts = new Set((r.manifest?.permissions || []).flatMap((p) => p.hosts || []))
      setHosts((detail.granted.hosts || []).filter((h) => declaredHosts.has(h)))
    } catch (e) { setErr(api.errorText(e)) } finally { setBusy(false) }
  }
  async function apply() {
    setConfirm(false); setErr('')
    const needsHost = perms.includes('network:egress')
    if (needsHost && hosts.length === 0) { setErr('Select at least one hostname to allow for network:egress, or deselect that permission.'); return }
    setBusy(true)
    try {
      const res = await api.updatePackage(detail.plugin_id, file, { permissions: perms, hosts: needsHost ? hosts : null, config: detail.config })
      toast.success(`Server confirmed the update to v${res.active_version}. Status: ${res.status}.${res.status === 'enabled' ? '' : ' Re-enable the plugin to run it.'}`)
      setFile(null); setReport(null); onDone()
    } catch (e) { setErr(api.errorText(e)) } finally { setBusy(false) }
  }
  const ok = report?.manifest && report.manifest.id === detail.plugin_id && report.installed?.can_update && report.verification.status === 'verified'
  return (
    <div className="space-y-3">
      <div className="flex flex-col gap-2 sm:flex-row sm:items-end">
        <div className="flex-1">
          <label htmlFor="upd-file" className="mb-1 block text-sm text-slate-300">New signed package (.lgpkg) — same publisher, higher version</label>
          <input id="upd-file" type="file" accept=".lgpkg,application/zip" className="block w-full text-sm text-slate-300" onChange={(e) => { setFile(e.target.files?.[0] || null); setReport(null); setErr('') }} />
        </div>
        <button className={btn} disabled={!file || busy} onClick={inspect}>Inspect update</button>
      </div>
      {busy && <Busy label="Working…" />}
      {report && (
        <div className="space-y-2">
          <VerificationChecks verification={report.verification} />
          {report.manifest && <p className="text-sm text-slate-300">Package: <code>{report.manifest.id}</code> v{report.manifest.version}</p>}
          {report.manifest && report.manifest.id !== detail.plugin_id && <p role="alert" className="text-sm text-red-300">This package is for a different plugin and cannot update {detail.plugin_id}.</p>}
          {report.installed && !report.installed.can_update && <p role="alert" className="text-sm text-red-300">Cannot update: {report.installed.reason}.</p>}
          {ok && (
            <>
              <PermissionList permissions={report.manifest.permissions} selectable selected={perms} onToggle={(n) => setPerms((p) => (p.includes(n) ? p.filter((x) => x !== n) : [...p, n]))} selectedHosts={hosts} onToggleHost={(h) => setHosts((p) => (p.includes(h) ? p.filter((x) => x !== h) : [...p, h]))} />
              <button className={btnPrimary} disabled={busy} onClick={() => setConfirm(true)}>Update to v{report.manifest.version}</button>
            </>
          )}
        </div>
      )}
      {err && <p role="alert" className="text-sm text-red-300">{err}</p>}
      <ConfirmDialog open={confirm} title="Update this plugin?" message={`The server will re-verify the package and make v${report?.manifest?.version} active. The plugin will be DISABLED afterwards and must be re-enabled (which re-runs verification and the isolation check). You can roll back to v${detail.active_version}.`} confirmLabel="Update" onCancel={() => setConfirm(false)} onConfirm={apply} />
    </div>
  )
}

export default function PluginDetail() {
  const { pluginId } = useParams()
  const { canAdmin, reloadOverview } = useOutletContext()
  const toast = useToast()
  const navigate = useNavigate()
  const { data: d, error, loading, reload } = useAsyncResource(() => api.getInstalledDetail(pluginId), [pluginId])
  const [tab, setTab] = useState('overview')
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [confirm, setConfirm] = useState(null)

  if (loading && !d) return <LoadingState label="Loading plugin..." />
  if (error) return <ErrorState message={error.status === 404 ? `Plugin "${pluginId}" is not installed in this organization.` : api.errorText(error)} onRetry={reload} />

  const refresh = () => { reload(); reloadOverview() }
  async function act(key, fn, msg) {
    setBusy(key); setErr('')
    try { const res = await fn(); toast.success(typeof msg === 'function' ? msg(res) : msg); refresh(); return true } catch (e) { setErr(api.errorText(e)); refresh(); return false } finally { setBusy('') }
  }
  async function saveConfig(config) { await act('config', () => api.saveConfig(pluginId, config), 'Configuration saved by the server.') }
  const tabs = TABS.filter(([, , adminOnly]) => !adminOnly || canAdmin)
  const enabled = d.status === 'enabled'

  return (
    <div className="space-y-4">
      <Link to="/marketplace/installed" className="text-sm text-cyan-400 hover:underline">← Installed plugins</Link>
      <Section title={`${d.name} · v${d.active_version}`} id="pd-head" action={<span className="flex gap-2"><StatusPill status={d.status} /><Pill tone={d.execution.available ? 'good' : 'warn'}>{d.execution.available ? 'can run' : 'execution blocked'}</Pill></span>}>
        <p className="text-sm text-slate-400">{d.manifest?.description}</p>
        {d.status_reason && <p className="mt-1 text-xs text-slate-500">Status reason: {d.status_reason}</p>}
        {!d.execution.available && <ul className="mt-2 list-disc pl-5 text-xs text-amber-300">{d.execution.reasons.map((r) => <li key={r.code}>{r.message}</li>)}</ul>}
        {canAdmin ? (
          <div className="mt-3 flex flex-wrap gap-2">
            {enabled
              ? <button className={btn} disabled={!!busy} onClick={() => act('disable', () => api.disablePlugin(pluginId), (r) => `Server reports status: ${r.status}.`)}>{busy === 'disable' ? 'Disabling…' : 'Disable'}</button>
              : <button className={btnPrimary} disabled={!!busy} onClick={() => act('enable', () => api.enablePlugin(pluginId), (r) => `Server reports status: ${r.status}.`)}>{busy === 'enable' ? 'Enabling…' : 'Enable'}</button>}
            <button className={btn} disabled={!!busy || !d.can_rollback} title={d.can_rollback ? '' : 'No previous version to roll back to'} onClick={() => setConfirm('rollback')}>Roll back{d.previous_version ? ` to v${d.previous_version}` : ''}</button>
            <button className={btnDanger} disabled={!!busy} onClick={() => setConfirm('uninstall')}>Uninstall</button>
          </div>
        ) : <p className="mt-3 text-xs text-slate-500">View only: administrators manage plugins.</p>}
        {err && <p role="alert" className="mt-2 text-sm text-red-300">{err}</p>}
      </Section>

      <div role="tablist" aria-label="Plugin sections" className="flex gap-1 overflow-x-auto border-b border-white/10 pb-2">
        {tabs.map(([id, label]) => (
          <button key={id} role="tab" id={`tab-${id}`} aria-selected={tab === id} aria-controls={`panel-${id}`} tabIndex={tab === id ? 0 : -1}
            onClick={() => setTab(id)}
            onKeyDown={(e) => {
              const i = tabs.findIndex(([x]) => x === tab)
              if (e.key === 'ArrowRight') setTab(tabs[(i + 1) % tabs.length][0])
              if (e.key === 'ArrowLeft') setTab(tabs[(i - 1 + tabs.length) % tabs.length][0])
            }}
            className={`whitespace-nowrap rounded-lg px-3 py-2 text-sm font-medium focus:outline-none focus-visible:ring-2 focus-visible:ring-cyan-400 ${tab === id ? 'bg-cyan-600/20 text-cyan-300' : 'text-slate-400 hover:bg-white/5'}`}>{label}</button>
        ))}
      </div>

      <div role="tabpanel" id={`panel-${tab}`} aria-labelledby={`tab-${tab}`} className="space-y-4">
        {tab === 'overview' && (
          <>
            <Section title="Package verification (re-checked now)" id="pd-ver"><VerificationChecks verification={d.verification} /></Section>
            <Section title="Permissions" id="pd-perm">
              <p className="mb-2 text-xs text-slate-500">Granted: {d.granted.permissions.length ? d.granted.permissions.join(', ') : 'none'}{d.granted.hosts?.length ? ` · hosts: ${d.granted.hosts.join(', ')}` : ''}. Declared but not granted: {d.ungranted_permissions.length ? d.ungranted_permissions.join(', ') : 'none'}.</p>
              <PermissionList permissions={d.manifest?.permissions} />
            </Section>
            <Section title="Tools" id="pd-tools">
              {d.manifest?.tools?.length ? <ul className="space-y-1 text-sm">{d.manifest.tools.map((t) => <li key={t.name}><code>{t.name}</code> — {t.description} {t.requires_approval && <Pill tone="warn">approval per run</Pill>}</li>)}</ul> : <p className="text-sm text-slate-500">No tools declared.</p>}
            </Section>
            <Section title="Details" id="pd-meta">
              <dl className="grid gap-2 text-sm sm:grid-cols-2">
                <div><dt className="text-xs text-slate-500">Publisher</dt><dd>{d.publisher_id}</dd></div>
                <div><dt className="text-xs text-slate-500">Signing key</dt><dd className="break-all">{d.key_id}</dd></div>
                <div className="sm:col-span-2"><dt className="text-xs text-slate-500">Package SHA-256</dt><dd className="break-all font-mono text-xs">{d.package_sha256}</dd></div>
                <div><dt className="text-xs text-slate-500">Isolation</dt><dd>{d.isolation_gate.isolation_verified ? `verified (${d.isolation_gate.backend})` : `NOT verified: ${d.isolation_gate.reason || 'self-test failed'}`}</dd></div>
                <div><dt className="text-xs text-slate-500">Updated</dt><dd>{fmtTs(d.updated_at)} by {d.updated_by || '—'}</dd></div>
              </dl>
            </Section>
          </>
        )}
        {tab === 'configure' && (
          <>
            <Section title="Configuration" id="pd-cfg">
              {!canAdmin && <p className="mb-2 text-xs text-slate-500">Only administrators can change configuration.</p>}
              <ConfigForm key={JSON.stringify(d.config)} schema={d.manifest?.config_schema} config={d.config} disabled={!canAdmin} busy={busy === 'config'} onSave={saveConfig} />
            </Section>
            {canAdmin && <Section title="Update" id="pd-upd"><UpdatePanel detail={d} onDone={refresh} /></Section>}
          </>
        )}
        {tab === 'versions' && <Section title="Version history" id="pd-ver-hist">
          <ul className="mb-3 text-sm text-slate-400">{d.versions.map((v) => <li key={v.sha256}>v{v.version}{v.active && ' — active'}{v.previous && ' — previous (rollback target)'}</li>)}</ul>
          <Versions pluginId={pluginId} />
        </Section>}
        {tab === 'logs' && canAdmin && <Section title="Execution logs" id="pd-logs"><Logs pluginId={pluginId} /></Section>}
        {tab === 'audit' && canAdmin && <Section title="Audit events" id="pd-audit"><AuditTab pluginId={pluginId} /></Section>}
      </div>

      <ConfirmDialog open={confirm === 'rollback'} title="Roll back this plugin?" confirmLabel="Roll back"
        message={`The server will re-verify v${d.previous_version} and make it the active version. The plugin will be disabled and must be re-enabled afterwards. No further rollback target remains.`} onCancel={() => setConfirm(null)}
        onConfirm={() => { setConfirm(null); act('rollback', () => api.rollbackPlugin(pluginId), (r) => `Server confirmed rollback; active version is v${r.active_version}. Status: ${r.status}.${r.status === 'enabled' ? '' : ' Re-enable the plugin to run it.'}`) }} />
      <ConfirmDialog open={confirm === 'uninstall'} title={`Uninstall ${d.name}?`} confirmLabel="Uninstall"
        message="The plugin and its stored versions and configuration are removed from this organization. This cannot be undone."
        onCancel={() => setConfirm(null)}
        onConfirm={async () => { setConfirm(null); if (await act('uninstall', () => api.uninstallPlugin(pluginId), 'Server confirmed the plugin was uninstalled.')) navigate('/marketplace/installed') }} />
    </div>
  )
}
