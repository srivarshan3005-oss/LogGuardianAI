import { useState } from 'react'
import { Link, useOutletContext } from 'react-router-dom'
import { FileArchive, ShieldCheck } from 'lucide-react'
import { useToast } from '../../hooks/useToast'
import { inspectPackage, requestInstall, installPackage, updatePackage, errorText } from '../../services/marketplaceService'
import ConfigForm from '../../components/marketplace/ConfigForm'
import { Section, VerificationChecks, PermissionList, Pill, Busy, btn, btnPrimary } from '../../components/marketplace/shared'

export default function InstallPackage() {
  const { canAdmin, blocked, reloadOverview } = useOutletContext()
  const toast = useToast()
  const [file, setFile] = useState(null)
  const [inspecting, setInspecting] = useState(false)
  const [report, setReport] = useState(null)
  const [error, setError] = useState('')
  const [perms, setPerms] = useState([])
  const [hosts, setHosts] = useState([])
  const [submitting, setSubmitting] = useState(false)
  const [outcome, setOutcome] = useState(null)

  function pick(e) {
    setFile(e.target.files?.[0] || null)
    setReport(null); setError(''); setOutcome(null); setPerms([]); setHosts([])
  }

  async function inspect(e) {
    e.preventDefault()
    if (!file) return
    setInspecting(true); setError(''); setReport(null); setOutcome(null)
    try {
      setReport(await inspectPackage(file))
    } catch (err) {
      setError(errorText(err, 'Inspection failed.'))
    } finally { setInspecting(false) }
  }

  const togglePerm = (n) => setPerms((p) => (p.includes(n) ? p.filter((x) => x !== n) : [...p, n]))
  const toggleHost = (h) => setHosts((p) => (p.includes(h) ? p.filter((x) => x !== h) : [...p, h]))

  const manifest = report?.manifest
  const canUpdate = !!(canAdmin && report?.installed?.can_update)
  const eligible = !!report?.eligible
  const action = canUpdate ? 'update' : eligible ? (canAdmin ? 'install' : 'request') : null
  const needsHost = perms.includes('network:egress')

  async function run(config) {
    if (needsHost && hosts.length === 0) { setError('Select at least one hostname to allow for network:egress, or deselect that permission.'); return }
    setSubmitting(true); setError('')
    const opts = { permissions: perms, hosts: needsHost ? hosts : null, config }
    try {
      let res
      if (action === 'update') res = await updatePackage(manifest.id, file, opts)
      else if (action === 'install') res = await installPackage(file, opts)
      else res = await requestInstall(file, opts)
      setOutcome({ action, res })
      toast.success(action === 'request' ? 'Install request submitted for administrator approval.' : `Plugin ${action} confirmed by the server.`)
      reloadOverview()
    } catch (err) {
      setError(errorText(err, 'The server refused this action.'))
    } finally { setSubmitting(false) }
  }

  const label = action === 'update' ? 'Update plugin' : action === 'install' ? 'Install plugin' : 'Submit install request'
  const schema = manifest?.config_schema

  return (
    <div className="space-y-4">
      <Section title="1. Choose a package" icon={FileArchive} id="pick">
        <form onSubmit={inspect} className="flex flex-col gap-3 sm:flex-row sm:items-end">
          <div className="flex-1">
            <label htmlFor="pkg" className="mb-1 block text-sm font-medium text-slate-300">Signed plugin package (.lgpkg)</label>
            <input id="pkg" type="file" accept=".lgpkg,application/zip" onChange={pick} className="block w-full text-sm text-slate-300 file:mr-3 file:rounded-lg file:border-0 file:bg-white/10 file:px-3 file:py-2 file:text-slate-200" />
          </div>
          <button type="submit" className={btnPrimary} disabled={!file || inspecting || !!blocked}>{inspecting ? 'Inspecting…' : 'Inspect package'}</button>
        </form>
        <p className="mt-2 text-xs text-slate-500">Inspection verifies the package and shows what it would be allowed to do. It never installs or runs anything.</p>
        {blocked && <p role="alert" className="mt-2 text-sm text-red-300">Inspection is unavailable: {blocked}</p>}
        {inspecting && <div className="mt-2"><Busy label="Verifying package…" /></div>}
        {error && !report && <p role="alert" className="mt-2 text-sm text-red-300">{error}</p>}
      </Section>

      {report && (
        <>
          <Section title="2. Verification" icon={ShieldCheck} id="verify">
            <VerificationChecks verification={report.verification} />
            <p className="mt-2 text-xs text-slate-500">Package SHA-256 (computed from the upload): <span className="break-all font-mono">{report.package_sha256}</span></p>
            {report.note && <p className="mt-1 text-xs text-slate-500">{report.note}</p>}
          </Section>

          {manifest && (
            <Section title="3. What this package declares" id="manifest">
              <div className="flex flex-wrap items-center gap-2">
                <h3 className="text-base font-semibold text-slate-100">{manifest.name}</h3>
                <span className="text-xs text-slate-500">v{manifest.version}</span>
                <Pill tone={manifest.execution?.mode === 'sandboxed' ? 'good' : 'warn'}>{manifest.execution?.mode === 'sandboxed' ? 'executable (sandboxed)' : `metadata only (${manifest.execution?.mode})`}</Pill>
              </div>
              <p className="mt-1 text-sm text-slate-400">{manifest.description}</p>
              <p className="mt-1 text-xs text-slate-500">Publisher: {manifest.publisher?.name || manifest.publisher?.id} · ID: <code>{manifest.id}</code> · Category: {manifest.category || '—'}</p>
              <h4 className="mb-2 mt-4 text-sm font-semibold text-slate-300">Tools</h4>
              {manifest.tools.length === 0 ? <p className="text-sm text-slate-500">No tools declared.</p> : (
                <ul className="space-y-1 text-sm">{manifest.tools.map((t) => (
                  <li key={t.name}><code>{t.name}</code> — {t.description}{t.requires_approval && <> <Pill tone="warn">needs approval per run</Pill></>}</li>
                ))}</ul>
              )}
              <h4 className="mb-2 mt-4 text-sm font-semibold text-slate-300">Dependencies</h4>
              {manifest.dependencies.length === 0 ? <p className="text-sm text-slate-500">None.</p> : (
                <ul className="space-y-1 text-sm">{manifest.dependencies.map((d) => (
                  <li key={d.id}><code>{d.id}</code> {d.range} — {d.satisfied ? 'satisfied' : d.installed ? `installed v${d.installed_version}, not satisfied` : 'not installed'}</li>
                ))}</ul>
              )}
              <p className="mt-2 text-xs text-slate-500">Dependencies are informational; they are not enforced by the runtime.</p>
              <h4 className="mb-2 mt-4 text-sm font-semibold text-slate-300">Compatibility</h4>
              <p className="text-sm text-slate-400">Requires platform ≥ {manifest.compatibility?.min_platform_version || 'unspecified'}; this platform: {manifest.compatibility?.platform_version || 'not reported'}; compatible: {String(manifest.compatibility?.compatible)}</p>
            </Section>
          )}

          {report.blockers?.length > 0 && (
            <Section title="Blockers" id="blockers">
              <ul role="alert" className="space-y-1 text-sm text-red-300">{report.blockers.map((b) => <li key={b.code}><code>{b.code}</code>: {b.message}</li>)}</ul>
            </Section>
          )}

          {action && manifest && !outcome && (
            <Section title={`4. ${label}`} id="act">
              <p className="mb-3 text-sm text-slate-400">
                {action === 'request' ? 'You are a member: your request goes to an administrator, who cannot be you, for approval.' : 'You are an administrator: this acts immediately after the server re-verifies the package.'}
                {' '}Grant only the permissions you want the plugin to have (none are pre-selected).
              </p>
              <PermissionList permissions={manifest.permissions} selectable selected={perms} onToggle={togglePerm} selectedHosts={hosts} onToggleHost={toggleHost} />
              <div className="mt-4">
                {schema ? (
                  <ConfigForm schema={schema} config={{}} busy={submitting} onSave={run} submitLabel={label} busyLabel="Submitting…" />
                ) : (
                  <button type="button" className={btnPrimary} disabled={submitting || !!blocked} onClick={() => run({})}>{submitting ? 'Submitting…' : label}</button>
                )}
              </div>
              {error && <p role="alert" className="mt-2 text-sm text-red-300">{error}</p>}
            </Section>
          )}

          {outcome && (
            <Section title="Result" id="outcome">
              <p role="status" className="text-sm text-emerald-300">
                {outcome.action === 'request'
                  ? `Request ${outcome.res.id} was recorded as "${outcome.res.status}". Nothing is installed until an administrator approves it.`
                  : `The server confirmed the ${outcome.action}. Reported status: ${outcome.res.status ?? 'unknown'}.${outcome.res.status === 'enabled' ? '' : ' The plugin is not running: open it to enable it (this re-runs verification and the isolation check).'}`}
              </p>
              <div className="mt-3 flex gap-2">
                <Link className={btn} to={outcome.action === 'request' ? '/marketplace/requests' : `/marketplace/installed/${encodeURIComponent(manifest.id)}`}>
                  {outcome.action === 'request' ? 'View requests' : 'Open plugin'}
                </Link>
              </div>
            </Section>
          )}
        </>
      )}
    </div>
  )
}
