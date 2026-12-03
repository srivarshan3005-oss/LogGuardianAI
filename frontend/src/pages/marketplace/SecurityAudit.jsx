import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { ShieldAlert } from 'lucide-react'
import LoadingState from '../../components/LoadingState'
import ErrorState from '../../components/ErrorState'
import EmptyState from '../../components/EmptyState'
import { useAsyncResource, fmtTs } from '../../hooks/useAsyncResource'
import ConfirmDialog from '../../components/assistant/ConfirmDialog'
import { useToast } from '../../hooks/useToast'
import { getAudit, getFailures, listApprovals, approveToolCall, denyToolCall, errorText } from '../../services/marketplaceService'
import { Section, Pill, StatusPill, btn, btnPrimary, inputCls } from '../../components/marketplace/shared'
import { AuditTable } from './PluginDetail'

const APPROVAL_STATUSES = ['pending', 'approved', 'denied', 'consumed', '']

function ToolApprovals({ onChanged }) {
  const toast = useToast()
  const [status, setStatus] = useState('pending')
  const { data, error, loading, reload } = useAsyncResource(() => listApprovals(status), [status])
  const [busy, setBusy] = useState('')
  const [err, setErr] = useState('')
  const [confirm, setConfirm] = useState(null)

  async function decide(ap, fn, msg) {
    setBusy(ap.id); setErr('')
    try { await fn(ap.id); toast.success(msg); onChanged(); reload() } catch (e) { setErr(errorText(e)); reload() } finally { setBusy('') }
  }
  return (
    <Section title="Tool-call approvals" id="sa-approvals"
      action={<><label htmlFor="ap-status" className="sr-only">Filter approvals by status</label>
        <select id="ap-status" className={`${inputCls} w-40`} value={status} onChange={(e) => setStatus(e.target.value)}>
          {APPROVAL_STATUSES.map((s) => <option key={s} value={s}>{s || 'All statuses'}</option>)}
        </select></>}>
      <p className="mb-3 text-xs text-slate-500">Tools marked "requires approval" do not run until an administrator approves that exact call (same plugin version, package hash and input). An approval is single-use and expires.</p>
      {loading && <LoadingState label="Loading approvals..." />}
      {error && <ErrorState message={errorText(error)} onRetry={reload} />}
      {err && <p role="alert" className="mb-2 text-sm text-red-300">{err}</p>}
      {data && data.approvals.length === 0 && <EmptyState title="No approvals" description="Approval requests appear when a plugin tool that requires approval is called." />}
      {data && data.approvals.length > 0 && (
        <ul className="space-y-2" aria-label="Tool-call approvals">
          {data.approvals.map((ap) => (
            <li key={ap.id} className="rounded-lg border border-white/10 p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span><code>{ap.plugin_id}/{ap.tool}</code> <span className="text-xs text-slate-500">v{ap.version}</span></span>
                <StatusPill status={ap.status} />
              </div>
              <p className="mt-1 text-xs text-slate-500">Requested by {ap.requested_by} ({ap.requested_kind}) · {fmtTs(ap.requested_at)} · expires {fmtTs(ap.expires_at)}</p>
              <p className="mt-1 break-all font-mono text-[11px] text-slate-600">input sha256 {ap.input_sha256}</p>
              {ap.decided_by && <p className="mt-1 text-xs text-slate-400">Decided by {ap.decided_by} · {fmtTs(ap.decided_at)}</p>}
              {ap.status === 'pending' && (
                <div className="mt-2 flex gap-2">
                  <button className={btnPrimary} disabled={busy === ap.id} onClick={() => setConfirm(ap)}>Approve</button>
                  <button className={btn} disabled={busy === ap.id} onClick={() => decide(ap, denyToolCall, 'Tool call denied.')}>Deny</button>
                </div>
              )}
            </li>
          ))}
        </ul>
      )}
      <ConfirmDialog open={!!confirm} title="Approve this tool call?" confirmLabel="Approve"
        message={confirm ? `Allow ${confirm.plugin_id}/${confirm.tool} to run once with the exact input requested by ${confirm.requested_by}. The plugin still runs only inside the verified sandbox.` : ''}
        onCancel={() => setConfirm(null)} onConfirm={() => { const ap = confirm; setConfirm(null); decide(ap, approveToolCall, 'Tool call approved (single use).') }} />
    </Section>
  )
}

export default function SecurityAudit() {
  const { overview, canAdmin, loading: ovLoading, reloadOverview } = useOutletContext()
  const audit = useAsyncResource(() => (canAdmin ? getAudit() : Promise.resolve(null)), [canAdmin])
  const fails = useAsyncResource(() => (canAdmin ? getFailures() : Promise.resolve(null)), [canAdmin])
  if (ovLoading && !overview) return <LoadingState label="Checking permissions..." />
  if (!canAdmin) return <Section title="Security & audit" id="sa-denied"><p role="alert" className="text-sm text-red-300">Only administrators can view the plugin security and audit views.</p></Section>
  const chain = overview?.audit_chain
  return (
    <div className="space-y-4">
      <Section title="Audit integrity" icon={ShieldAlert} id="sa-chain">
        {chain ? <div className="flex items-center gap-2 text-sm"><Pill tone={chain.intact ? 'good' : 'bad'}>{chain.intact ? 'hash chain intact' : 'hash chain BROKEN'}</Pill><span className="text-slate-400">{chain.detail}</span></div> : <p className="text-sm text-slate-500">Not reported.</p>}
        <p className="mt-2 text-xs text-slate-500">Pending tool approvals: {overview?.pending_approvals ?? 0}. {overview?.execution_policy}</p>
      </Section>
      <ToolApprovals onChanged={reloadOverview} />
      <Section title="Refusals & failed executions" id="sa-fail">
        {fails.loading && <LoadingState label="Loading..." />}
        {fails.error && <ErrorState message={errorText(fails.error)} onRetry={fails.reload} />}
        {fails.data && fails.data.refusals.length === 0 && fails.data.failed_executions.length === 0 && <EmptyState title="No refusals or failures recorded" />}
        {fails.data && fails.data.failed_executions.length > 0 && (
          <ul className="mb-3 space-y-1 text-sm" aria-label="Failed executions">{fails.data.failed_executions.map((x) => <li key={x.id}><code>{x.plugin_id}/{x.tool}</code> — {x.status} ({x.exit_reason || 'n/a'}) · {fmtTs(x.started_at)}{x.error ? ` · ${x.error}` : ''}</li>)}</ul>
        )}
        {fails.data && fails.data.refusals.length > 0 && <AuditTable events={fails.data.refusals} />}
      </Section>
      <Section title="Organization audit trail" id="sa-audit">
        {audit.loading && <LoadingState label="Loading audit events..." />}
        {audit.error && <ErrorState message={errorText(audit.error)} onRetry={audit.reload} />}
        {audit.data && (audit.data.events.length ? <AuditTable events={audit.data.events} /> : <EmptyState title="No audit events" />)}
      </Section>
    </div>
  )
}
