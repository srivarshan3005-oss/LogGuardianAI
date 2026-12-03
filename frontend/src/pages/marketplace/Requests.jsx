import { useState } from 'react'
import { useOutletContext } from 'react-router-dom'
import { Inbox } from 'lucide-react'
import LoadingState from '../../components/LoadingState'
import ErrorState from '../../components/ErrorState'
import EmptyState from '../../components/EmptyState'
import ConfirmDialog from '../../components/assistant/ConfirmDialog'
import { useAuth } from '../../hooks/useAuth'
import { useToast } from '../../hooks/useToast'
import { useAsyncResource, fmtTs } from '../../hooks/useAsyncResource'
import { listRequests, approveRequest, denyRequest, cancelRequest, errorText } from '../../services/marketplaceService'
import { Section, StatusPill, btn, btnPrimary, inputCls } from '../../components/marketplace/shared'

const STATUSES = ['', 'pending', 'approved', 'denied', 'expired', 'cancelled', 'failed']

function RequestRow({ rq, canAdmin, me, onDone }) {
  const toast = useToast()
  const [open, setOpen] = useState(false)
  const [granted, setGranted] = useState(rq.requested.permissions)
  const [note, setNote] = useState('')
  const [busy, setBusy] = useState(false)
  const [err, setErr] = useState('')
  const [confirmCancel, setConfirmCancel] = useState(false)
  const own = !!me && rq.requested_by === me
  const pending = rq.status === 'pending'

  async function act(fn, okMsg) {
    setBusy(true); setErr('')
    try { await fn(); toast.success(okMsg); onDone() } catch (e) { setErr(errorText(e)); onDone() } finally { setBusy(false) }
  }
  const toggle = (n) => setGranted((g) => (g.includes(n) ? g.filter((x) => x !== n) : [...g, n]))

  return (
    <li className="rounded-xl border border-white/10 p-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div><span className="font-semibold text-slate-100">{rq.plugin_id}</span> <span className="text-xs text-slate-500">v{rq.version}</span></div>
        <StatusPill status={rq.status} />
      </div>
      <p className="mt-1 text-xs text-slate-500">Requested by {rq.requested_by}{own ? ' (you)' : ''} · {fmtTs(rq.requested_at)} · expires {fmtTs(rq.expires_at)}</p>
      <p className="mt-1 text-xs text-slate-400">Requested permissions: {rq.requested.permissions.length ? rq.requested.permissions.join(', ') : 'none'}{rq.requested.hosts ? ` · hosts: ${rq.requested.hosts.join(', ')}` : ''}</p>
      {rq.decision_note && <p className="mt-1 text-xs text-slate-400">Decision: {rq.decision_note}{rq.decided_by ? ` (by ${rq.decided_by})` : ''}</p>}
      <p className="mt-1 break-all font-mono text-[11px] text-slate-600">sha256 {rq.package_sha256}</p>
      {err && <p role="alert" className="mt-2 text-sm text-red-300">{err}</p>}

      {pending && (
        <div className="mt-3 flex flex-wrap gap-2">
          {canAdmin && !own && <button className={btnPrimary} onClick={() => setOpen((o) => !o)} aria-expanded={open}>Review &amp; decide</button>}
          {canAdmin && own && <span className="text-xs text-amber-300">You cannot approve your own request; another administrator must.</span>}
          {(canAdmin || own) && <button className={btn} disabled={busy} onClick={() => setConfirmCancel(true)}>Cancel request</button>}
        </div>
      )}
      {pending && canAdmin && !own && open && (
        <div className="mt-3 space-y-3 rounded-lg border border-white/10 p-3">
          <fieldset>
            <legend className="text-sm font-medium text-slate-300">Permissions to grant (you may grant fewer than requested)</legend>
            {rq.requested.permissions.length === 0 && <p className="text-sm text-slate-500">No permissions were requested.</p>}
            {rq.requested.permissions.map((p) => (
              <label key={p} className="mt-1 flex items-center gap-2 text-sm text-slate-200"><input type="checkbox" checked={granted.includes(p)} onChange={() => toggle(p)} /><code>{p}</code></label>
            ))}
          </fieldset>
          <div>
            <label htmlFor={`note-${rq.id}`} className="mb-1 block text-sm text-slate-300">Note (optional, recorded with a denial)</label>
            <input id={`note-${rq.id}`} className={inputCls} value={note} maxLength={200} onChange={(e) => setNote(e.target.value)} />
          </div>
          <div className="flex gap-2">
            <button className={btnPrimary} disabled={busy} onClick={() => act(() => approveRequest(rq.id, { granted_permissions: granted }), 'Request approved; the server completed the install.')}>Approve</button>
            <button className={btn} disabled={busy} onClick={() => act(() => denyRequest(rq.id, note), 'Request denied.')}>Deny</button>
          </div>
        </div>
      )}
      <ConfirmDialog open={confirmCancel} title="Cancel this install request?" message={`The request for ${rq.plugin_id} will be cancelled and its stored package released.`} confirmLabel="Cancel request"
        onCancel={() => setConfirmCancel(false)} onConfirm={() => { setConfirmCancel(false); act(() => cancelRequest(rq.id), 'Request cancelled.') }} />
    </li>
  )
}

export default function Requests() {
  const { canAdmin, blocked, reloadOverview } = useOutletContext()
  const { user } = useAuth()
  const me = user?.id !== undefined && user?.id !== null ? String(user.id) : user?.username
  const [status, setStatus] = useState('')
  const { data, error, loading, reload } = useAsyncResource(() => listRequests(status), [status])
  const refresh = () => { reload(); reloadOverview() }

  return (
    <Section title={canAdmin ? 'Install requests (organization)' : 'Your install requests'} icon={Inbox} id="requests"
      action={<><label htmlFor="rq-status" className="sr-only">Filter by status</label>
        <select id="rq-status" className={`${inputCls} w-40`} value={status} onChange={(e) => setStatus(e.target.value)}>
          {STATUSES.map((s) => <option key={s} value={s}>{s || 'All statuses'}</option>)}
        </select></>}>
      {!canAdmin && <p className="mb-3 text-xs text-slate-500">Members see only their own requests. An administrator other than the requester must approve them.</p>}
      {loading && <LoadingState label="Loading requests..." />}
      {error && <ErrorState message={blocked || errorText(error, 'Could not load requests.')} onRetry={reload} />}
      {!loading && !error && data.requests.length === 0 && <EmptyState title="No install requests" description="Requests appear here after a package is submitted for approval." />}
      {!loading && !error && data.requests.length > 0 && (
        <ul className="space-y-3" aria-label="Install requests">
          {data.requests.map((rq) => <RequestRow key={rq.id} rq={rq} canAdmin={canAdmin} me={me} onDone={refresh} />)}
        </ul>
      )}
    </Section>
  )
}
